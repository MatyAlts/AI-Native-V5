"""Dos docentes calificando la misma entrega (change concurrencia-correcciones-docentes).

Spec `correccion-grading`: la calificacion lleva `version` y `graded_by_email`;
el PATCH con `expected_version` viejo responde 409 `calificacion_modificada`
sin tocar la nota; el POST sobre una entrega ya calificada responde 409
`calificacion_existente` con la calificacion vigente.

Pega contra Postgres real (academic_main MIGRADA) como superuser, igual que
`test_recalificar.py`. Si no hay base o seed para las FKs, se skippea.

    EVAL_TEST_DB_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/academic_main \
        uv run pytest apps/evaluation-service/tests/test_concurrencia_calificacion.py -v
"""

from __future__ import annotations

import asyncio
import os
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from evaluation_service.auth import get_db
from evaluation_service.main import app
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

DB_URL = os.environ.get(
    "EVAL_TEST_DB_URL",
    "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/academic_main",
)

EMAIL_A = "ana.perez@test.local"
EMAIL_B = "jlopez@test.local"


class Mundo:
    def __init__(self, tenant: uuid.UUID, entrega: uuid.UUID) -> None:
        self.tenant = tenant
        self.entrega = entrega
        self.docente_a = uuid.uuid4()
        self.docente_b = uuid.uuid4()
        self.factory: Any = None

    def headers(self, docente: uuid.UUID, email: str) -> dict[str, str]:
        return {
            "X-User-Id": str(docente),
            "X-Tenant-Id": str(self.tenant),
            "X-User-Email": email,
            "X-User-Roles": "docente",
        }

    @property
    def a(self) -> dict[str, str]:
        return self.headers(self.docente_a, EMAIL_A)

    @property
    def b(self) -> dict[str, str]:
        return self.headers(self.docente_b, EMAIL_B)

    async def nota_en_base(self) -> tuple[float, int]:
        async with self.factory() as s:
            row = (
                await s.execute(
                    text("SELECT nota_final, version FROM calificaciones WHERE entrega_id = :e"),
                    {"e": str(self.entrega)},
                )
            ).one()
        return float(row[0]), int(row[1])


@pytest.fixture
async def mundo() -> AsyncIterator[Mundo]:
    """Entrega `submitted` sin calificacion y dos docentes de su comision."""
    engine = create_async_engine(DB_URL)
    try:
        async with engine.connect() as conn:
            triple = (
                await conn.execute(
                    text(
                        "SELECT tp.tenant_id, tp.id, c.id FROM tareas_practicas tp "
                        "JOIN comisiones c ON c.tenant_id = tp.tenant_id LIMIT 1"
                    )
                )
            ).first()
    except Exception as exc:
        await engine.dispose()
        pytest.skip(f"Postgres local no disponible: {exc}")
    if triple is None:
        await engine.dispose()
        pytest.skip("Sin seed de tareas_practicas/comisiones para las FKs")

    tenant_id, tarea_id, comision_id = triple
    m = Mundo(tenant_id, uuid.uuid4())
    m.factory = async_sessionmaker(engine, expire_on_commit=False)

    async with m.factory() as s:
        await s.execute(
            text(
                "INSERT INTO entregas (id, tenant_id, tarea_practica_id, student_pseudonym, "
                "comision_id, estado, ejercicio_estados, submitted_at) "
                "VALUES (:id, :t, :tp, :st, :c, 'submitted', '[]'::jsonb, now())"
            ),
            {
                "id": str(m.entrega),
                "t": str(tenant_id),
                "tp": str(tarea_id),
                "st": str(uuid.uuid4()),
                "c": str(comision_id),
            },
        )
        for docente in (m.docente_a, m.docente_b):
            await s.execute(
                text(
                    "INSERT INTO usuarios_comision "
                    "(id, tenant_id, user_id, comision_id, rol, fecha_desde) "
                    "VALUES (:id, :t, :u, :c, 'docente', CURRENT_DATE)"
                ),
                {
                    "id": str(uuid.uuid4()),
                    "t": str(tenant_id),
                    "u": str(docente),
                    "c": str(comision_id),
                },
            )
        await s.commit()

    async def _get_db() -> AsyncIterator[Any]:
        async with m.factory() as session:
            await session.execute(
                text("SELECT set_config('app.current_tenant', :t, true)"), {"t": str(tenant_id)}
            )
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db] = _get_db
    try:
        yield m
    finally:
        app.dependency_overrides.pop(get_db, None)
        async with m.factory() as s:
            await s.execute(
                text("DELETE FROM calificaciones WHERE entrega_id = :e"), {"e": str(m.entrega)}
            )
            await s.execute(text("DELETE FROM entregas WHERE id = :e"), {"e": str(m.entrega)})
            await s.execute(
                text("DELETE FROM usuarios_comision WHERE user_id IN (:a, :b)"),
                {"a": str(m.docente_a), "b": str(m.docente_b)},
            )
            await s.commit()
        await engine.dispose()


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _calificar(c: AsyncClient, m: Mundo, headers: dict[str, str], nota: float) -> Any:
    return await c.post(
        f"/api/v1/entregas/{m.entrega}/calificar",
        json={"nota_final": nota, "feedback_general": "ok", "detalle_criterios": []},
        headers=headers,
    )


