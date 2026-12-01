"""`GET /api/v1/entregas/conteos` contra Postgres real (change
`correcciones-lista-secciones`).

Lo que se prueba no es que cuente: es que cuente LO MISMO que el listado. Los
dos endpoints comparten `_condiciones_de_listado`; si alguien vuelve a
separarlos, `TestEquivalenciaConElListado` falla. Verificado el 2026-12-01:
agregando `Entrega.estado != "returned"` solo en `list_entregas`, los dos casos
del test de equivalencia se pusieron rojos.

Correr:
    EVAL_TEST_DB_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/academic_main \
        uv run pytest apps/evaluation-service/tests/integration/test_conteos_db.py -v
Sin esa env var se SKIPEAN. Cada test revierte lo que crea.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
import pytest_asyncio
from evaluation_service.auth.dependencies import User
from evaluation_service.models.entregas import Entrega
from evaluation_service.routes.entregas import contar_entregas, list_entregas
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

_DSN = os.environ.get("EVAL_TEST_DB_URL")

pytestmark = pytest.mark.skipif(
    not _DSN, reason="Sin EVAL_TEST_DB_URL: estos tests necesitan Postgres real"
)

TENANT = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
_ADMIN = {"docente_admin"}


def _user(roles: set[str], uid: UUID | None = None) -> User:
    return User(
        id=uid or uuid.uuid4(),
        tenant_id=TENANT,
        email="d@utn.edu.ar",
        roles=frozenset(roles),
        realm="utn",
    )


@pytest_asyncio.fixture
async def db() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(_DSN or "")
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        await session.execute(
            text("SELECT set_config('app.current_tenant', :t, true)"), {"t": str(TENANT)}
        )
        try:
            yield session
        finally:
            await session.rollback()
    await engine.dispose()


async def _comision(db: AsyncSession) -> UUID:
    """Una comision existente del tenant. Los tests filtran por un TP propio, asi
    que las entregas que la comision ya tenga no interfieren."""
    com = (
        await db.execute(
            text("SELECT id FROM comisiones WHERE tenant_id = :t LIMIT 1"), {"t": str(TENANT)}
        )
    ).scalar_one_or_none()
    if com is None:
        pytest.skip("la base no tiene comisiones sembradas")
    return UUID(str(com))


async def _tp(db: AsyncSession, comision: UUID) -> UUID:
    tp_id = uuid.uuid4()
    await db.execute(
        text(
            "INSERT INTO tareas_practicas "
            "(id, tenant_id, comision_id, codigo, titulo, enunciado, created_by) "
            "VALUES (:id, :t, :c, :cod, 'Conteos', 'Test', :u)"
        ),
        {
            "id": str(tp_id),
            "t": str(TENANT),
            "c": str(comision),
            "cod": f"CT-{tp_id.hex[:8]}",
            "u": str(uuid.uuid4()),
        },
    )
    return tp_id


async def _entrega(
    db: AsyncSession,
    comision: UUID,
    tp: UUID,
    estado: str,
    *,
    nota: float | None = None,
    borrada: bool = False,
) -> UUID:
    e = Entrega(
        id=uuid.uuid4(),
        tenant_id=TENANT,
        tarea_practica_id=tp,
        student_pseudonym=uuid.uuid4(),
        comision_id=comision,
        estado=estado,
        ejercicio_estados=[],
        deleted_at=datetime.now(UTC) if borrada else None,
    )
    db.add(e)
    await db.flush()
    if nota is not None:
        await db.execute(
            text(
                "INSERT INTO calificaciones (id, tenant_id, entrega_id, nota_final, graded_by) "
                "VALUES (:id, :t, :e, :n, :u)"
            ),
            {
                "id": str(uuid.uuid4()),
                "t": str(TENANT),
                "e": str(e.id),
                "n": nota,
                "u": str(uuid.uuid4()),
            },
        )
        await db.flush()
    return e.id


async def _sembrar(db: AsyncSession, comision: UUID, tp: UUID) -> None:
    """3 draft, 7 submitted (2 re-entregas), 4 graded, 3 returned y 1 borrada."""
    for _ in range(3):
        await _entrega(db, comision, tp, "draft")
    for _ in range(5):
        await _entrega(db, comision, tp, "submitted")
    for _ in range(2):
        await _entrega(db, comision, tp, "submitted", nota=5)
    for _ in range(4):
        await _entrega(db, comision, tp, "graded", nota=8)
    for _ in range(3):
        await _entrega(db, comision, tp, "returned", nota=4)
    await _entrega(db, comision, tp, "graded", nota=9, borrada=True)


async def _asignar(db: AsyncSession, user: User, comision: UUID) -> None:
    await db.execute(
        text(
            "INSERT INTO usuarios_comision "
            "(id, tenant_id, user_id, comision_id, rol, fecha_desde) "
            "VALUES (:id, :t, :u, :c, 'docente', CURRENT_DATE)"
        ),
        {"id": str(uuid.uuid4()), "t": str(TENANT), "u": str(user.id), "c": str(comision)},
    )


async def _contar(db: AsyncSession, user: User, **kw: Any) -> dict[str, int]:
    params: dict[str, Any] = {"comision_id": None, "tarea_practica_id": None}
    params.update(kw)
    return (await contar_entregas(**params, user=user, db=db)).model_dump()


async def _total_listado(db: AsyncSession, user: User, **kw: Any) -> int:
    """Recorre TODAS las paginas del listado (con limit chico a proposito)."""
    total = 0
    cursor: UUID | None = None
    while True:
        params: dict[str, Any] = {
            "tarea_practica_id": None,
            "comision_id": None,
            "estado": None,
            "student_pseudonym": None,
            "reentrega": None,
            "cursor": cursor,
            "limit": 2,
            "user": user,
            "db": db,
        }
        params.update(kw)
        resp = await list_entregas(**params)
        total += len(resp.data)
        if resp.meta.cursor_next is None:
            return total
        cursor = UUID(resp.meta.cursor_next)


class TestTotales:
    async def test_totales_de_la_comision_propia(self, db: AsyncSession) -> None:
        com = await _comision(db)
        tp = await _tp(db, com)
        await _sembrar(db, com, tp)
        yo = _user({"docente"})
        await _asignar(db, yo, com)
        assert await _contar(db, yo, comision_id=com, tarea_practica_id=tp) == {
            "draft": 3,
            "submitted": 7,
            "graded": 4,
            "returned": 3,
            "reentregas": 2,
        }

    async def test_respeta_el_filtro_por_tp(self, db: AsyncSession) -> None:
        com = await _comision(db)
        tp1, tp2 = await _tp(db, com), await _tp(db, com)
        await _sembrar(db, com, tp1)
        await _entrega(db, com, tp2, "submitted")
        totales = await _contar(db, _user(_ADMIN), comision_id=com, tarea_practica_id=tp2)
        assert totales == {"draft": 0, "submitted": 1, "graded": 0, "returned": 0, "reentregas": 0}

    async def test_comision_ajena_da_todo_en_cero(self, db: AsyncSession) -> None:
        com = await _comision(db)
        tp = await _tp(db, com)
        await _sembrar(db, com, tp)
        # Un docente asignado a OTRA comision (si no tuviera ninguna, se degrada
        # a alumno y cuenta las propias, que tambien son 0; asi se prueba la
        # rama que importa: el IN de comisiones).
        otra = (
            await db.execute(
                text("SELECT id FROM comisiones WHERE tenant_id = :t AND id <> :c LIMIT 1"),
                {"t": str(TENANT), "c": str(com)},
            )
        ).scalar_one_or_none()
        if otra is None:
            pytest.skip("hace falta una segunda comision sembrada")
        ajeno = _user({"docente"})
        await _asignar(db, ajeno, UUID(str(otra)))
        totales = await _contar(db, ajeno, comision_id=com, tarea_practica_id=tp)
        assert totales == {"draft": 0, "submitted": 0, "graded": 0, "returned": 0, "reentregas": 0}

    async def test_las_borradas_no_cuentan(self, db: AsyncSession) -> None:
        com = await _comision(db)
        tp = await _tp(db, com)
        await _entrega(db, com, tp, "graded", nota=7, borrada=True)
        totales = await _contar(db, _user(_ADMIN), comision_id=com, tarea_practica_id=tp)
        assert totales["graded"] == 0

    async def test_un_alumno_solo_cuenta_las_propias(self, db: AsyncSession) -> None:
        com = await _comision(db)
        tp = await _tp(db, com)
        await _sembrar(db, com, tp)
        # Rol docente heredado de Clerk pero sin comisiones: se degrada a alumno.
        alumno = _user({"estudiante", "docente"})
        totales = await _contar(db, alumno, comision_id=com, tarea_practica_id=tp)
        assert sum(totales.values()) == 0


class TestEquivalenciaConElListado:
    """Cada total == largo del listado pidiendo ese estado, todas las paginas."""

    @pytest.mark.parametrize("roles", [{"docente"}, _ADMIN])
    async def test_cada_total_coincide_con_el_listado(
        self, db: AsyncSession, roles: set[str]
    ) -> None:
        com = await _comision(db)
        tp = await _tp(db, com)
        await _sembrar(db, com, tp)
        user = _user(roles)
        if "docente" in roles:
            await _asignar(db, user, com)
        totales = await _contar(db, user, comision_id=com, tarea_practica_id=tp)
        for estado in ("draft", "submitted", "graded", "returned"):
            n = await _total_listado(db, user, comision_id=com, tarea_practica_id=tp, estado=estado)
            assert totales[estado] == n, estado
        n_re = await _total_listado(db, user, comision_id=com, tarea_practica_id=tp, reentrega=True)
        assert totales["reentregas"] == n_re
