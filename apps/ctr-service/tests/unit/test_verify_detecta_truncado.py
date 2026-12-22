"""La verificacion de la cadena coteja contra el estado del episodio.

Cubre la funcion pura `verify_chain_against_episode`, el handler
`verify_episode_chain` con una base simulada y el verificador periodico.
"""

from __future__ import annotations

import types
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from ctr_service.auth import dependencies as deps
from ctr_service.auth.dependencies import User
from ctr_service.models.base import GENESIS_HASH
from ctr_service.routes import events as events_route
from ctr_service.services.hashing import (
    compute_chain_hash,
    compute_self_hash,
    verify_chain_against_episode,
)
from ctr_service.workers.integrity_checker import IntegrityChecker

TENANT = UUID("11111111-1111-1111-1111-111111111111")


def _cadena(n: int, episode_id: UUID | None = None) -> list[types.SimpleNamespace]:
    """n eventos correctamente encadenados, con forma de fila de `events`."""
    episode_id = episode_id or uuid4()
    base = datetime(2026, 5, 4, 12, 0, 0, tzinfo=UTC)
    filas: list[types.SimpleNamespace] = []
    prev = GENESIS_HASH
    for i in range(n):
        ts = base + timedelta(seconds=i)
        ev = {
            "event_uuid": str(uuid4()),
            "episode_id": str(episode_id),
            "tenant_id": str(TENANT),
            "seq": i,
            "event_type": "prompt_enviado" if i else "episodio_abierto",
            "ts": ts.isoformat().replace("+00:00", "Z"),
            "payload": {"n": i},
            "prompt_system_hash": "a" * 64,
            "prompt_system_version": "v1.0.0",
            "classifier_config_hash": "b" * 64,
        }
        s = compute_self_hash(ev)
        c = compute_chain_hash(s, prev)
        filas.append(
            types.SimpleNamespace(
                event_uuid=UUID(ev["event_uuid"]),
                episode_id=episode_id,
                tenant_id=TENANT,
                seq=i,
                event_type=ev["event_type"],
                ts=ts,
                payload=ev["payload"],
                prompt_system_hash="a" * 64,
                prompt_system_version="v1.0.0",
                classifier_config_hash="b" * 64,
                self_hash=s,
                chain_hash=c,
                prev_chain_hash=prev,
            )
        )
        prev = c
    return filas


def _tuplas(filas: list[types.SimpleNamespace]) -> list[Any]:
    return [
        (
            {
                "event_uuid": str(e.event_uuid),
                "episode_id": str(e.episode_id),
                "tenant_id": str(e.tenant_id),
                "seq": e.seq,
                "event_type": e.event_type,
                "ts": e.ts.isoformat().replace("+00:00", "Z"),
                "payload": e.payload,
                "prompt_system_hash": e.prompt_system_hash,
                "prompt_system_version": e.prompt_system_version,
                "classifier_config_hash": e.classifier_config_hash,
            },
            e.self_hash,
            e.chain_hash,
            e.prev_chain_hash,
        )
        for e in filas
    ]


def _ancla(filas: list[Any]) -> str:
    return filas[-1].chain_hash if filas else GENESIS_HASH


# -- Funcion pura ------------------------------------------------------


def test_cadena_completa_valida_todos_los_chequeos() -> None:
    f = _cadena(5)
    r = verify_chain_against_episode(_tuplas(f), 5, _ancla(f))
    assert r.valid
    assert r.hashes_validos and r.seq_contiguo and r.conteo_coincide and r.ancla_coincide


def test_payload_editado_rompe_hashes() -> None:
    f = _cadena(5)
    f[2].payload = {"n": "editado"}
    r = verify_chain_against_episode(_tuplas(f), 5, _ancla(f))
    assert not r.valid
    assert not r.hashes_validos
    assert r.failing_seq == 2


def test_cola_truncada_es_invalida() -> None:
    f = _cadena(8)
    r = verify_chain_against_episode(_tuplas(f[:5]), 8, f[-1].chain_hash)
    assert not r.valid
    assert r.hashes_validos
    assert not r.conteo_coincide
    assert not r.ancla_coincide


def test_cadena_vacia_con_eventos_declarados_es_invalida() -> None:
    r = verify_chain_against_episode([], 4, "c" * 64)
    assert not r.valid
    assert not r.conteo_coincide
    assert not r.ancla_coincide


def test_episodio_sin_eventos_y_sin_cuenta_es_valido() -> None:
    r = verify_chain_against_episode([], 0, GENESIS_HASH)
    assert r.valid


