"""ANV5-CTR-006: un evento descartado a la DLQ deja un hueco visible y registrado.

Antes, al descartar un evento el worker reponia el contador de `seq` del tutor
al `events_count`: el evento siguiente ocupaba el `seq` del perdido y la cadena
quedaba contigua, sin rastro de la perdida.

Aca corren el `_persist_event`, el `_move_to_dlq` y el handler de `/verify`
reales contra un almacen en memoria (sin Postgres ni Redis):

  - el `seq` del evento descartado queda sin ocupar y registrado;
  - los eventos siguientes se persisten y encadenan con el ultimo persistido;
  - `/verify` informa el hueco registrado sin llamarlo cadena integra ni
    cadena invalida, y sigue marcando como invalido un hueco sin registro;
  - un episodio con huecos se cierra sin pedir attestation.
"""

from __future__ import annotations

import json
import types
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
import redis.asyncio as redis
from ctr_service.auth.dependencies import User
from ctr_service.models import DeadLetter, proximo_seq
from ctr_service.models.base import GENESIS_HASH
from ctr_service.routes import events as events_route
from ctr_service.services.hashing import (
    CADENA_CON_HUECOS_REGISTRADOS,
    CADENA_INTEGRA,
    CADENA_INVALIDA,
    compute_chain_hash,
    verify_chain_against_episode,
)
from ctr_service.workers import partition_worker
from ctr_service.workers.partition_worker import (
    MAX_SEQ_SALTEADOS,
    TUTOR_SEQ_KEY_PREFIX,
    PartitionConfig,
    PartitionWorker,
)
from sqlalchemy.dialects import postgresql

TENANT = UUID("11111111-1111-1111-1111-111111111111")
_BASE = datetime(2026, 5, 4, 12, 0, 0, tzinfo=UTC)


# ── Almacen en memoria ────────────────────────────────────────────────


class _Almacen:
    def __init__(self) -> None:
        self.episodio: Any = None
        self.eventos: list[types.SimpleNamespace] = []
        self.dead_letters: list[Any] = []


class _Resultado:
    def __init__(self, *, rowcount: int = 0, fila: Any = None, filas: list[Any] | None = None):
        self.rowcount = rowcount
        self._fila = fila
        self._filas = filas or []

    def scalar_one_or_none(self) -> Any:
        return self._fila

    def scalar_one(self) -> Any:
        return self._fila

    def one_or_none(self) -> Any:
        return self._fila

    def scalars(self) -> Any:
        return types.SimpleNamespace(all=lambda: self._filas)


class _Sesion:
    """Lo que el worker y el handler de verify le piden a la sesion."""

    def __init__(self, almacen: _Almacen) -> None:
        self.a = almacen

    async def get(self, _modelo: Any, _id: Any, with_for_update: bool = False) -> Any:
        return self.a.episodio

    def add(self, obj: Any) -> None:
        if isinstance(obj, DeadLetter):
            obj.id = len(self.a.dead_letters) + 1
            obj.moved_to_dlq_at = _BASE
            self.a.dead_letters.append(obj)
        else:
            # `_create_episode` agrega el episodio sin los defaults de columna.
            obj.events_count = obj.events_count or 0
            obj.seq_perdidos = obj.seq_perdidos or 0
            obj.last_chain_hash = obj.last_chain_hash or GENESIS_HASH
            obj.integrity_compromised = bool(obj.integrity_compromised)
            self.a.episodio = obj

    async def flush(self) -> None:
        return None

    async def execute(self, stmt: Any) -> _Resultado:  # noqa: PLR0911 - una rama por consulta
        txt = str(stmt).lower()
        if txt.startswith("insert into events"):
            valores = stmt.compile(dialect=postgresql.dialect()).params
            if any(e.event_uuid == valores["event_uuid"] for e in self.a.eventos):
                return _Resultado(rowcount=0)
            self.a.eventos.append(types.SimpleNamespace(**valores))
            return _Resultado(rowcount=1)
        if "from dead_letters" in txt:
            return _Resultado(filas=[d for d in self.a.dead_letters if d.hueco_desde is not None])
        if "from events" in txt:
            ordenados = sorted(self.a.eventos, key=lambda e: e.seq)
            if "desc" in txt:  # cola de la cadena, para el pedido de attestation
                return _Resultado(fila=ordenados[-1] if ordenados else None)
            if "event_uuid" in txt and "where" in txt and "episode_id =" not in txt:
                return _Resultado(fila=None)  # busqueda de duplicado por uuid
            return _Resultado(filas=ordenados)
        return _Resultado(fila=self.a.episodio)  # relectura del episodio


