"""ANV5-CTR-002: el worker no confia en el tenant del mensaje y arma el pedido
de attestation con lo persistido; el productor autentica el pedido con un MAC.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from ctr_service.services.attestation_producer import (
    MAC_FIELD,
    MAC_VERSION,
    MAC_VERSION_FIELD,
    AttestationProducer,
    calcular_mac,
    serializar_pedido,
)
from ctr_service.workers import partition_worker
from ctr_service.workers.partition_worker import (
    PartitionConfig,
    PartitionWorker,
    TenantNoCoincideError,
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
# apps/integrity-attestation-service/tests/unit/test_anv5_ctr_002_pedidos.py.
# Si cambia aca tiene que cambiar alla: es lo que ata a los dos servicios.
_SERIALIZADO = (
    b'["attestation-request","v1","11111111-2222-3333-4444-555555555555",'
    b'"aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",'
    b'"0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",'
    b'42,"2026-04-27T10:30:00Z"]'
)


# ── Productor: MAC del pedido ─────────────────────────────────────────


def test_serializacion_del_pedido_es_la_v1_fijada() -> None:
    assert MAC_VERSION == "v1"
    assert serializar_pedido(_PEDIDO) == _SERIALIZADO
    assert (
        calcular_mac(_CLAVE, _PEDIDO)
        == hmac.new(_CLAVE.encode(), _SERIALIZADO, hashlib.sha256).hexdigest()
    )


def test_serializacion_normaliza_uuid_y_total() -> None:
    otro = {**_PEDIDO, "episode_id": UUID(_PEDIDO["episode_id"]), "total_events": "42"}
    assert serializar_pedido(otro) == _SERIALIZADO


async def test_publish_con_clave_agrega_mac_y_no_cambia_el_payload() -> None:
    redis_mock = AsyncMock()
    redis_mock.xadd.return_value = b"1-0"

    await AttestationProducer(redis_mock, hmac_key=_CLAVE).publish(dict(_PEDIDO))

    fields = redis_mock.xadd.call_args.args[1]
    assert json.loads(fields["payload"]) == _PEDIDO
    assert fields[MAC_FIELD] == calcular_mac(_CLAVE, _PEDIDO)
    assert fields[MAC_VERSION_FIELD] == "v1"


async def test_publish_calcula_el_mac_sobre_el_ts_ya_normalizado() -> None:
    redis_mock = AsyncMock()
    redis_mock.xadd.return_value = b"1-0"
    con_offset = {**_PEDIDO, "ts_episode_closed": "2026-04-27T10:30:00+00:00"}

    await AttestationProducer(redis_mock, hmac_key=_CLAVE).publish(con_offset)

    fields = redis_mock.xadd.call_args.args[1]
    assert fields[MAC_FIELD] == calcular_mac(_CLAVE, _PEDIDO)


async def test_publish_sin_clave_no_agrega_mac() -> None:
    redis_mock = AsyncMock()
    redis_mock.xadd.return_value = b"1-0"

    await AttestationProducer(redis_mock).publish(dict(_PEDIDO))

    assert set(redis_mock.xadd.call_args.args[1]) == {"payload"}


# ── Worker: tenant del mensaje contra el del episodio ─────────────────


def _evento(tenant_id: UUID, episode_id: UUID, **extra: Any) -> dict[str, Any]:
    return {
        "tenant_id": str(tenant_id),
        "episode_id": str(episode_id),
        "event_uuid": str(uuid4()),
        "seq": 3,
        "event_type": "edicion_codigo",
        "ts": "2026-04-27T10:30:00Z",
        "payload": {},
        "prompt_system_hash": "a" * 64,
        "prompt_system_version": "v1",
        "classifier_config_hash": "b" * 64,
        **extra,
    }


def _worker(redis_mock: Any = None) -> PartitionWorker:
    return PartitionWorker(
        config=PartitionConfig(partition=0),
        redis_client=redis_mock or MagicMock(),
        session_factory=MagicMock(),
    )


def _sesion_con_episodio(monkeypatch: pytest.MonkeyPatch, ep: Any) -> MagicMock:
    session = MagicMock()
    session.get = AsyncMock(return_value=ep)
    session.execute = AsyncMock()

    @asynccontextmanager
    async def _tenant_session(_tenant_id: UUID):  # type: ignore[no-untyped-def]
        yield session

    monkeypatch.setattr(partition_worker, "tenant_session", _tenant_session)
    return session


async def test_persist_event_rechaza_tenant_distinto_al_del_episodio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    episode_id = uuid4()
    ep = SimpleNamespace(id=episode_id, tenant_id=uuid4(), events_count=3)
    session = _sesion_con_episodio(monkeypatch, ep)

    with pytest.raises(TenantNoCoincideError):
        await _worker()._persist_event(_evento(uuid4(), episode_id))

    session.execute.assert_not_awaited()  # no inserto ni consulto nada mas
    assert ep.events_count == 3


async def test_tenant_distinto_va_a_la_dlq_sin_tocar_el_episodio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """DLQ inmediata y con alerta; ni `dead_letters`, ni marca, ni contador."""
    episode_id = uuid4()
    session = _sesion_con_episodio(
        monkeypatch, SimpleNamespace(id=episode_id, tenant_id=uuid4(), events_count=3)
    )
    redis_mock = MagicMock()
    redis_mock.xadd = AsyncMock()
    redis_mock.xack = AsyncMock()
    redis_mock.set = AsyncMock()
    worker = _worker(redis_mock)
    worker._move_to_dlq = AsyncMock()  # type: ignore[method-assign]
    productor = AsyncMock()
    worker.attestation_producer = productor

    raw = json.dumps(_evento(uuid4(), episode_id, event_type="episodio_cerrado")).encode()
    await worker._process_message("9-0", {b"payload": raw})

    redis_mock.xadd.assert_awaited_once()
    stream, campos = redis_mock.xadd.call_args.args
    assert stream == "ctr.dead"
    assert campos["causa"] == "tenant_no_coincide"
    assert campos["payload"] == raw
    redis_mock.xack.assert_awaited_once()
    worker._move_to_dlq.assert_not_awaited()
    redis_mock.set.assert_not_awaited()
    productor.publish.assert_not_awaited()
    session.add.assert_not_called()


# ── Worker: el pedido de attestation sale de lo persistido ────────────


def _sesion_con_cola(cola: Any) -> MagicMock:
    session = MagicMock()
    session.flush = AsyncMock()
    resultado = MagicMock()
    resultado.one_or_none.return_value = cola
    session.execute = AsyncMock(return_value=resultado)
    return session


async def test_pedido_de_attestation_usa_episodio_y_cola_persistidos() -> None:
    ep = SimpleNamespace(id=uuid4(), tenant_id=uuid4(), events_count=7, last_chain_hash="c" * 64)
    cola = SimpleNamespace(seq=6, chain_hash="c" * 64, event_type="episodio_cerrado")

    pedido = await PartitionWorker._pedido_de_attestation(
        _sesion_con_cola(cola),
        ep,
        "2026-04-27T10:30:00Z",  # type: ignore[arg-type]
    )

    assert pedido == {
        "episode_id": str(ep.id),
        "tenant_id": str(ep.tenant_id),
        "final_chain_hash": "c" * 64,
        "total_events": 7,
        "ts_episode_closed": "2026-04-27T10:30:00Z",
    }


@pytest.mark.parametrize(
    "cola",
    [
        None,
        SimpleNamespace(seq=9, chain_hash="c" * 64, event_type="episodio_cerrado"),
        SimpleNamespace(seq=6, chain_hash="d" * 64, event_type="episodio_cerrado"),
        SimpleNamespace(seq=6, chain_hash="c" * 64, event_type="edicion_codigo"),
    ],
)
async def test_no_pide_attestation_si_la_cola_no_es_el_cierre(cola: Any) -> None:
    """El cierre se persiste igual: solo se omite el pedido."""
    ep = SimpleNamespace(id=uuid4(), tenant_id=uuid4(), events_count=7, last_chain_hash="c" * 64)

    pedido = await PartitionWorker._pedido_de_attestation(
        _sesion_con_cola(cola),
        ep,
        "2026-04-27T10:30:00Z",  # type: ignore[arg-type]
    )

    assert pedido is None