def test_hueco_de_seq_es_invalido() -> None:
    f = _cadena(5)
    del f[2]
    r = verify_chain_against_episode(_tuplas(f), 5, f[-1].chain_hash)
    assert not r.valid
    assert not r.seq_contiguo


def test_seq_que_no_arranca_en_cero_es_invalido() -> None:
    f = _cadena(4)
    r = verify_chain_against_episode(_tuplas(f[1:]), 3, f[-1].chain_hash)
    assert not r.valid
    assert not r.seq_contiguo


# -- Handler ------------------------------------------------------------


class _Res:
    def __init__(self, scalar: Any = None, items: list[Any] | None = None) -> None:
        self._scalar = scalar
        self._items = items or []

    def scalar_one_or_none(self) -> Any:
        return self._scalar

    def scalar_one(self) -> Any:
        return self._scalar

    def scalars(self) -> Any:
        return types.SimpleNamespace(all=lambda: self._items)


def _con_bloqueo(stmt: Any) -> bool:
    return getattr(stmt, "_for_update_arg", None) is not None


class _DB:
    """`actual` es la fila que se ve al releer el episodio con bloqueo."""

    def __init__(self, ep: Any, filas: list[Any], actual: Any = None) -> None:
        self._ep, self._filas, self._actual = ep, filas, actual or ep
        self.consultas: list[Any] = []

    async def execute(self, stmt: Any) -> _Res:
        self.consultas.append(stmt)
        if "from events" in str(stmt).lower():
            return _Res(items=self._filas)
        return _Res(self._actual if _con_bloqueo(stmt) else self._ep)


def _ep(events_count: int, last: str) -> types.SimpleNamespace:
    return types.SimpleNamespace(
        id=uuid4(),
        tenant_id=TENANT,
        integrity_compromised=False,
        events_count=events_count,
        last_chain_hash=last,
    )


async def _verificar(monkeypatch, ep: Any, filas: list[Any], db: Any = None) -> Any:
    async def _ok(_user: Any, _ep: Any) -> None:
        return None

    monkeypatch.setattr(events_route, "assert_puede_leer_episodio", _ok)
    user = User(
        id=uuid4(),
        tenant_id=TENANT,
        email="x@y.z",
        roles=frozenset({"docente"}),
        realm=str(TENANT),
    )
    assert deps  # el modulo de auth sigue siendo el mismo que usa la ruta
    return await events_route.verify_episode_chain(ep.id, user=user, db=db or _DB(ep, filas))


async def test_handler_cadena_completa(monkeypatch) -> None:
    f = _cadena(5)
    r = await _verificar(monkeypatch, _ep(5, f[-1].chain_hash), f)
    assert r.valid and r.message == "Cadena íntegra"
    assert r.hashes_validos and r.seq_contiguo and r.conteo_coincide and r.ancla_coincide


async def test_handler_truncada(monkeypatch) -> None:
    f = _cadena(8)
    r = await _verificar(monkeypatch, _ep(8, f[-1].chain_hash), f[:5])
    assert not r.valid
    assert not r.conteo_coincide and not r.ancla_coincide
    assert "conteo" in r.message.lower()


async def test_handler_vacia(monkeypatch) -> None:
    r = await _verificar(monkeypatch, _ep(3, "d" * 64), [])
    assert not r.valid


async def test_handler_hueco(monkeypatch) -> None:
    f = _cadena(5)
    del f[1]
    r = await _verificar(monkeypatch, _ep(5, f[-1].chain_hash), f)
    assert not r.valid and not r.seq_contiguo


async def test_handler_evento_agregado_entre_lecturas(monkeypatch) -> None:
    f = _cadena(4)
    antes = _ep(3, f[2].chain_hash)
    ahora = types.SimpleNamespace(**{**vars(antes), "events_count": 4})
    ahora.last_chain_hash = f[-1].chain_hash
    db = _DB(antes, f, actual=ahora)
    r = await _verificar(monkeypatch, antes, f, db=db)
    assert r.valid, r.message

    # La relectura bloquea la fila, pisa lo cargado y va antes de los eventos.
    relectura, eventos = db.consultas[-2], db.consultas[-1]
    assert relectura._for_update_arg.read
    assert relectura.get_execution_options()["populate_existing"]
    assert "from events" in str(eventos).lower()


# -- Verificador periodico ----------------------------------------------


