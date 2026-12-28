"""Un docente con la asignación vencida deja de ser staff de la comisión.

Contra Postgres real: lo que se prueba es la consulta a `usuarios_comision`,
y eso un doble de la sesión no lo ve.

Antes solo dos de las siete consultas de este servicio miraban `fecha_hasta`:
con la asignación vencida el docente seguía listando las entregas de la
comisión, viendo los errores de la plataforma y corrigiendo con IA.

Necesita la base del CI (`EVAL_TEST_DB_URL`); sin ella se saltea, como el resto
de este directorio.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from datetime import date, timedelta

import pytest
from evaluation_service.main import app
from evaluation_service.services.correccion_ia import es_de_mi_comision
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

# La misma base que usa `scope_setup` (`tests/conftest.py`).
DB_URL = os.environ.get(
    "EVAL_TEST_DB_URL",
    "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/academic_main",
)

AYER = date.today() - timedelta(days=1)
HOY = date.today()
MANANA = date.today() + timedelta(days=1)


async def _poner_fecha_hasta(scope_setup: dict, fecha: date | None) -> None:
    engine = create_async_engine(DB_URL)
    try:
        async with async_sessionmaker(engine)() as s:
            await s.execute(
                text("SELECT set_config('app.current_tenant', :t, true)"),
                {"t": str(scope_setup["tenant_id"])},
            )
            await s.execute(
                text(
                    "UPDATE usuarios_comision SET fecha_hasta = :f "
                    "WHERE user_id = :u AND comision_id = :c"
                ),
                {
                    "f": fecha,
                    "u": str(scope_setup["docente_id"]),
                    "c": str(scope_setup["comision_propia"]),
                },
            )
            await s.commit()
    finally:
        await engine.dispose()


async def _es_staff(scope_setup: dict) -> bool:
    engine = create_async_engine(DB_URL)
    try:
        async with async_sessionmaker(engine)() as s:
            await s.execute(
                text("SELECT set_config('app.current_tenant', :t, true)"),
                {"t": str(scope_setup["tenant_id"])},
            )
            return await es_de_mi_comision(
                s, scope_setup["docente_id"], scope_setup["comision_propia"]
            )
    finally:
        await engine.dispose()


@pytest.fixture
async def cliente() -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def _entregas_de_la_comision(cliente: AsyncClient, scope_setup: dict) -> set[str]:
    r = await cliente.get(
        "/api/v1/entregas",
        headers=scope_setup["docente_prod"],
        params={"comision_id": str(scope_setup["comision_propia"])},
    )
    assert r.status_code == 200, r.text
    return {e["id"] for e in r.json()["data"]}


async def _pedidos_de_ayuda(cliente: AsyncClient, scope_setup: dict) -> Response:
    return await cliente.get(
        "/api/v1/pedidos-ayuda",
        headers=scope_setup["docente_prod"],
        params={"comision_id": str(scope_setup["comision_propia"])},
    )


@pytest.mark.parametrize("fecha", [None, HOY, MANANA], ids=["sin-fin", "vence-hoy", "vence-mañana"])
async def test_con_la_asignacion_vigente_sigue_siendo_staff(
    scope_setup: dict, cliente: AsyncClient, fecha: date | None
) -> None:
    await _poner_fecha_hasta(scope_setup, fecha)

    assert await _es_staff(scope_setup)
    assert str(scope_setup["propia_submitted"]) in await _entregas_de_la_comision(
        cliente, scope_setup
    )
    assert (await _pedidos_de_ayuda(cliente, scope_setup)).status_code == 200


async def test_con_la_asignacion_vencida_ya_no_es_staff(
    scope_setup: dict, cliente: AsyncClient
) -> None:
    await _poner_fecha_hasta(scope_setup, AYER)

    # Corrección con IA.
    assert not await _es_staff(scope_setup)
    # Listado de entregas: no ve las de la comisión.
    vistas = await _entregas_de_la_comision(cliente, scope_setup)
    for clave in ("propia_draft", "propia_submitted", "propia_returned"):
        assert str(scope_setup[clave]) not in vistas, clave
    # Errores de la plataforma: 404, sin confirmar que la comisión existe.
    pedidos = await _pedidos_de_ayuda(cliente, scope_setup)
    assert pedidos.status_code == 404, pedidos.text
    # Detalle de una entrega: el mismo rechazo que recibe un docente de otra
    # comisión.
    scope_setup["rechazo_ajeno"](
        await cliente.get(
            f"/api/v1/entregas/{scope_setup['propia_submitted']}",
            headers=scope_setup["docente_prod"],
        )
    )
