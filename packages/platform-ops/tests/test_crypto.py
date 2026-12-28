"""Tests de crypto.py (ADR-038).

Cubre:
  - Round-trip encrypt/decrypt: plaintext == decrypt(encrypt(plaintext, key), key)
  - Tampering del ciphertext: flip de un byte lanza CryptoError
  - Master key incorrecta: lanza CryptoError
  - Nonce fresh por encryption: dos encrypts del mismo plaintext producen
    ciphertexts distintos
  - Master key de tamano incorrecto rechazado
  - Plaintext no-bytes rechazado
  - El helper NO loguea plaintext ni master key (capsys check)
"""

from __future__ import annotations

import contextlib
import logging
from io import StringIO

import pytest
from platform_ops.crypto import (
    FORMATO_CON_DATOS_ASOCIADOS,
    FORMATO_SIN_DATOS_ASOCIADOS,
    NONCE_SIZE,
    PREFIJO_V2,
    CryptoError,
    decrypt,
    decrypt_con_formato,
    encrypt,
    generate_master_key,
    tiene_prefijo_versionado,
)


def test_round_trip_encrypt_decrypt() -> None:
    """plaintext == decrypt(encrypt(plaintext, key), key)."""
    master_key = generate_master_key()
    plaintext = b"sk-ant-api03-AAAA1234567890ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    encrypted = encrypt(plaintext, master_key)
    decrypted = decrypt(encrypted, master_key)
    assert decrypted == plaintext


def test_round_trip_con_plaintext_vacio() -> None:
    """encrypt acepta bytes vacios (caso degenerado)."""
    master_key = generate_master_key()
    encrypted = encrypt(b"", master_key)
    assert decrypt(encrypted, master_key) == b""


def test_tampering_del_ciphertext_lanza_crypto_error() -> None:
    """Flip de un byte en el ciphertext detectado por la auth tag."""
    master_key = generate_master_key()
    plaintext = b"secret-api-key-do-not-reveal"
    encrypted = encrypt(plaintext, master_key)

    # Flip el ultimo byte (parte del auth tag)
    tampered = bytearray(encrypted)
    tampered[-1] ^= 0x01
    with pytest.raises(CryptoError, match="tampering detectado"):
        decrypt(bytes(tampered), master_key)


def test_master_key_incorrecta_lanza_crypto_error() -> None:
    """Decrypt con key distinta a la usada en encrypt => CryptoError."""
    key_a = generate_master_key()
    key_b = generate_master_key()
    encrypted = encrypt(b"plaintext", key_a)
    with pytest.raises(CryptoError, match="tampering detectado o master key incorrecta"):
        decrypt(encrypted, key_b)


def test_nonce_fresh_dos_encrypts_distintos() -> None:
    """Dos encrypts del mismo plaintext con la misma key NO producen el mismo
    ciphertext (cada encrypt usa nonce random nuevo)."""
    master_key = generate_master_key()
    plaintext = b"same-input-twice"
    enc1 = encrypt(plaintext, master_key)
    enc2 = encrypt(plaintext, master_key)
    assert enc1 != enc2
    # Ambos decryptan al mismo plaintext
    assert decrypt(enc1, master_key) == plaintext
    assert decrypt(enc2, master_key) == plaintext


def test_master_key_demasiado_corta_rechazada() -> None:
    with pytest.raises(CryptoError, match="exactamente 32 bytes"):
        encrypt(b"plaintext", b"x" * 16)
    with pytest.raises(CryptoError, match="exactamente 32 bytes"):
        decrypt(b"x" * 50, b"x" * 16)


def test_master_key_demasiado_larga_rechazada() -> None:
    with pytest.raises(CryptoError, match="exactamente 32 bytes"):
        encrypt(b"plaintext", b"x" * 64)


def test_plaintext_no_bytes_rechazado() -> None:
    master_key = generate_master_key()
    with pytest.raises(CryptoError, match="plaintext debe ser bytes"):
        encrypt("string-en-vez-de-bytes", master_key)  # type: ignore[arg-type]


def test_encrypted_demasiado_corto_rechazado() -> None:
    """Bytes < nonce+tag minimo => CryptoError sin pegar a AESGCM."""
    master_key = generate_master_key()
    with pytest.raises(CryptoError, match="demasiado corto"):
        decrypt(b"x" * 10, master_key)


def test_helper_no_loguea_plaintext_ni_master_key() -> None:
    """Defensa critica de privacidad: el modulo no debe escribir secrets a logs.

    Capturamos cualquier log que el modulo pudiera emitir y verificamos que
    no contiene los bytes secretos. Forzamos un error de tampering para
    asegurarnos de que el path de error tampoco lee.
    """
    sink = StringIO()
    handler = logging.StreamHandler(sink)
    handler.setLevel(logging.DEBUG)
    crypto_logger = logging.getLogger("platform_ops.crypto")
    root_logger = logging.getLogger()
    crypto_logger.addHandler(handler)
    root_logger.addHandler(handler)
    crypto_logger.setLevel(logging.DEBUG)
    root_logger.setLevel(logging.DEBUG)

    try:
        master_key = generate_master_key()
        plaintext = b"SUPERSECRET-DO-NOT-LEAK-XYZ"
        encrypted = encrypt(plaintext, master_key)
        decrypt(encrypted, master_key)

        # Forzar error de tampering
        tampered = bytearray(encrypted)
        tampered[-1] ^= 0xFF
        with contextlib.suppress(CryptoError):
            decrypt(bytes(tampered), master_key)

        log_contents = sink.getvalue()
        assert b"SUPERSECRET" not in log_contents.encode()
        assert "SUPERSECRET" not in log_contents
        # Tampoco la master key (cualquier byte de ella en hex)
        assert master_key.hex() not in log_contents
    finally:
        crypto_logger.removeHandler(handler)
        root_logger.removeHandler(handler)