async def _recalificar(
    c: AsyncClient, m: Mundo, headers: dict[str, str], nota: float, version: int | None
) -> Any:
    body: dict[str, Any] = {"nota_final": nota}
    if version is not None:
        body["expected_version"] = version
    return await c.patch(f"/api/v1/entregas/{m.entrega}/calificacion", json=body, headers=headers)


async def test_calificar_arranca_en_version_1_con_email(mundo: Mundo) -> None:
    async with _client() as c:
        r = await _calificar(c, mundo, mundo.a, 7)
    assert r.status_code == 201, r.text
    assert r.json()["version"] == 1
    assert r.json()["graded_by_email"] == EMAIL_A


async def test_calificar_dos_veces_devuelve_la_calificacion_existente(mundo: Mundo) -> None:
    async with _client() as c:
        assert (await _calificar(c, mundo, mundo.a, 7)).status_code == 201
        r = await _calificar(c, mundo, mundo.b, 4)
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert detail["code"] == "calificacion_existente"
    assert detail["message"]
    cal = detail["calificacion"]
    assert cal["nota_final"] == 7
    assert cal["version"] == 1
    assert cal["graded_by_email"] == EMAIL_A
    assert cal["graded_at"]
    assert await mundo.nota_en_base() == (7.0, 1)


async def test_recalificar_con_version_correcta_aplica_y_sube_version(mundo: Mundo) -> None:
    async with _client() as c:
        await _calificar(c, mundo, mundo.a, 7)
        r = await _recalificar(c, mundo, mundo.b, 4, version=1)
    assert r.status_code == 200, r.text
    assert r.json()["version"] == 2
    assert r.json()["nota_final"] == 4
    assert r.json()["graded_by_email"] == EMAIL_B


async def test_recalificar_con_version_vieja_no_pisa(mundo: Mundo) -> None:
    async with _client() as c:
        await _calificar(c, mundo, mundo.a, 5)
        # A re-califica: queda en version 2 con un 7.
        assert (await _recalificar(c, mundo, mundo.a, 7, version=1)).status_code == 200
        # B decidio sobre la version 1, que ya no existe.
        r = await _recalificar(c, mundo, mundo.b, 4, version=1)
    assert r.status_code == 409, r.text
    detail = r.json()["detail"]
    assert detail["code"] == "calificacion_modificada"
    assert detail["message"]
    assert detail["calificacion"]["nota_final"] == 7
    assert detail["calificacion"]["version"] == 2
    assert detail["calificacion"]["graded_by_email"] == EMAIL_A
    assert detail["calificacion"]["updated_at"]
    assert await mundo.nota_en_base() == (7.0, 2)


async def test_recalificar_sin_version_conserva_el_comportamiento_viejo(mundo: Mundo) -> None:
    async with _client() as c:
        await _calificar(c, mundo, mundo.a, 7)
        r = await _recalificar(c, mundo, mundo.b, 4, version=None)
    assert r.status_code == 200, r.text
    assert r.json()["version"] == 2
    assert await mundo.nota_en_base() == (4.0, 2)


async def test_dos_recalificaciones_simultaneas_una_gana_la_otra_409(mundo: Mundo) -> None:
    async with _client() as c:
        await _calificar(c, mundo, mundo.a, 5)
        ra, rb = await asyncio.gather(
            _recalificar(c, mundo, mundo.a, 7, version=1),
            _recalificar(c, mundo, mundo.b, 4, version=1),
        )
    codigos = sorted([ra.status_code, rb.status_code])
    assert codigos == [200, 409], (ra.text, rb.text)
    ganador = ra if ra.status_code == 200 else rb
    nota, version = await mundo.nota_en_base()
    assert version == 2
    assert nota == ganador.json()["nota_final"]


async def test_dos_altas_simultaneas_una_gana_la_otra_409_con_la_ganadora(mundo: Mundo) -> None:
    async with _client() as c:
        ra, rb = await asyncio.gather(
            _calificar(c, mundo, mundo.a, 7),
            _calificar(c, mundo, mundo.b, 4),
        )
    codigos = sorted([ra.status_code, rb.status_code])
    assert codigos == [201, 409], (ra.text, rb.text)
    ganador, perdedor = (ra, rb) if ra.status_code == 201 else (rb, ra)
    detail = perdedor.json()["detail"]
    assert detail["code"] == "calificacion_existente"
    assert detail["calificacion"]["nota_final"] == ganador.json()["nota_final"]
    assert await mundo.nota_en_base() == (float(ganador.json()["nota_final"]), 1)
