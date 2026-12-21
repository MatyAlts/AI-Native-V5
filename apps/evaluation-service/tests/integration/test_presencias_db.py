"""Cartel "X la esta corrigiendo" contra Postgres real (spec correccion-presencia).

`PUT /api/v1/entregas/{id}/presencia` anota al docente y devuelve a los OTROS
presentes (aviso de 90 s o menos). `DELETE` lo saca y responde 204 siempre.
Solo lo pueden usar quienes pueden calificar esa entrega; el duenio de la
entrega recibe 404.

Las filas de `entregas` / `usuarios_comision` se siembran con
`session_replication_role = replica` (sin FKs academicas) y se limpian al final.
`_assert_tp_viva` no entra: la presencia es una lectura del formulario.

    EVAL_TEST_DB_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/academic_main \
        uv run pytest apps/evaluation-service/tests/integration/test_presencias_db.py -v
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from evaluation_service.auth import get_db
from evaluation_service.main import app
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

_DSN = os.environ.get("EVAL_TEST_DB_URL")

pytestmark = pytest.mark.skipif(
    not _DSN, reason="Sin EVAL_TEST_DB_URL: este test necesita Postgres real"
)

EMAIL_A = "ana.perez@test.local"
EMAIL_B = "jlopez@test.local"


class Mundo:
    def __init__(self) -> None:
        self.tenant = uuid.uuid4()
        self.otro_tenant = uuid.uuid4()
        self.comision = uuid.uuid4()
        self.entrega = uuid.uuid4()
        self.alumno = uuid.uuid4()
        self.docente_a = uuid.uuid4()
        self.docente_b = uuid.uuid4()
        self.docente_ajeno = uuid.uuid4()
        self.factory: Any = None

    def headers(self, user: uuid.UUID, email: str, roles: str = "docente") -> dict[str, str]:
        return {
            "X-User-Id": str(user),
            "X-Tenant-Id": str(self.tenant),
            "X-User-Email": email,
            "X-User-Roles": roles,
        }

    async def envejecer(self, user: uuid.UUID, segundos: int) -> None:
        async with self.factory() as s:
            await s.execute(
                text(
                    "UPDATE presencias_correccion "
                    "SET ultimo_aviso = now() - make_interval(secs => :s) "
                    "WHERE entrega_id = :e AND user_id = :u"
                ),
                {"s": segundos, "e": str(self.entrega), "u": str(user)},
            )
            await s.commit()

    async def filas(self) -> int:
        async with self.factory() as s:
            return int(
                (
                    await s.execute(
                        text("SELECT count(*) FROM presencias_correccion WHERE entrega_id = :e"),
                        {"e": str(self.entrega)},
                    )
                ).scalar_one()
            )


@pytest_asyncio.fixture
async def mundo() -> AsyncIterator[Mundo]:
    m = Mundo()
    engine = create_async_engine(_DSN)
    m.factory = async_sessionmaker(engine, expire_on_commit=False)

    async with engine.begin() as c:
        await c.execute(text("SET LOCAL session_replication_role = replica"))
        await c.execute(
            text(
                "INSERT INTO entregas (id, tenant_id, tarea_practica_id, student_pseudonym, "
                "comision_id, estado, ejercicio_estados, submitted_at) "
                "VALUES (:id, :t, :tp, :st, :c, 'submitted', '[]'::jsonb, now())"
            ),
            {
                "id": str(m.entrega),
                "t": str(m.tenant),
                "tp": str(uuid.uuid4()),
                "st": str(m.alumno),
                "c": str(m.comision),
            },
        )
        for docente in (m.docente_a, m.docente_b):
            await c.execute(
                text(
                    "INSERT INTO usuarios_comision "
                    "(tenant_id, comision_id, user_id, rol, fecha_desde) "
                    "VALUES (:t, :c, :u, 'titular', current_date)"
                ),
                {"t": str(m.tenant), "c": str(m.comision), "u": str(docente)},
            )

    async def _get_db() -> AsyncIterator[Any]:
        async with m.factory() as s:
            await s.execute(
                text("SELECT set_config('app.current_tenant', :t, true)"), {"t": str(m.tenant)}
            )
            yield s
            await s.commit()

    app.dependency_overrides[get_db] = _get_db
    yield m
    app.dependency_overrides.clear()

    async with engine.begin() as c:
        await c.execute(
            text("DELETE FROM presencias_correccion WHERE entrega_id = :e"),
            {"e": str(m.entrega)},
        )
        await c.execute(text("DELETE FROM entregas WHERE id = :e"), {"e": str(m.entrega)})
        await c.execute(
            text("DELETE FROM usuarios_comision WHERE tenant_id = :t"), {"t": str(m.tenant)}
        )
    await engine.dispose()


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def _url(m: Mundo) -> str:
    return f"/api/v1/entregas/{m.entrega}/presencia"


async def test_el_primero_no_ve_a_nadie(mundo: Mundo) -> None:
    async with _client() as c:
        r = await c.put(_url(mundo), headers=mundo.headers(mundo.docente_a, EMAIL_A))
    assert r.status_code == 200, r.text
    assert r.json() == {"otros": []}


async def test_el_segundo_ve_al_primero_y_no_a_si_mismo(mundo: Mundo) -> None:
    async with _client() as c:
        await c.put(_url(mundo), headers=mundo.headers(mundo.docente_a, EMAIL_A))
        r = await c.put(_url(mundo), headers=mundo.headers(mundo.docente_b, EMAIL_B))
    assert r.status_code == 200, r.text
    otros = r.json()["otros"]
    assert [o["email"] for o in otros] == [EMAIL_A]
    assert otros[0]["desde"]


async def test_repetir_el_aviso_no_duplica(mundo: Mundo) -> None:
    async with _client() as c:
        for _ in range(3):
            await c.put(_url(mundo), headers=mundo.headers(mundo.docente_a, EMAIL_A))
    assert await mundo.filas() == 1


async def test_un_aviso_de_hace_dos_minutos_ya_no_cuenta(mundo: Mundo) -> None:
    async with _client() as c:
        await c.put(_url(mundo), headers=mundo.headers(mundo.docente_a, EMAIL_A))
        await mundo.envejecer(mundo.docente_a, 120)
        r = await c.put(_url(mundo), headers=mundo.headers(mundo.docente_b, EMAIL_B))
    assert r.json()["otros"] == []


async def test_un_aviso_de_hace_un_minuto_todavia_cuenta(mundo: Mundo) -> None:
    async with _client() as c:
        await c.put(_url(mundo), headers=mundo.headers(mundo.docente_a, EMAIL_A))
        await mundo.envejecer(mundo.docente_a, 60)
        r = await c.put(_url(mundo), headers=mundo.headers(mundo.docente_b, EMAIL_B))
    assert [o["email"] for o in r.json()["otros"]] == [EMAIL_A]


async def test_las_filas_muy_viejas_se_limpian(mundo: Mundo) -> None:
    async with _client() as c:
        await c.put(_url(mundo), headers=mundo.headers(mundo.docente_a, EMAIL_A))
        await mundo.envejecer(mundo.docente_a, 3600)
        await c.put(_url(mundo), headers=mundo.headers(mundo.docente_b, EMAIL_B))
    assert await mundo.filas() == 1


async def test_salir_lo_saca_y_responde_204_aunque_no_estuviera(mundo: Mundo) -> None:
    async with _client() as c:
        await c.put(_url(mundo), headers=mundo.headers(mundo.docente_a, EMAIL_A))
        r1 = await c.delete(_url(mundo), headers=mundo.headers(mundo.docente_a, EMAIL_A))
        r2 = await c.delete(_url(mundo), headers=mundo.headers(mundo.docente_a, EMAIL_A))
        r = await c.put(_url(mundo), headers=mundo.headers(mundo.docente_b, EMAIL_B))
    assert (r1.status_code, r2.status_code) == (204, 204)
    assert r.json()["otros"] == []


async def test_docente_de_otra_comision_recibe_404_y_no_queda_anotado(mundo: Mundo) -> None:
    async with _client() as c:
        r = await c.put(_url(mundo), headers=mundo.headers(mundo.docente_ajeno, "x@test.local"))
    assert r.status_code == 404
    assert await mundo.filas() == 0


async def test_el_duenio_de_la_entrega_recibe_404(mundo: Mundo) -> None:
    # Con Clerk toda cuenta trae `docente`: el rol no alcanza para frenar al alumno.
    async with _client() as c:
        r = await c.put(
            _url(mundo),
            headers=mundo.headers(mundo.alumno, "alumno@test.local", "estudiante,docente"),
        )
    assert r.status_code == 404
    assert await mundo.filas() == 0


async def test_aislamiento_por_tenant(mundo: Mundo) -> None:
    async with _client() as c:
        await c.put(_url(mundo), headers=mundo.headers(mundo.docente_a, EMAIL_A))
    async with mundo.factory() as s:
        # En CI alembic corre como `postgres`: la tabla nueva no le da permisos
        # a `academic_user`. El GRANT va en esta misma transacción y se deshace
        # con ella. Sin él, el SELECT falla por permisos y no por RLS.
        await s.execute(text("GRANT SELECT ON presencias_correccion TO academic_user"))
        await s.execute(text("SET LOCAL ROLE academic_user"))
        # Con BYPASSRLS el conteo daría 0 o no según el rol, no según la policy.
        assert (
            await s.execute(text("SELECT rolbypassrls FROM pg_roles WHERE rolname = current_user"))
        ).scalar_one() is False
        await s.execute(
            text("SELECT set_config('app.current_tenant', :t, true)"),
            {"t": str(mundo.otro_tenant)},
        )
        visibles = (
            await s.execute(
                text("SELECT count(*) FROM presencias_correccion WHERE entrega_id = :e"),
                {"e": str(mundo.entrega)},
            )
        ).scalar_one()
    assert visibles == 0
