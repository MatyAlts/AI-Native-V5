"""Un evento que llega antes que su anterior se persiste en cuanto ese entra.

Dos eventos del mismo episodio publicados casi a la vez pueden llegar al
stream en orden inverso (tipico: `episodio_cerrado` delante del
`tutor_respondio` del ultimo turno). Antes, el adelantado fallaba su primera
entrega y recien volvia a intentarse con el reclamo, un minuto despues: el
cierre del alumno quedaba ese minuto "procesandose".

Aca se prueba la orquestacion del worker con un `_persist_event` de mentira
que respeta el orden de `seq`; la regla real de `seq` la cubren los tests de
`_persist_event`.
"""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import AsyncMock

import pytest
from ctr_service.workers import partition_worker
from ctr_service.workers.partition_worker import (
    ADELANTADO_ESPERA_MAX_SEGUNDOS,
    PartitionConfig,
    PartitionWorker,
    SeqAdelantadoError,
)


def _mensaje(seq: int, tipo: str = "edicion_codigo") -> dict[bytes, bytes]:
    return {b"payload": json.dumps({"seq": seq, "event_type": tipo}).encode()}


class _Cadena:
    """Hace de `_persist_event`: acepta solo el `seq` que sigue."""

    def __init__(self, esperado: int = 0) -> None:
        self.esperado = esperado
        self.persistidos: list[int] = []
        self.falla_con: Exception | None = None

    async def __call__(self, event: dict[str, Any]) -> dict[str, Any] | None:
        if self.falla_con is not None:
            raise self.falla_con
        seq = int(event["seq"])
        if seq > self.esperado:
            raise SeqAdelantadoError(f"Seq inesperado: recibido={seq} esperado={self.esperado}")
        if seq < self.esperado:
            raise ValueError(f"Seq inesperado: recibido={seq} esperado={self.esperado}")
        self.persistidos.append(seq)
        self.esperado += 1
        if event["event_type"] == "episodio_cerrado":
            return {"episode_id": "e", "total_events": self.esperado}
        return None


def _worker(cadena: _Cadena) -> tuple[PartitionWorker, AsyncMock, AsyncMock]:
    redis_falso = AsyncMock()
    productor = AsyncMock()
    w = PartitionWorker(
        PartitionConfig(partition=0),
        redis_falso,
        session_factory=AsyncMock(),
        attestation_producer=productor,
    )
    w._persist_event = cadena  # type: ignore[method-assign]
    w._get_attempts = AsyncMock(return_value=1)  # type: ignore[method-assign]
    w._move_to_dlq = AsyncMock()  # type: ignore[method-assign]
    return w, redis_falso, productor


async def test_el_cierre_adelantado_entra_apenas_llega_su_anterior() -> None:
    cadena = _Cadena(esperado=2)
    w, redis_falso, productor = _worker(cadena)

    # Llega primero el cierre (seq 3) y despues el evento que le faltaba (seq 2).
    await w._process_message("m-3", _mensaje(3, "episodio_cerrado"))
    assert cadena.persistidos == []
    assert redis_falso.xack.await_count == 0, "el adelantado no se confirma sin persistirlo"

    await w._process_message("m-2", _mensaje(2))
    await w._reintentar_adelantados()

    assert cadena.persistidos == [2, 3]
    assert redis_falso.xack.await_count == 2
    assert w._adelantados == {}
    productor.publish.assert_awaited_once()  # el cierre pide su attestation
    w._move_to_dlq.assert_not_awaited()


async def test_varios_adelantados_entran_en_orden_de_seq() -> None:
    cadena = _Cadena(esperado=1)
    w, _, _ = _worker(cadena)

    await w._process_message("m-3", _mensaje(3))
    await w._process_message("m-2", _mensaje(2))
    await w._process_message("m-1", _mensaje(1))
    await w._reintentar_adelantados()

    assert cadena.persistidos == [1, 2, 3]
    assert w._adelantados == {}


async def test_mientras_no_llega_el_anterior_sigue_esperando_sin_dlq() -> None:
    cadena = _Cadena(esperado=2)
    w, redis_falso, _ = _worker(cadena)

    await w._process_message("m-4", _mensaje(4))
    await w._reintentar_adelantados()
    await w._reintentar_adelantados()

    assert cadena.persistidos == []
    assert "m-4" in w._adelantados
    assert redis_falso.xack.await_count == 0
    w._move_to_dlq.assert_not_awaited()


async def test_pasado_el_plazo_lo_suelta_para_el_reclamo_comun(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cadena = _Cadena(esperado=2)
    w, redis_falso, _ = _worker(cadena)
    reloj = [1000.0]
    monkeypatch.setattr(partition_worker.time, "monotonic", lambda: reloj[0])

    await w._process_message("m-4", _mensaje(4))
    reloj[0] += ADELANTADO_ESPERA_MAX_SEGUNDOS + 1
    await w._reintentar_adelantados()

    # Ya no lo tiene presente: queda pendiente en Redis, sin confirmar, para
    # que el reclamo lo reintente con sus reglas (intentos, DLQ, hueco).
    assert w._adelantados == {}
    assert redis_falso.xack.await_count == 0
    w._move_to_dlq.assert_not_awaited()


async def test_un_seq_atrasado_no_entra_al_reintento_rapido() -> None:
    cadena = _Cadena(esperado=5)
    w, _, _ = _worker(cadena)

    await w._process_message("m-1", _mensaje(1))

    assert w._adelantados == {}


async def test_si_el_reintento_falla_por_otra_cosa_lo_suelta() -> None:
    cadena = _Cadena(esperado=2)
    w, redis_falso, _ = _worker(cadena)

    await w._process_message("m-3", _mensaje(3))
    cadena.falla_con = RuntimeError("otra falla")
    await w._reintentar_adelantados()

    assert w._adelantados == {}
    assert redis_falso.xack.await_count == 0
