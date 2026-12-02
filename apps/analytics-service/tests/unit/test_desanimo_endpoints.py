"""Tests de apoyo de HU-072 (constructor): `desanimo` en la distribución N1-N4
del episodio y en la lista de episodios del alumno, con eventos falsos.

La aceptación de los contratos es `test_hu072_contratos.py`."""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import platform_ops
import pytest
from analytics_service.main import app
from analytics_service.routes import analytics as rutas
from fastapi.testclient import TestClient
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.pool import StaticPool

ROOT = Path(__file__).parent.parent.parent.parent.parent
sys.path.insert(0, str(ROOT / "apps/ctr-service/src"))


@compiles(JSONB, "sqlite")
def _jsonb_sqlite(element, compiler, **kw):
    return "JSON"


TENANT = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
USER = "11111111-1111-1111-1111-111111111111"
HEADERS = {"X-Tenant-Id": str(TENANT), "X-User-Id": USER}


async def _sin_rls(_session, _tenant_id) -> None:
    return None


@pytest.fixture
def modo_real(monkeypatch: pytest.MonkeyPatch):
    """Modo real con un CTR SQLite en memoria y sin `SET LOCAL` (que SQLite no tiene)."""
    from analytics_service.config import settings

    monkeypatch.setattr(settings, "ctr_store_url", "sqlite://")
    monkeypatch.setattr(settings, "classifier_db_url", "sqlite://")
    monkeypatch.setattr(settings, "enforce_comision_access", False)
    monkeypatch.setattr(platform_ops, "set_tenant_rls", _sin_rls)
    engine = create_async_engine(
        "sqlite+aiosqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    for nombre in ("get_ctr_engine", "get_classifier_engine", "get_academic_engine"):
        monkeypatch.setattr(rutas, nombre, lambda: engine)
    return engine


async def _sembrar(engine, mensajes: list[str]) -> UUID:
    from ctr_service.models import Base, Episode, Event

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    t0 = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)
    ep = Episode(
        id=uuid4(),
        tenant_id=TENANT,
        comision_id=uuid4(),
        student_pseudonym=uuid4(),
        problema_id=uuid4(),
        opened_at=t0,
        meta={},
        closed_at=t0 + timedelta(minutes=30),
        estado="closed",
        prompt_system_hash="p" * 64,
        prompt_system_version="v1.0.0",
        classifier_config_hash="c" * 64,
        curso_config_hash="d" * 64,
        events_count=0,
        last_chain_hash="0" * 64,
    )
    eventos = [("episodio_abierto", {"language": "pseint"})]
    for m in mensajes:
        eventos.append(("prompt_enviado", {"content": m, "prompt_kind": "solicitud_directa"}))
        eventos.append(("tutor_respondio", {"content": "me rindo", "model_used": "x"}))
    async with async_sessionmaker(engine, expire_on_commit=False)() as s:
        s.add(ep)
        for seq, (tipo, payload) in enumerate(eventos):
            s.add(
                Event(
                    id=seq + 1,
                    event_uuid=uuid4(),
                    episode_id=ep.id,
                    tenant_id=TENANT,
                    seq=seq,
                    event_type=tipo,
                    ts=t0 + timedelta(seconds=10 * seq),
                    payload=payload,
                    self_hash="a" * 64,
                    chain_hash="b" * 64,
                    prev_chain_hash="0" * 64,
                    prompt_system_hash="p" * 64,
                    prompt_system_version="v1.0.0",
                    classifier_config_hash="c" * 64,
                )
            )
        await s.commit()
    return ep.id


def _n_level(episode_id: UUID) -> dict:
    with TestClient(app) as c:
        r = c.get(f"/api/v1/analytics/episode/{episode_id}/n-level-distribution", headers=HEADERS)
    assert r.status_code == 200, r.text
    return r.json()


async def test_la_distribucion_trae_las_citas_del_alumno(modo_real) -> None:
    ep = await _sembrar(modo_real, ["que es Definir?", "mejor dejo la carrera", "no puedo más"])
    data = _n_level(ep)
    # Solo los mensajes del alumno: el «me rindo» del tutor no cuenta.
    assert data["desanimo"] == ["mejor dejo la carrera", "no puedo más"]


async def test_sin_desanimo_la_lista_viene_vacia(modo_real) -> None:
    ep = await _sembrar(modo_real, ["no puedo creer que ande!"])
    assert _n_level(ep)["desanimo"] == []


class _DataSourceFalso:
    llamadas: list[bool] = []

    def __init__(self, *_a, **_k) -> None:
        pass

    async def list_episodes_with_classifications_for_student(self, **kwargs) -> list[dict]:
        _DataSourceFalso.llamadas.append(kwargs.get("con_desanimo", False))
        return []


def test_solo_la_vista_del_docente_pide_el_desanimo(modo_real, monkeypatch) -> None:
    monkeypatch.setattr(platform_ops, "RealLongitudinalDataSource", _DataSourceFalso)
    _DataSourceFalso.llamadas = []
    comision = uuid4()
    with TestClient(app) as c:
        r = c.get(
            f"/api/v1/analytics/student/{uuid4()}/episodes",
            params={"comision_id": str(comision)},
            headers=HEADERS,
        )
        assert r.status_code == 200, r.text
        r = c.get(
            "/api/v1/analytics/student/me/episodes",
            params={"comision_id": str(comision)},
            headers=HEADERS,
        )
        assert r.status_code == 200, r.text
    assert _DataSourceFalso.llamadas == [True, False]


# ── Solo el staff de la comisión ve las citas (fix HU-072) ─────────────


def _membresia(monkeypatch, miembros: set[str]) -> list[tuple[str, str]]:
    """Reemplaza `assert_comision_member` por una membresía en memoria."""
    from fastapi import HTTPException

    pedidos: list[tuple[str, str]] = []

    async def _assert(user_id, comision_id, tenant_id) -> None:
        pedidos.append((str(user_id), str(comision_id)))
        if str(user_id) not in miembros:
            raise HTTPException(status_code=403, detail="sin acceso")

    monkeypatch.setattr(rutas, "assert_comision_member", _assert)
    return pedidos


async def test_sin_acceso_a_la_comision_la_distribucion_no_trae_citas(
    modo_real, monkeypatch
) -> None:
    _membresia(monkeypatch, miembros=set())
    ep = await _sembrar(modo_real, ["mejor dejo la carrera"])
    data = _n_level(ep)
    assert data["desanimo"] == []
    # El resto de la respuesta queda como siempre.
    assert data["languages_present"] == ["pseint"]
    assert data["total_events_per_level"]


async def test_con_acceso_a_la_comision_la_distribucion_trae_citas(modo_real, monkeypatch) -> None:
    pedidos = _membresia(monkeypatch, miembros={USER})
    ep = await _sembrar(modo_real, ["mejor dejo la carrera"])
    assert _n_level(ep)["desanimo"] == ["mejor dejo la carrera"]
    # Se pregunta por la comisión del episodio, no por otra.
    assert len(pedidos) == 1 and pedidos[0][0] == USER


def test_sin_acceso_a_la_comision_la_lista_no_pide_citas(modo_real, monkeypatch) -> None:
    _membresia(monkeypatch, miembros=set())
    monkeypatch.setattr(platform_ops, "RealLongitudinalDataSource", _DataSourceFalso)
    _DataSourceFalso.llamadas = []
    with TestClient(app) as c:
        r = c.get(
            f"/api/v1/analytics/student/{USER}/episodes",
            params={"comision_id": str(uuid4())},
            headers=HEADERS,
        )
    assert r.status_code == 200, r.text
    assert _DataSourceFalso.llamadas == [False]
