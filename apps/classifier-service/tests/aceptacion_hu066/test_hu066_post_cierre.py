"""Aceptacion HU-066 (orquestador, antes de construir; el constructor no la
modifica). Terminar #167/#168: los eventos posteriores al cierre no vuelven a
clasificar. Juani delego los criterios en el orquestador (30/11/2026).

Origen: handoff del agente de Neyen (30/11, seccion 4.3). La HU-050 guarda
`eventos_vistos = len(events)` y recalcula si el CTR trae MAS eventos. Pero
despues del `episodio_cerrado` llegan eventos que no cambian nada de lo
clasificado (`reflexion_completada`, ADR-035; `tp_entregada`/`tp_calificada`;
los tres estan en `_EXCLUDED_FROM_FEATURES`). Con eso, cada episodio con
reflexion se recalcula y se vuelve a llamar al juez, que no es determinista:
la etiqueta oficial puede cambiar sin que cambie nada. Con el barrido del
#168 (ventana 48 h) le pasa a casi todos.

C01  Una traza ya clasificada que despues suma SOLO eventos posteriores al
     `episodio_cerrado` (por `seq`) no se recalcula: 200 con la misma fila,
     sin fila nueva y sin llamar al juez.
C02  `eventos_vistos` cuenta los eventos hasta el `episodio_cerrado` inclusive
     (por `seq`), no los de despues: si la reflexion ya estaba al clasificar,
     no entra en la cuenta.
C03  Un evento ANTERIOR al cierre que llego tarde (seq menor que el del
     cierre) sigue recalculando, como en HU-050 C03, aunque tambien haya
     llegado una reflexion.
K01  Los seeds `seed-3-comisiones.py` y `seed-utn-prog1-cohorte-30.py` no usan
     la unicidad vieja `ON CONFLICT (episode_id, classifier_config_hash)`, que
     la migracion 20261126_0008 reemplazo (rompia el Smoke E2E del #167).

Contra Postgres real (`classifier_db` local, como HU-050). Sin base, FALLAN.
"""

from __future__ import annotations

import contextlib
import os
import socket
from collections.abc import AsyncIterator
from typing import Any
from unittest.mock import AsyncMock, patch
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import pytest
from classifier_service.main import app
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

DB_URL = os.environ.get(
    "CLASSIFIER_TEST_DB_URL",
    "postgresql+asyncpg://classifier_user:classifier_pass@127.0.0.1:55433/classifier_db",
)

RUTA = "classifier_service.routes.classify_ep"


def _db_disponible() -> bool:
    p = urlsplit(DB_URL.replace("+asyncpg", ""))
    try:
        with socket.create_connection((p.hostname, p.port or 5432), timeout=1):
            return True
    except OSError:
        return False


# ── Dobles ────────────────────────────────────────────────────────────────


def _evento(seq: int, tipo: str, payload: dict | None = None) -> dict:
    return {
        "seq": seq,
        "event_type": tipo,
        "ts": f"2026-10-14T20:{seq // 60:02d}:{seq % 60:02d}Z",
        "payload": payload or {},
    }


def _eventos(prompts: int, *, cierre: bool, extra_trabajo: int = 0) -> list[dict]:
    """Traza con `prompts` consultas al tutor (cada una con edicion y
    ejecucion) y, si `cierre`, el `episodio_cerrado` al final.
    `extra_trabajo` agrega ediciones/ejecuciones antes del cierre (los
    eventos que en prod se guardaron tarde)."""
    ev = [_evento(0, "episodio_abierto")]
    for _ in range(prompts):
        ev.append(_evento(len(ev), "prompt_enviado", {"prompt_kind": "consulta"}))
        ev.append(_evento(len(ev), "tutor_respondio"))
        ev.append(_evento(len(ev), "edicion_codigo"))
        ev.append(_evento(len(ev), "codigo_ejecutado", {"stdout": "ok", "stderr": ""}))
    for i in range(extra_trabajo):
        tipo = "edicion_codigo" if i % 2 == 0 else "codigo_ejecutado"
        ev.append(_evento(len(ev), tipo, {"stdout": "ok", "stderr": ""}))
    if cierre:
        ev.append(_evento(len(ev), "episodio_cerrado", {"reason": "completed"}))
    return ev