class _RedisFalso:
    """Contador del tutor en memoria, con el pipeline WATCH/MULTI que usa el worker."""

    def __init__(self, valores: dict[str, int] | None = None) -> None:
        self.valores: dict[str, Any] = dict(valores or {})
        self.xadd = AsyncMock()
        self.delete = AsyncMock()

    async def set(self, key: str, valor: Any, ex: int | None = None) -> None:
        self.valores[key] = valor

    def pipeline(self) -> Any:
        fuera = self

        class _Pipe:
            def __init__(self) -> None:
                self.pendientes: list[tuple[str, Any]] = []

            async def __aenter__(self) -> Any:
                return self

            async def __aexit__(self, *_: Any) -> None:
                return None

            async def watch(self, _key: str) -> None:
                return None

            async def unwatch(self) -> None:
                return None

            async def get(self, key: str) -> Any:
                v = fuera.valores.get(key)
                return None if v is None else str(v).encode()

            def multi(self) -> None:
                return None

            def set(self, key: str, valor: Any, ex: int | None = None) -> None:
                self.pendientes.append((key, valor))

            async def execute(self) -> None:
                for k, v in self.pendientes:
                    fuera.valores[k] = v

        return _Pipe()


def _montar(
    monkeypatch: pytest.MonkeyPatch, contador: int | None = None
) -> tuple[PartitionWorker, _Almacen, _RedisFalso, UUID]:
    almacen = _Almacen()
    episode_id = uuid4()

    @asynccontextmanager
    async def _tenant_session(_tenant_id: UUID):  # type: ignore[no-untyped-def]
        yield _Sesion(almacen)

    monkeypatch.setattr(partition_worker, "tenant_session", _tenant_session)
    redis_falso = _RedisFalso(
        {f"{TUTOR_SEQ_KEY_PREFIX}{episode_id}": contador} if contador is not None else None
    )
    worker = PartitionWorker(
        config=PartitionConfig(partition=0),
        redis_client=redis_falso,  # type: ignore[arg-type]
        session_factory=None,  # type: ignore[arg-type]
    )
    return worker, almacen, redis_falso, episode_id


def _evento(episode_id: UUID, seq: int, tipo: str = "edicion_codigo", **payload: Any) -> dict:
    if tipo == "episodio_abierto":
        payload = {
            "comision_id": str(uuid4()),
            "student_pseudonym": str(uuid4()),
            "problema_id": str(uuid4()),
        }
    return {
        "event_uuid": str(uuid4()),
        "episode_id": str(episode_id),
        "tenant_id": str(TENANT),
        "seq": seq,
        "event_type": tipo,
        "ts": (_BASE + timedelta(seconds=seq)).isoformat().replace("+00:00", "Z"),
        "payload": payload or {"snapshot": f"x = {seq}", "origin": "typed"},
        "prompt_system_hash": "a" * 64,
        "prompt_system_version": "v1.0.0",
        "classifier_config_hash": "b" * 64,
    }


async def _persistir(worker: PartitionWorker, episode_id: UUID, hasta: int) -> None:
    """Persiste los seq 0..hasta-1 por el camino real."""
    await worker._persist_event(_evento(episode_id, 0, "episodio_abierto"))
    for seq in range(1, hasta):
        await worker._persist_event(_evento(episode_id, seq))


