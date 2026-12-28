"""ANV5-CTR-002: el consumer comprueba el MAC del pedido antes de firmar y no
emite una segunda attestation distinta para el mismo episodio.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient
from integrity_attestation_service.config import settings
from integrity_attestation_service.main import app
from integrity_attestation_service.services.journal import IndiceDeJournal
from integrity_attestation_service.services.request_mac import (
    MAC_VERSION,
    ConfiguracionDeMacError,
    calcular_mac,
    mac_valido,
    serializar_pedido,
    validar_configuracion,
)
from integrity_attestation_service.services.signing import (
    compute_canonical_buffer,
    load_keypair_with_failsafe,
    verify_buffer,
)
from integrity_attestation_service.workers.attestation_consumer import (
    DLQ_STREAM,
    AttestationConsumer,
)

_PEDIDO: dict[str, Any] = {
    "episode_id": "11111111-2222-3333-4444-555555555555",
    "tenant_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
    "final_chain_hash": "0123456789abcdef" * 4,
    "total_events": 42,
    "ts_episode_closed": "2026-04-27T10:30:00Z",
}
# Clave de prueba, sin valor fuera de este archivo.
_CLAVE = "clave-de-prueba-solo-para-tests-0123456789"
# Vector fijo, el mismo que en
# apps/ctr-service/tests/unit/test_anv5_ctr_002_cotejo_del_worker.py.
# Si cambia aca tiene que cambiar alla: es lo que ata a los dos servicios.
_SERIALIZADO = (
    b'["attestation-request","v1","11111111-2222-3333-4444-555555555555",'
    b'"aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",'
    b'"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",'
    b'42,"2026-04-27T10:30:00Z"]'
)
# Buffer que firma Ed25519 para ese pedido. No lo cambia esta correccion.
_BUFFER_FIRMADO = (
    b"11111111-2222-3333-4444-555555555555|aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee|"
    b"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef|42|"
    b"2026-04-27T10:30:00Z|1.0.0"
)


@pytest.fixture(autouse=True)
def _log_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "attestation_log_dir", tmp_path)


def _claves() -> tuple[Any, Any, str]:
    return load_keypair_with_failsafe(
        private_path=settings.attestation_private_key_path,
        public_path=settings.attestation_public_key_path,
        environment="development",
    )


def _consumer(hmac_key: str = _CLAVE, exigir_mac: bool = False) -> AttestationConsumer:
    private_key, _, pubkey_id = _claves()
    return AttestationConsumer(
        redis_client=AsyncMock(),
        private_key=private_key,
        signer_pubkey_id=pubkey_id,
        hmac_key=hmac_key,
        exigir_mac=exigir_mac,
    )


def _mensaje(pedido: dict[str, Any], mac: str | None, version: str = "v1") -> dict[bytes, bytes]:
    fields = {b"payload": json.dumps(pedido).encode()}
    if mac is not None:
        fields[b"mac"] = mac.encode()
        fields[b"mac_version"] = version.encode()
    return fields


def _lineas(tmp_path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(linea)
        for archivo in sorted(tmp_path.glob("attestations-*.jsonl"))
        for linea in archivo.read_text(encoding="utf-8").splitlines()
    ]


def _fue_a_dlq_sin_firmar(consumer: AttestationConsumer, tmp_path: Path, motivo: str) -> None:
    assert _lineas(tmp_path) == []
    consumer.redis.xadd.assert_awaited_once()
    stream, campos = consumer.redis.xadd.call_args.args
    assert stream == DLQ_STREAM
    assert campos["error"].startswith(motivo)
    consumer.redis.xack.assert_awaited_once()


# ── Serializacion y MAC ───────────────────────────────────────────────


def test_serializacion_del_pedido_es_la_v1_fijada() -> None:
    assert MAC_VERSION == "v1"
    assert serializar_pedido(_PEDIDO) == _SERIALIZADO
    assert (
        calcular_mac(_CLAVE, _PEDIDO)
        == hmac.new(_CLAVE.encode(), _SERIALIZADO, hashlib.sha256).hexdigest()
    )


def test_el_mac_no_se_calcula_sobre_el_buffer_firmado() -> None:
    assert serializar_pedido(_PEDIDO) != _BUFFER_FIRMADO
    assert compute_canonical_buffer(**_PEDIDO) == _BUFFER_FIRMADO


def test_mac_valido_rechaza_otra_clave_otra_version_y_pedido_incompleto() -> None:
    mac = calcular_mac(_CLAVE, _PEDIDO)
    assert mac_valido(_CLAVE, _PEDIDO, mac, "v1") is True
    assert mac_valido(_CLAVE + "x", _PEDIDO, mac, "v1") is False
    assert mac_valido(_CLAVE, _PEDIDO, mac, "v2") is False
    assert mac_valido(_CLAVE, _PEDIDO, mac, "") is False
    assert mac_valido(_CLAVE, {"episode_id": "x"}, mac, "v1") is False
    assert mac_valido(_CLAVE, _PEDIDO, "ñ", "v1") is False


def test_validar_configuracion() -> None:
    validar_configuracion("", False)  # transicion: arranca
    validar_configuracion(_CLAVE, True)
    with pytest.raises(ConfiguracionDeMacError):
        validar_configuracion("", True)
    with pytest.raises(ConfiguracionDeMacError):
        validar_configuracion("corta", False)


# ── Consumer: MAC ─────────────────────────────────────────────────────


async def test_mac_valido_firma_el_mismo_buffer_de_siempre(tmp_path: Path) -> None:
    consumer = _consumer()

    await consumer._process_message("1-0", _mensaje(_PEDIDO, calcular_mac(_CLAVE, _PEDIDO)))

    (linea,) = _lineas(tmp_path)
    assert {k: linea[k] for k in _PEDIDO} == _PEDIDO
    assert linea["schema_version"] == "1.0.0"
    assert verify_buffer(_claves()[1], _BUFFER_FIRMADO, linea["signature"]) is True
    consumer.redis.xack.assert_awaited_once()
    consumer.redis.xadd.assert_not_awaited()


async def test_mac_ausente_va_a_dlq_sin_firmar(tmp_path: Path) -> None:
    consumer = _consumer()
    await consumer._process_message("1-0", _mensaje(_PEDIDO, None))
    _fue_a_dlq_sin_firmar(consumer, tmp_path, "mac_ausente")


async def test_mac_invalido_va_a_dlq_sin_firmar(tmp_path: Path) -> None:
    consumer = _consumer()
    await consumer._process_message("1-0", _mensaje(_PEDIDO, "0" * 64))
    _fue_a_dlq_sin_firmar(consumer, tmp_path, "mac_invalido")


async def test_mac_de_otro_pedido_va_a_dlq_sin_firmar(tmp_path: Path) -> None:
    """Un MAC genuino no sirve para otro hash final."""
    consumer = _consumer()
    alterado = {**_PEDIDO, "final_chain_hash": "f" * 64}
    await consumer._process_message("1-0", _mensaje(alterado, calcular_mac(_CLAVE, _PEDIDO)))
    _fue_a_dlq_sin_firmar(consumer, tmp_path, "mac_invalido")


async def test_mac_con_version_desconocida_va_a_dlq(tmp_path: Path) -> None:
    consumer = _consumer()
    await consumer._process_message(
        "1-0", _mensaje(_PEDIDO, calcular_mac(_CLAVE, _PEDIDO), version="v0")
    )
    _fue_a_dlq_sin_firmar(consumer, tmp_path, "mac_invalido")


async def test_modo_estricto_sin_clave_no_firma(tmp_path: Path) -> None:
    consumer = _consumer(hmac_key="", exigir_mac=True)
    await consumer._process_message("1-0", _mensaje(_PEDIDO, None))
    _fue_a_dlq_sin_firmar(consumer, tmp_path, "mac_no_verificable")


async def test_transicion_sin_clave_firma_y_avisa(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    consumer = _consumer(hmac_key="")
    with caplog.at_level("WARNING"):
        await consumer._process_message("1-0", _mensaje(_PEDIDO, None))

    assert len(_lineas(tmp_path)) == 1
    assert "attestation_sin_verificar_mac" in caplog.text


# ── Consumer: una attestation por episodio ────────────────────────────


async def test_pedido_repetido_no_duplica_la_linea(tmp_path: Path) -> None:
    consumer = _consumer()
    mensaje = _mensaje(_PEDIDO, calcular_mac(_CLAVE, _PEDIDO))

    await consumer._process_message("1-0", mensaje)
    await consumer._process_message("2-0", mensaje)

    assert len(_lineas(tmp_path)) == 1
    assert consumer.redis.xack.await_count == 2
    consumer.redis.xadd.assert_not_awaited()


async def test_segunda_attestation_con_otro_hash_no_se_firma(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    consumer = _consumer()
    await consumer._process_message("1-0", _mensaje(_PEDIDO, calcular_mac(_CLAVE, _PEDIDO)))
    otro = {**_PEDIDO, "final_chain_hash": "f" * 64}

    with caplog.at_level("ERROR"):
        await consumer._process_message("2-0", _mensaje(otro, calcular_mac(_CLAVE, otro)))

    (linea,) = _lineas(tmp_path)
    assert linea["final_chain_hash"] == _PEDIDO["final_chain_hash"]
    stream, campos = consumer.redis.xadd.call_args.args
    assert stream == DLQ_STREAM
    assert campos["error"].startswith("episodio_ya_atestado")
    assert "attestation_pedido_rechazado" in caplog.text
    assert consumer.redis.xack.await_count == 2


async def test_el_control_sobrevive_a_un_reinicio(tmp_path: Path) -> None:
    """Un consumer nuevo arma el indice con lo que ya esta en el journal."""
    await _consumer()._process_message("1-0", _mensaje(_PEDIDO, calcular_mac(_CLAVE, _PEDIDO)))
    otro = {**_PEDIDO, "total_events": 43}

    indice = IndiceDeJournal(tmp_path)
    assert indice.cotejar(**_PEDIDO).estado == "repetido"
    assert indice.cotejar(**otro).estado == "conflicto"
    assert (
        indice.cotejar(**{**_PEDIDO, "episode_id": "2" * 8 + _PEDIDO["episode_id"][8:]}).estado
        == "nuevo"
    )


def test_indice_saltea_lineas_ilegibles_y_espera_la_linea_incompleta(tmp_path: Path) -> None:
    archivo = tmp_path / "attestations-2026-04-27.jsonl"
    completa = {
        **_PEDIDO,
        "ts_attested": "2026-04-27T10:31:00Z",
        "signer_pubkey_id": "26f7cf0749b5",
        "signature": "a" * 128,
        "schema_version": "1.0.0",
    }
    archivo.write_text("basura\n" + json.dumps(completa)[:40], encoding="utf-8")
    indice = IndiceDeJournal(tmp_path)
    assert indice.cotejar(**_PEDIDO).estado == "nuevo"

    archivo.write_text("basura\n" + json.dumps(completa) + "\n", encoding="utf-8")
    assert indice.cotejar(**_PEDIDO).estado == "repetido"


# ── POST: mismo control sobre el mismo journal ────────────────────────


async def test_post_repetido_no_duplica_y_post_distinto_da_409(tmp_path: Path) -> None:
    private_key, public_key, pubkey_id = _claves()
    app.state.signing = {
        "private_key": private_key,
        "public_key": public_key,
        "pubkey_id": pubkey_id,
    }
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        primero = await c.post("/api/v1/attestations", json=_PEDIDO)
        repetido = await c.post("/api/v1/attestations", json=_PEDIDO)
        distinto = await c.post(
            "/api/v1/attestations", json={**_PEDIDO, "final_chain_hash": "f" * 64}
        )

    assert primero.status_code == 201
    assert repetido.status_code == 201
    assert repetido.json() == primero.json()
    assert distinto.status_code == 409
    assert len(_lineas(tmp_path)) == 1