def _episodio(episode_id: UUID, comision_id: UUID, eventos: list[dict]) -> dict[str, Any]:
    cerrado = any(e["event_type"] == "episodio_cerrado" for e in eventos)
    return {
        "id": str(episode_id),
        "episode_id": str(episode_id),
        "comision_id": str(comision_id),
        "estado": "closed" if cerrado else "open",
        "events_count": len(eventos),
        "events": eventos,
    }


def _headers(tenant_id: UUID, role: str = "docente") -> dict[str, str]:
    return {
        "X-User-Id": str(uuid4()),
        "X-Tenant-Id": str(tenant_id),
        "X-User-Email": f"{role}@utn.test",
        "X-User-Roles": role,
    }


class _Base:
    """Engine propio por prueba, con el mismo set_config de RLS que el real."""

    def __init__(self) -> None:
        self.engine = create_async_engine(DB_URL)
        self.factory = async_sessionmaker(self.engine, expire_on_commit=False)

    @contextlib.asynccontextmanager
    async def tenant_session(self, tenant_id: UUID) -> AsyncIterator[Any]:
        async with self.factory() as session:
            await session.execute(
                text("SELECT set_config('app.current_tenant', :t, true)"),
                {"t": str(tenant_id)},
            )
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    async def filas(self, tenant_id: UUID, episode_id: UUID) -> list[dict]:
        async with self.tenant_session(tenant_id) as s:
            r = await s.execute(
                text(
                    "SELECT id, is_current, appropriation, features "
                    "FROM classifications WHERE episode_id = :ep ORDER BY id"
                ),
                {"ep": str(episode_id)},
            )
            return [dict(m) for m in r.mappings().all()]

    async def limpiar(self, tenant_id: UUID, episode_id: UUID) -> None:
        async with self.tenant_session(tenant_id) as s:
            await s.execute(
                text("DELETE FROM classification_reviews WHERE episode_id = :ep"),
                {"ep": str(episode_id)},
            )
            await s.execute(
                text("DELETE FROM classifications WHERE episode_id = :ep"),
                {"ep": str(episode_id)},
            )
        await self.engine.dispose()


@pytest.fixture
async def ctx() -> AsyncIterator[dict]:
    if not _db_disponible():
        pytest.fail(
            f"Sin Postgres en {urlsplit(DB_URL).netloc.split('@')[-1]}: la aceptacion "
            "HU-066 no se puede saltear. Levanta el stack local o exporta "
            "CLASSIFIER_TEST_DB_URL."
        )
    base = _Base()
    tenant_id, episode_id, comision_id = uuid4(), uuid4(), uuid4()
    juez = AsyncMock(return_value=None)
    ctr = AsyncMock()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            with (
                patch(f"{RUTA}.tenant_session", base.tenant_session),
                patch("classifier_service.routes.review.tenant_session", base.tenant_session),
                patch(f"{RUTA}._fetch_episode_from_ctr", ctr),
                patch(f"{RUTA}._aplicar_juez_eje_fino", juez),
            ):
                yield {
                    "client": client,
                    "base": base,
                    "tenant": tenant_id,
                    "ep": episode_id,
                    "com": comision_id,
                    "juez": juez,
                    "ctr": ctr,
                }
    finally:
        await base.limpiar(tenant_id, episode_id)


def _ctr_devuelve(c: dict, eventos: list[dict]) -> None:
    c["ctr"].return_value = _episodio(c["ep"], c["com"], eventos)
    c["ctr"].side_effect = None