# ── Formato con datos asociados (ANV5-CRYPTO-001) ──────────────────────


def test_con_datos_asociados_sale_en_formato_versionado() -> None:
    master_key = generate_master_key()
    encrypted = encrypt(b"sk-secreto", master_key, b"tenant|key|anthropic")
    assert encrypted.startswith(PREFIJO_V2)
    assert tiene_prefijo_versionado(encrypted)
    plaintext, formato = decrypt_con_formato(encrypted, master_key, b"tenant|key|anthropic")
    assert plaintext == b"sk-secreto"
    assert formato == FORMATO_CON_DATOS_ASOCIADOS


def test_descifrar_con_otros_datos_asociados_falla() -> None:
    master_key = generate_master_key()
    encrypted = encrypt(b"sk-secreto", master_key, b"tenant|key-a|anthropic")
    with pytest.raises(CryptoError):
        decrypt(encrypted, master_key, b"tenant|key-b|anthropic")


def test_formato_versionado_no_descifra_sin_datos_asociados() -> None:
    master_key = generate_master_key()
    encrypted = encrypt(b"sk-secreto", master_key, b"tenant|key|anthropic")
    with pytest.raises(CryptoError):
        decrypt(encrypted, master_key)


def test_quitar_el_prefijo_no_convierte_el_valor_en_formato_viejo() -> None:
    """Sin el prefijo queda `nonce || ct+tag`, pero el tag cubre los datos asociados."""
    master_key = generate_master_key()
    datos = b"tenant|key|anthropic"
    encrypted = encrypt(b"sk-secreto", master_key, datos)
    sin_prefijo = encrypted[len(PREFIJO_V2) :]
    with pytest.raises(CryptoError):
        decrypt(sin_prefijo, master_key, datos)
    with pytest.raises(CryptoError):
        decrypt(sin_prefijo, master_key)


def test_sin_datos_asociados_el_formato_no_cambia() -> None:
    """Quien no pasa datos asociados (otros servicios) sigue escribiendo el formato 1."""
    master_key = generate_master_key()
    encrypted = encrypt(b"plaintext", master_key)
    assert len(encrypted) == NONCE_SIZE + len(b"plaintext") + 16
    assert decrypt_con_formato(encrypted, master_key) == (b"plaintext", FORMATO_SIN_DATOS_ASOCIADOS)


def test_valor_en_formato_viejo_se_lee_aunque_se_pasen_datos_asociados() -> None:
    master_key = generate_master_key()
    viejo = encrypt(b"sk-guardada-antes", master_key)
    plaintext, formato = decrypt_con_formato(viejo, master_key, b"tenant|key|anthropic")
    assert plaintext == b"sk-guardada-antes"
    assert formato == FORMATO_SIN_DATOS_ASOCIADOS


def test_valor_viejo_cuyo_nonce_empieza_como_el_prefijo_se_lee_igual() -> None:
    """El formato viejo son bytes al azar: puede empezar como el prefijo.

    El prefijo solo no decide el formato; decide que autentique.
    """
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    master_key = generate_master_key()
    nonce = PREFIJO_V2[:NONCE_SIZE]
    resto = PREFIJO_V2[NONCE_SIZE:]
    # AES-GCM cifra byte a byte: de los 256 primeros bytes posibles del texto,
    # exactamente uno hace que el cifrado empiece con el resto del prefijo.
    assert len(resto) == 1
    for primero in range(256):
        plaintext = bytes([primero]) + b"-valor-guardado-antes"
        viejo = nonce + AESGCM(master_key).encrypt(nonce, plaintext, None)
        if viejo.startswith(PREFIJO_V2):
            break
    else:  # pragma: no cover
        pytest.fail("no se encontro un valor viejo con el prefijo")
    assert tiene_prefijo_versionado(viejo)
    assert decrypt_con_formato(viejo, master_key, b"tenant|key|anthropic") == (
        plaintext,
        FORMATO_SIN_DATOS_ASOCIADOS,
    )


def test_tampering_en_formato_versionado_falla() -> None:
    master_key = generate_master_key()
    datos = b"tenant|key|anthropic"
    tampered = bytearray(encrypt(b"sk-secreto", master_key, datos))
    tampered[-1] ^= 0xFF
    with pytest.raises(CryptoError):
        decrypt(bytes(tampered), master_key, datos)


def test_datos_asociados_que_no_son_bytes_se_rechazan() -> None:
    master_key = generate_master_key()
    with pytest.raises(CryptoError, match="associated_data debe ser bytes"):
        encrypt(b"x", master_key, "tenant|key")  # type: ignore[arg-type]
