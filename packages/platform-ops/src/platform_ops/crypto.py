"""AES-GCM encryption helper compartido para el storage at-rest de BYOK.

ADR-038 (Sec 5 epic ai-native-completion-and-byok): las API keys de BYOK se
persisten encriptadas en `byok_keys.encrypted_value` con AES-256-GCM. La
master key vive como env var `BYOK_MASTER_KEY` (32 bytes base64) en el pod
del ai-gateway. Rotacion procedural via runbook (no automatica).

API:
    encrypted = encrypt(plaintext_bytes, master_key)
    plaintext = decrypt(encrypted, master_key)

Implementacion:
- AES-GCM provee confidencialidad + integridad (AEAD): tampering del
  ciphertext lanza `cryptography.exceptions.InvalidTag` al decrypt.
- Nonce de 12 bytes generado fresh por encryption (reuso de nonce con
  misma key compromete catastroficamente AES-GCM).
- Output binario empaquetado: `nonce (12) || ciphertext_with_tag` —
  estructura plana, facil de almacenar como BYTEA en Postgres.

Formato versionado con datos asociados (ANV5-CRYPTO-001):
- Si se pasa `associated_data`, la salida es
  `PREFIJO_V2 || nonce (12) || ciphertext_with_tag` y los datos asociados
  (con el prefijo adelante) quedan autenticados: descifrar con otros datos
  asociados falla. Sirve para atar un valor a su fila (BYOK usa
  `tenant_id|key_id|provider`), de modo que copiarlo a otra fila no descifre.
- Sin `associated_data` la salida es la de siempre (formato 1). Lo ya
  guardado en formato 1 se sigue leyendo.
- Como el formato 1 son bytes al azar, ningun prefijo es imposible en el.
  Por eso el formato NO se decide solo por el prefijo: un valor es formato 2
  si empieza con el prefijo Y autentica con los datos asociados; si no, se
  intenta como formato 1. `decrypt_con_formato` informa cual fue.

NO loguea plaintext ni la master key. Si necesitas debug, hashea con
sha256 los bytes y comparti el hash, NO el valor.
"""

from __future__ import annotations

import os

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

NONCE_SIZE = 12  # AES-GCM standard
MASTER_KEY_SIZE = 32  # AES-256
TAG_SIZE = 16  # tag GCM

FORMATO_SIN_DATOS_ASOCIADOS = 1
FORMATO_CON_DATOS_ASOCIADOS = 2
# Marca del formato 2. Va adelante del nonce y tambien dentro de los datos
# autenticados, asi que no se puede quitar ni cambiar sin romper el tag. Una
# version futura usa otro prefijo (`anv5:aead:v3:`), no reutiliza este.
PREFIJO_V2 = b"anv5:aead:v2:"


class CryptoError(Exception):
    """Error de la API publica de este modulo (wraps InvalidTag, ValueError)."""


def _validar_master_key(master_key: bytes) -> None:
    if len(master_key) != MASTER_KEY_SIZE:
        raise CryptoError(
            f"master_key debe ser exactamente {MASTER_KEY_SIZE} bytes "
            f"(recibido {len(master_key)} bytes). "
            f"Generar con: os.urandom({MASTER_KEY_SIZE}) o openssl rand 32"
        )


def tiene_prefijo_versionado(encrypted: bytes) -> bool:
    """True si `encrypted` empieza con la marca del formato 2.

    Es un chequeo barato para inventarios (no descifra). La respuesta
    definitiva la da `decrypt_con_formato`.
    """
    return encrypted.startswith(PREFIJO_V2)