async def _post(c: dict, role: str = "docente"):
    return await c["client"].post(
        f"/api/v1/classify_episode/{c['ep']}", headers=_headers(c["tenant"], role)
    )


def _con_post_cierre(eventos: list[dict], *tipos: str) -> list[dict]:
    """Agrega eventos DESPUES del cierre, con seq siguientes."""
    out = list(eventos)
    for t in tipos:
        out.append(_evento(len(out), t))
    return out


# ── C01 ───────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_c01_la_reflexion_despues_del_cierre_no_recalcula(ctx: dict) -> None:
    eventos = _eventos(3, cierre=True)
    _ctr_devuelve(ctx, eventos)
    r1 = await _post(ctx)
    assert r1.status_code == 201, r1.text
    llamadas_juez = ctx["juez"].await_count

    _ctr_devuelve(ctx, _con_post_cierre(eventos, "reflexion_completada"))
    r2 = await _post(ctx)
    assert r2.status_code == 200, r2.text
    assert r2.json()["is_current"] is True
    filas = await ctx["base"].filas(ctx["tenant"], ctx["ep"])
    assert len(filas) == 1, "una reflexion no puede crear otra clasificacion"
    assert ctx["juez"].await_count == llamadas_juez, "no se vuelve a llamar al juez"


@pytest.mark.asyncio
async def test_c01_entrega_y_calificacion_despues_del_cierre_tampoco(ctx: dict) -> None:
    eventos = _eventos(2, cierre=True)
    _ctr_devuelve(ctx, eventos)
    assert (await _post(ctx)).status_code == 201
    llamadas_juez = ctx["juez"].await_count
    _ctr_devuelve(
        ctx,
        _con_post_cierre(eventos, "reflexion_completada", "tp_entregada", "tp_calificada"),
    )
    assert (await _post(ctx)).status_code == 200
    assert len(await ctx["base"].filas(ctx["tenant"], ctx["ep"])) == 1
    assert ctx["juez"].await_count == llamadas_juez


# ── C02 ───────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_c02_eventos_vistos_cuenta_hasta_el_cierre(ctx: dict) -> None:
    eventos = _eventos(2, cierre=True)
    _ctr_devuelve(ctx, _con_post_cierre(eventos, "reflexion_completada"))
    assert (await _post(ctx)).status_code == 201
    filas = await ctx["base"].filas(ctx["tenant"], ctx["ep"])
    assert filas[0]["features"].get("eventos_vistos") == len(eventos), (
        "la reflexion posterior al cierre no entra en la cuenta"
    )


# ── C03 ───────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_c03_un_evento_previo_al_cierre_que_llego_tarde_sigue_recalculando(
    ctx: dict,
) -> None:
    primeros = _eventos(1, cierre=True)
    _ctr_devuelve(ctx, primeros)
    assert (await _post(ctx)).status_code == 201

    completos = _con_post_cierre(_eventos(3, cierre=True, extra_trabajo=4), "reflexion_completada")
    _ctr_devuelve(ctx, completos)
    r = await _post(ctx)
    assert r.status_code == 201, r.text
    filas = await ctx["base"].filas(ctx["tenant"], ctx["ep"])
    assert len(filas) == 2
    assert filas[0]["is_current"] is False and filas[1]["is_current"] is True
    assert filas[1]["features"].get("eventos_vistos") == len(completos) - 1


# ── K01 ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "seed", ["scripts/seed-3-comisiones.py", "scripts/seed-utn-prog1-cohorte-30.py"]
)
def test_k01_los_seeds_no_usan_la_unicidad_vieja(seed: str) -> None:
    from pathlib import Path

    raiz = Path(__file__).resolve().parents[4]
    texto = (raiz / seed).read_text(encoding="utf-8")
    assert "ON CONFLICT (episode_id, classifier_config_hash)" not in texto, (
        f"{seed} usa la unicidad que reemplazo la migracion 20261126_0008"
    )