class _Sess:
    def __init__(self, fab: _Fab) -> None:
        self.fab = fab
        self.tenant: str | None = None

    async def execute(self, stmt: Any, params: Any = None) -> Any:
        txt = str(stmt).lower()
        if "set_config" in txt:
            self.tenant = params["t"]
            return _Res()
        if _con_bloqueo(stmt):
            return _Res(self.fab.actual or self.fab.episodios[0])
        if "update" in txt:
            self.fab.marcados.append(self.tenant)
            return _Res()
        if "count(" in txt:
            n = sum(1 for e in self.fab.episodios if str(e.tenant_id) == self.tenant)
            return types.SimpleNamespace(scalar_one=lambda: n)
        if "from events" in txt:
            return _Res(items=self.fab.eventos)
        # listado de episodios: respeta RLS simulada (solo si hay tenant fijado)
        vis = [e for e in self.fab.episodios if self.tenant and str(e.tenant_id) == self.tenant]
        if self.fab.sin_filtro_tenant:
            vis = list(self.fab.episodios)
        return _Res(items=vis)

    async def commit(self) -> None:
        return None


class _Fab:
    def __init__(self, episodios: list[Any], eventos: list[Any]) -> None:
        self.episodios, self.eventos = episodios, eventos
        self.marcados: list[str | None] = []
        self.sin_filtro_tenant = False
        self.actual: Any = None

    def __call__(self) -> Any:
        @asynccontextmanager
        async def ctx() -> Any:
            yield _Sess(self)

        return ctx()


def _ep_cerrado(f: list[Any], **kw: Any) -> types.SimpleNamespace:
    return types.SimpleNamespace(
        id=f[0].episode_id if f else uuid4(),
        tenant_id=TENANT,
        estado="closed",
        integrity_compromised=False,
        closed_at=datetime.now(UTC),
        events_count=kw.get("events_count", len(f)),
        last_chain_hash=kw.get("last", _ancla(f)),
    )


async def test_checker_con_tenant_listado_escanea_episodios() -> None:
    f = _cadena(3)
    fab = _Fab([_ep_cerrado(f)], f)
    r = await IntegrityChecker(fab).run(tenant_ids=[TENANT])
    assert r.episodes_scanned == 1 and r.episodes_valid == 1
    assert r.cerrados_visibles == 1


async def test_checker_detecta_truncado_y_marca() -> None:
    f = _cadena(6)
    fab = _Fab([_ep_cerrado(f, events_count=6, last=f[-1].chain_hash)], f[:4])
    r = await IntegrityChecker(fab).run(tenant_ids=[TENANT])
    assert len(r.new_compromised) == 1
    assert fab.marcados == [str(TENANT)]


async def test_checker_dry_run_no_marca() -> None:
    f = _cadena(6)
    fab = _Fab([_ep_cerrado(f, events_count=6, last=f[-1].chain_hash)], f[:4])
    r = await IntegrityChecker(fab).run(tenant_ids=[TENANT], dry_run=True)
    assert len(r.new_compromised) == 1
    assert fab.marcados == []


async def test_checker_episodio_sin_eventos_con_cuenta_es_invalido() -> None:
    ep = _ep_cerrado([], events_count=3, last="e" * 64)
    fab = _Fab([ep], [])
    r = await IntegrityChecker(fab).run(tenant_ids=[TENANT])
    assert len(r.new_compromised) == 1


async def test_checker_sin_episodios_visibles_se_reporta() -> None:
    otro = uuid4()
    f = _cadena(2)
    fab = _Fab([_ep_cerrado(f)], f)
    r = await IntegrityChecker(fab).run(tenant_ids=[otro])
    assert r.episodes_scanned == 0
    assert r.cerrados_visibles == 0
    assert r.sin_episodios_visibles


async def test_checker_evento_posterior_al_listado_no_marca() -> None:
    f = _cadena(6)
    listado = _ep_cerrado(f[:5])
    fab = _Fab([listado], f)
    fab.actual = _ep_cerrado(f)
    r = await IntegrityChecker(fab).run(tenant_ids=[TENANT])
    assert r.new_compromised == []
    assert r.episodes_valid == 1
    assert fab.marcados == []


@pytest.mark.parametrize("hay", [True, False])
def test_cli_exige_tenants(hay: bool) -> None:
    from ctr_service.workers.integrity_checker import build_parser

    argv = ["--tenant-ids", str(TENANT)] if hay else []
    if hay:
        assert build_parser().parse_args(argv).tenant_ids == [TENANT]
    else:
        with pytest.raises(SystemExit):
            build_parser().parse_args(argv)