def encrypt(plaintext: bytes, master_key: bytes, associated_data: bytes | None = None) -> bytes:
    """Encripta `plaintext` con `master_key`.

    Sin `associated_data` devuelve `nonce || ciphertext+tag` (formato 1). Con
    `associated_data` devuelve `PREFIJO_V2 || nonce || ciphertext+tag`
    (formato 2) y solo descifra quien presente los mismos datos asociados.

    El nonce se genera fresh cada vez (12 bytes random). Reusarlo con la
    misma master_key destruye la seguridad de AES-GCM.
    """
    _validar_master_key(master_key)
    if not isinstance(plaintext, bytes):
        raise CryptoError(f"plaintext debe ser bytes, recibido {type(plaintext).__name__}")
    if associated_data is not None and not isinstance(associated_data, bytes):
        raise CryptoError(
            f"associated_data debe ser bytes, recibido {type(associated_data).__name__}"
        )

    aesgcm = AESGCM(master_key)
    nonce = os.urandom(NONCE_SIZE)
    if associated_data is None:
        return nonce + aesgcm.encrypt(nonce, plaintext, associated_data=None)
    ct_with_tag = aesgcm.encrypt(nonce, plaintext, associated_data=PREFIJO_V2 + associated_data)
    return PREFIJO_V2 + nonce + ct_with_tag


def decrypt_con_formato(
    encrypted: bytes, master_key: bytes, associated_data: bytes | None = None
) -> tuple[bytes, int]:
    """Descifra y dice en que formato estaba el valor.

    Devuelve `(plaintext, formato)` con `formato` igual a
    `FORMATO_CON_DATOS_ASOCIADOS` o `FORMATO_SIN_DATOS_ASOCIADOS`. Un valor
    en formato 2 solo descifra con los mismos `associated_data` con los que
    se cifro; un valor en formato 1 descifra sin mirarlos (compatibilidad con
    lo ya guardado). Lanza `CryptoError` ante tampering, datos asociados
    distintos o key incorrecta.
    """
    _validar_master_key(master_key)
    if not isinstance(encrypted, bytes):
        raise CryptoError(f"encrypted debe ser bytes, recibido {type(encrypted).__name__}")
    if associated_data is not None and not isinstance(associated_data, bytes):
        raise CryptoError(
            f"associated_data debe ser bytes, recibido {type(associated_data).__name__}"
        )
    if len(encrypted) < NONCE_SIZE + TAG_SIZE:
        raise CryptoError(
            f"encrypted demasiado corto ({len(encrypted)} bytes); minimo {NONCE_SIZE + TAG_SIZE}"
        )

    aesgcm = AESGCM(master_key)
    cuerpo = encrypted[len(PREFIJO_V2) :]
    if (
        associated_data is not None
        and tiene_prefijo_versionado(encrypted)
        and len(cuerpo) >= NONCE_SIZE + TAG_SIZE
    ):
        try:
            plaintext = aesgcm.decrypt(
                cuerpo[:NONCE_SIZE],
                cuerpo[NONCE_SIZE:],
                associated_data=PREFIJO_V2 + associated_data,
            )
        except Exception:
            # No autentico como formato 2. Puede ser un valor en formato 1
            # cuyo nonce al azar empieza igual que el prefijo: se prueba abajo.
            pass
        else:
            return plaintext, FORMATO_CON_DATOS_ASOCIADOS

    try:
        plaintext = aesgcm.decrypt(
            encrypted[:NONCE_SIZE], encrypted[NONCE_SIZE:], associated_data=None
        )
    except Exception as exc:  # cryptography.exceptions.InvalidTag y similares
        # NO incluir master_key ni ciphertext en el mensaje del error
        raise CryptoError(
            "Decryption fallo: tampering detectado o master key incorrecta "
            "(o datos asociados distintos)"
        ) from exc
    return plaintext, FORMATO_SIN_DATOS_ASOCIADOS


def decrypt(encrypted: bytes, master_key: bytes, associated_data: bytes | None = None) -> bytes:
    """Inverso de `encrypt`. Lanza `CryptoError` ante tampering o key incorrecta.

    Acepta los dos formatos (ver `decrypt_con_formato`). Un valor cifrado con
    datos asociados exige los mismos para descifrar.
    """
    return decrypt_con_formato(encrypted, master_key, associated_data)[0]


def generate_master_key() -> bytes:
    """Genera 32 bytes random para usar como master key.

    En produccion: usar `openssl rand -base64 32` y guardar como env var.
    Esta funcion existe para tests y bootstrap inicial.
    """
    return os.urandom(MASTER_KEY_SIZE)