async def _descartar(worker: PartitionWorker, evento: dict, error: str = "boom") -> None:
    await worker._move_to_dlq("9-0", {b"payload": json.dumps(evento).encode()}, error, 3)


async def _verify(monkeypatch: pytest.MonkeyPatch, almacen: _Almacen) -> Any:
    async def _ok(_user: Any, _ep: Any) -> None:
        return None

    monkeypatch.setattr(events_route, "assert_puede_leer_episodio", _ok)
    user = User(
        id=uuid4(), tenant_id=TENANT, email="x@y.z", roles=frozenset({"docente"}), realm="r"
    )
    return await events_route.verify_episode_chain(
        almacen.episodio.id,
        user=user,
        db=_Sesion(almacen),  # type: ignore[arg-type]
    )


def _contador(redis_falso: _RedisFalso, episode_id: UUID) -> int | None:
    v = redis_falso.valores.get(f"{TUTOR_SEQ_KEY_PREFIX}{episode_id}")
    return None if v is None else int(v)


# ── El hueco queda registrado y el episodio sigue ─────────────────────


async def test_evento_a_dlq_deja_el_hueco_y_el_siguiente_se_persiste(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # El tutor ya reservo los seq 0..3: su contador vale 4.
    worker, almacen, redis_falso, episode_id = _montar(monkeypatch, contador=4)
    await _persistir(worker, episode_id, 3)
    ep = almacen.episodio
    ancla_antes = ep.last_chain_hash

    await _descartar(worker, _evento(episode_id, 3, contenido="a\x00b"), "payload no guardable")

    # El seq 3 queda sin ocupar y registrado; el contador del tutor no baja.
    assert [e.seq for e in almacen.eventos] == [0, 1, 2]
    assert ep.events_count == 3
    assert ep.seq_perdidos == 1
    assert proximo_seq(ep) == 4
    assert ep.integrity_compromised is True
    assert ep.last_chain_hash == ancla_antes
    (dl,) = almacen.dead_letters
    assert (dl.seq, dl.hueco_desde, dl.hueco_hasta) == (3, 3, 3)
    assert dl.error_reason.startswith("[evento_no_procesable]")
    assert _contador(redis_falso, episode_id) == 4

    # El evento siguiente entra con su propio seq y encadena con el ultimo persistido.
    await worker._persist_event(_evento(episode_id, 4))
    await worker._persist_event(_evento(episode_id, 5))

    assert [e.seq for e in almacen.eventos] == [0, 1, 2, 4, 5]
    assert ep.events_count == 5
    assert ep.estado == "open"
    cuarto = almacen.eventos[3]
    assert cuarto.prev_chain_hash == almacen.eventos[2].chain_hash == ancla_antes
    assert cuarto.chain_hash == compute_chain_hash(cuarto.self_hash, ancla_antes)
    assert ep.last_chain_hash == almacen.eventos[-1].chain_hash

    # La cadena de lo persistido se verifica con las formulas de siempre.
    r = await _verify(monkeypatch, almacen)
    assert r.hashes_validos and r.conteo_coincide and r.ancla_coincide
    assert r.events_count == 5


async def test_un_seq_ya_usado_no_se_puede_reusar_despues_del_hueco(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Lo que antes pasaba: otro evento ocupaba el seq del perdido."""
    worker, almacen, _, episode_id = _montar(monkeypatch, contador=4)
    await _persistir(worker, episode_id, 3)
    await _descartar(worker, _evento(episode_id, 3))

    with pytest.raises(ValueError, match="recibido=3 esperado=4"):
        await worker._persist_event(_evento(episode_id, 3))
    assert [e.seq for e in almacen.eventos] == [0, 1, 2]


async def test_evento_adelantado_registra_tambien_los_seq_que_nunca_llegaron(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    worker, almacen, redis_falso, episode_id = _montar(monkeypatch, contador=6)
    await _persistir(worker, episode_id, 3)

    await _descartar(worker, _evento(episode_id, 5), "Seq inesperado: recibido=5 esperado=3")

    ep = almacen.episodio
    (dl,) = almacen.dead_letters
    assert (dl.seq, dl.hueco_desde, dl.hueco_hasta) == (5, 3, 5)
    assert dl.error_reason.startswith("[hueco_de_ingesta]")
    assert ep.seq_perdidos == 3
    assert _contador(redis_falso, episode_id) == 6

    await worker._persist_event(_evento(episode_id, 6))
    assert [e.seq for e in almacen.eventos] == [0, 1, 2, 6]

    r = await _verify(monkeypatch, almacen)
    assert r.estado_cadena == CADENA_CON_HUECOS_REGISTRADOS
    assert r.seqs_faltantes == 3


async def test_evento_con_seq_ya_ocupado_no_deja_hueco_y_sube_el_contador(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Contador del tutor atrasado: el evento nace con un seq que ya esta en la cadena."""
    worker, almacen, redis_falso, episode_id = _montar(monkeypatch, contador=2)
    await _persistir(worker, episode_id, 3)

    await _descartar(worker, _evento(episode_id, 1), "Seq inesperado: recibido=1 esperado=3")

    (dl,) = almacen.dead_letters
    assert (dl.seq, dl.hueco_desde, dl.hueco_hasta) == (1, None, None)
    assert almacen.episodio.seq_perdidos == 0
    assert almacen.episodio.integrity_compromised is True
    assert _contador(redis_falso, episode_id) == 3  # subio al proximo seq


async def test_el_contador_del_tutor_nunca_baja(monkeypatch: pytest.MonkeyPatch) -> None:
    """Bajarlo es lo que hacia que otro evento ocupara el seq del perdido."""
    worker, almacen, redis_falso, episode_id = _montar(monkeypatch, contador=9)
    await _persistir(worker, episode_id, 3)

    await _descartar(worker, _evento(episode_id, 3))
    await worker._reponer_contador_seq(episode_id, TENANT)

    assert proximo_seq(almacen.episodio) == 4
    assert _contador(redis_falso, episode_id) == 9


async def test_contador_ausente_se_crea_en_el_proximo_seq(monkeypatch: pytest.MonkeyPatch) -> None:
    worker, _, redis_falso, episode_id = _montar(monkeypatch)
    await _persistir(worker, episode_id, 3)

    await _descartar(worker, _evento(episode_id, 3))

    assert _contador(redis_falso, episode_id) == 4


async def test_salto_excesivo_no_registra_hueco_y_repone_el_contador(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lejos = 3 + MAX_SEQ_SALTEADOS
    worker, almacen, redis_falso, episode_id = _montar(monkeypatch, contador=lejos + 1)
    await _persistir(worker, episode_id, 3)

    await _descartar(worker, _evento(episode_id, lejos))

    (dl,) = almacen.dead_letters
    assert dl.hueco_desde is None and dl.hueco_hasta is None
    assert almacen.episodio.seq_perdidos == 0
    assert _contador(redis_falso, episode_id) == 3


async def test_evento_sin_seq_valido_se_archiva_sin_hueco(monkeypatch: pytest.MonkeyPatch) -> None:
    worker, almacen, _, episode_id = _montar(monkeypatch, contador=3)
    await _persistir(worker, episode_id, 3)

    await _descartar(worker, {**_evento(episode_id, 3), "seq": "no-es-numero"})

    (dl,) = almacen.dead_letters
    assert (dl.seq, dl.hueco_desde) == (0, None)
    assert almacen.episodio.seq_perdidos == 0


async def test_si_el_contador_cambia_mientras_se_alinea_se_borra_la_sesion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    worker, _, redis_falso, episode_id = _montar(monkeypatch, contador=1)
    await _persistir(worker, episode_id, 3)

    class _PipeQuePierde:
        async def __aenter__(self) -> Any:
            return self

        async def __aexit__(self, *_: Any) -> None:
            return None

        async def watch(self, _k: str) -> None:
            return None

        async def get(self, _k: str) -> Any:
            return b"1"

        def multi(self) -> None:
            return None

        def set(self, *_a: Any, **_k: Any) -> None:
            return None

        async def execute(self) -> None:
            raise redis.WatchError("cambio")

    redis_falso.pipeline = _PipeQuePierde  # type: ignore[method-assign,assignment]

    await worker._reponer_contador_seq(episode_id, TENANT)

    redis_falso.delete.assert_awaited_once_with(
        f"{partition_worker.TUTOR_SESSION_KEY_PREFIX}{episode_id}"
    )
    assert _contador(redis_falso, episode_id) == 1


# ── /verify ───────────────────────────────────────────────────────────


async def test_verify_sin_huecos_sigue_diciendo_cadena_integra(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    worker, almacen, _, episode_id = _montar(monkeypatch)
    await _persistir(worker, episode_id, 4)

    r = await _verify(monkeypatch, almacen)

    assert r.valid and r.message == "Cadena íntegra"
    assert r.estado_cadena == CADENA_INTEGRA
    assert r.seqs_faltantes == 0 and r.huecos_registrados == [] and r.seqs_sin_registro == []


async def test_verify_informa_el_hueco_registrado(monkeypatch: pytest.MonkeyPatch) -> None:
    worker, almacen, _, episode_id = _montar(monkeypatch, contador=4)
    await _persistir(worker, episode_id, 3)
    perdido = _evento(episode_id, 3)
    await _descartar(worker, perdido, "Seq inesperado: recibido=3 esperado=2")
    await worker._persist_event(_evento(episode_id, 4))

    r = await _verify(monkeypatch, almacen)

    # Ni "integra" ni "invalida": un tercer estado, con el detalle del hueco.
    assert r.estado_cadena == CADENA_CON_HUECOS_REGISTRADOS
    assert r.valid is False
    assert r.message != "Cadena íntegra" and not r.message.startswith("Cadena inválida")
    assert "dead_letters" in r.message and "(3)" in r.message
    assert r.hashes_validos and r.conteo_coincide and r.ancla_coincide
    assert r.seq_contiguo is False
    assert r.failing_seq is None
    assert r.integrity_compromised is True
    assert r.seqs_faltantes == 1
    assert r.seqs_sin_registro == []
    (h,) = r.huecos_registrados
    assert (h.seq_desde, h.seq_hasta, h.seq_del_evento) == (3, 3, 3)
    assert str(h.event_uuid) == perdido["event_uuid"]
    assert h.causa == "hueco_de_ingesta"
    assert h.dead_letter_id == 1


async def test_verify_informa_el_hueco_al_final_de_la_cadena(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """El ultimo evento se perdio: los seq persistidos son contiguos y aun asi falta uno."""
    worker, almacen, _, episode_id = _montar(monkeypatch, contador=4)
    await _persistir(worker, episode_id, 3)
    await _descartar(worker, _evento(episode_id, 3))

    r = await _verify(monkeypatch, almacen)

    assert r.estado_cadena == CADENA_CON_HUECOS_REGISTRADOS
    assert r.valid is False
    assert r.seq_contiguo is True
    assert [(h.seq_desde, h.seq_hasta) for h in r.huecos_registrados] == [(3, 3)]


async def test_verify_marca_invalido_un_hueco_sin_registro(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    worker, almacen, _, episode_id = _montar(monkeypatch, contador=4)
    await _persistir(worker, episode_id, 3)
    await _descartar(worker, _evento(episode_id, 3))
    await worker._persist_event(_evento(episode_id, 4))
    almacen.dead_letters.clear()  # alguien borro el registro del descarte

    r = await _verify(monkeypatch, almacen)

    assert r.estado_cadena == CADENA_INVALIDA
    assert r.valid is False
    assert r.message.startswith("Cadena inválida")
    assert "sin registro" in r.message
    assert r.seqs_sin_registro == [3]
    assert r.huecos_registrados == []


async def test_verify_un_registro_que_cubre_otro_seq_no_explica_el_hueco(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    worker, almacen, _, episode_id = _montar(monkeypatch, contador=4)
    await _persistir(worker, episode_id, 3)
    await _descartar(worker, _evento(episode_id, 3))
    await worker._persist_event(_evento(episode_id, 4))
    almacen.dead_letters[0].hueco_desde = 1
    almacen.dead_letters[0].hueco_hasta = 2

    r = await _verify(monkeypatch, almacen)

    assert r.estado_cadena == CADENA_INVALIDA
    assert r.seqs_sin_registro == [3]


async def test_un_hueco_registrado_no_tapa_un_evento_borrado(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Borrar un evento del medio rompe los hashes aunque haya un registro que lo 'explique'."""
    worker, almacen, _, episode_id = _montar(monkeypatch, contador=5)
    await _persistir(worker, episode_id, 5)
    ep = almacen.episodio
    del almacen.eventos[2]
    ep.events_count = 4
    ep.seq_perdidos = 1
    almacen.dead_letters.append(
        types.SimpleNamespace(
            id=1,
            event_uuid=uuid4(),
            seq=2,
            hueco_desde=2,
            hueco_hasta=2,
            error_reason="[evento_no_procesable] inventado",
            moved_to_dlq_at=_BASE,
        )
    )

    r = await _verify(monkeypatch, almacen)

    assert r.estado_cadena == CADENA_INVALIDA
    assert r.hashes_validos is False
    assert r.failing_seq == 2  # indice del evento que ya no encadena (seq 3)


def test_funcion_pura_sin_seq_perdidos_se_comporta_como_antes() -> None:
    r = verify_chain_against_episode([], 0, GENESIS_HASH)
    assert r.valid and r.estado == CADENA_INTEGRA and r.seqs_faltantes == ()
    # Con eventos declarados y ninguno persistido no hay hueco que "registrar".
    r = verify_chain_against_episode([], 2, GENESIS_HASH, huecos_registrados=[(0, 1)])
    assert r.estado == CADENA_INVALIDA and not r.conteo_coincide


# ── Attestation ───────────────────────────────────────────────────────


async def test_episodio_con_hueco_se_cierra_sin_pedir_attestation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    worker, almacen, _, episode_id = _montar(monkeypatch, contador=4)
    await _persistir(worker, episode_id, 3)
    await _descartar(worker, _evento(episode_id, 3))

    pedido = await worker._persist_event(
        _evento(episode_id, 4, "episodio_cerrado", reason="student_closed")
    )

    assert pedido is None
    assert almacen.episodio.estado == "closed"
    assert [e.seq for e in almacen.eventos] == [0, 1, 2, 4]


async def test_episodio_sin_hueco_sigue_pidiendo_attestation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    worker, almacen, _, episode_id = _montar(monkeypatch)
    await _persistir(worker, episode_id, 3)

    pedido = await worker._persist_event(
        _evento(episode_id, 3, "episodio_cerrado", reason="student_closed")
    )

    assert pedido is not None
    assert pedido["total_events"] == 4
    assert pedido["final_chain_hash"] == almacen.episodio.last_chain_hash


# ── Lectura del episodio ──────────────────────────────────────────────


def test_proximo_seq_suma_los_perdidos_y_tolera_filas_viejas() -> None:
    assert proximo_seq(types.SimpleNamespace(events_count=4, seq_perdidos=2)) == 6
    assert proximo_seq(types.SimpleNamespace(events_count=4, seq_perdidos=None)) == 4
    assert proximo_seq(types.SimpleNamespace(events_count=4)) == 4
