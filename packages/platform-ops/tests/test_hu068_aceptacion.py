"""Aceptación HU-068 · el análisis del docente se entiende y no se contradice.

Escrita por el orquestador ANTES de construir; el constructor no la modifica.
Juani delegó los criterios en el orquestador el 30/11/2026. Sale de la revisión
del panel docente de la corrida 02 (`informe-panel-docente.md`, hallazgos A1,
A2, A4 y A6).

Esta parte cubre los datos (platform-ops). La pantalla está en
`apps/web-teacher/tests/Hu068AnalisisDocente.test.tsx` y los contratos de los
servicios en `apps/classifier-service/tests/unit/test_hu068_contratos.py` y
`apps/analytics-service/tests/unit/test_hu068_contratos.py`.

C01  `platform_ops.sin_veredicto(features)`: un solo lugar para «el juez no
     decidió y nadie lo revisó». Verdadero si `needs_review` es verdadero y no
     hay `revision_humana`; falso en cualquier otro caso.
C02  La lista de episodios del alumno trae `ejercicio_id` (de `Episode.meta`) y
     `sin_veredicto` ya calculado.
C03  `RealLongitudinalDataSource.resumen_de_episodios(episode_ids, comision_id,
     academic_session)` devuelve, por episodio de ESA comisión: `episode_id`,
     `student_pseudonym`, `tarea_titulo`, `ejercicio_titulo` (de la tabla
     `ejercicios` por `meta.ejercicio_id`) y `opened_at`. Lo usa la cola de
     revisión para mostrar alumno y ejercicio en vez de un UUID.
N01  Un episodio de otra comisión no aparece en el resumen aunque se pida su id.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

ROOT = Path(__file__).parent.parent.parent.parent
sys.path.insert(0, str(ROOT / "apps/ctr-service/src"))
sys.path.insert(0, str(ROOT / "apps/classifier-service/src"))
sys.path.insert(0, str(ROOT / "apps/analytics-service/src"))


@compiles(JSONB, "sqlite")
def _jsonb_sqlite(element, compiler, **kw):
    return "JSON"


TENANT = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
REVISION = {
    "reviewer_id": "d0c3e7e0-0000-0000-0000-000000000001",
    "verdict": "apropiacion_reflexiva",
}


@pytest.mark.parametrize(
    ("features", "esperado"),
    [
        ({"needs_review": True, "needs_review_reason": "juez_v3_inconsistente: x"}, True),
        ({"needs_review": True, "revision_humana": REVISION}, False),
        ({"needs_review": False}, False),
        ({"regimen_llm": {"estado": "ok"}}, False),
        ({}, False),
        (None, False),
    ],
)
def test_c01_regla_sin_veredicto(features, esperado):
    import platform_ops

    sin_veredicto = getattr(platform_ops, "sin_veredicto", None)
    assert callable(sin_veredicto), "falta platform_ops.sin_veredicto"
    assert sin_veredicto(features) is esperado


@pytest_asyncio.fixture
async def ctr_session() -> AsyncSession:
    from ctr_service.models import Base

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as s:
        yield s
    await engine.dispose()


@pytest_asyncio.fixture
async def classifier_session() -> AsyncSession:
    from classifier_service.models import Base

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as s:
        yield s
    await engine.dispose()


@pytest_asyncio.fixture
async def academic_session() -> AsyncSession:
    from sqlalchemy import text

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "CREATE TABLE tareas_practicas (id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, "
                "template_id TEXT, unidad_id TEXT, codigo TEXT, titulo TEXT)"
            )
        )
        await conn.execute(
            text(
                "CREATE TABLE ejercicios (id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, titulo TEXT)"
            )
        )
    async with async_sessionmaker(engine, expire_on_commit=False)() as s:
        yield s
    await engine.dispose()


async def _episodio(session, comision_id, student, opened_at, meta=None, problema_id=None) -> UUID:
    from ctr_service.models import Episode

    ep = Episode(
        id=uuid4(),
        tenant_id=TENANT,
        comision_id=comision_id,
        student_pseudonym=student,
        problema_id=problema_id or uuid4(),
        opened_at=opened_at,
        meta=meta or {},
        closed_at=opened_at + timedelta(minutes=30),
        estado="closed",
        prompt_system_hash="p" * 64,
        prompt_system_version="v1.0.0",
        classifier_config_hash="c" * 64,
        curso_config_hash="d" * 64,
        events_count=0,
        last_chain_hash="0" * 64,
    )
    session.add(ep)
    await session.commit()
    return ep.id


async def _clasificacion(session, episode_id, comision_id, appropriation, features, when):
    from classifier_service.models import Classification
    from sqlalchemy import func, select

    max_id = (await session.execute(select(func.max(Classification.id)))).scalar() or 0
    session.add(
        Classification(
            id=max_id + 1,
            episode_id=episode_id,
            tenant_id=TENANT,
            comision_id=comision_id,
            classifier_config_hash="c" * 64,
            appropriation=appropriation,
            appropriation_reason="x",
            classified_at=when,
            is_current=True,
            features=features,
        )
    )
    await session.commit()


async def test_c02_la_lista_del_alumno_trae_ejercicio_y_sin_veredicto(
    ctr_session, classifier_session, academic_session
):
    from platform_ops.real_datasources import RealLongitudinalDataSource

    comision_id, student = uuid4(), uuid4()
    ej = uuid4()
    t0 = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)
    ep1 = await _episodio(ctr_session, comision_id, student, t0, meta={"ejercicio_id": str(ej)})
    ep2 = await _episodio(ctr_session, comision_id, student, t0 + timedelta(hours=1))
    await _clasificacion(
        classifier_session,
        ep1,
        comision_id,
        "apropiacion_superficial",
        {"needs_review": True, "needs_review_reason": "juez_v3_inconsistente: x"},
        t0,
    )
    await _clasificacion(
        classifier_session,
        ep2,
        comision_id,
        "apropiacion_reflexiva",
        {"regimen_llm": {"estado": "ok"}},
        t0,
    )
    ds = RealLongitudinalDataSource(ctr_session, classifier_session, TENANT)
    eps = {
        e["episode_id"]: e
        for e in await ds.list_episodes_with_classifications_for_student(
            student, comision_id, academic_session
        )
    }
    assert eps[str(ep1)]["ejercicio_id"] == str(ej)
    assert eps[str(ep1)]["sin_veredicto"] is True
    assert eps[str(ep2)]["ejercicio_id"] is None
    assert eps[str(ep2)]["sin_veredicto"] is False
    # La etiqueta guardada no cambia.
    assert eps[str(ep1)]["appropriation"] == "apropiacion_superficial"


async def test_c03_resumen_de_episodios_para_la_cola(
    ctr_session, classifier_session, academic_session
):
    from platform_ops.real_datasources import RealLongitudinalDataSource
    from sqlalchemy import text

    comision_id, student = uuid4(), uuid4()
    tp, ej = uuid4(), uuid4()
    await academic_session.execute(
        text(
            "INSERT INTO tareas_practicas (id, tenant_id, codigo, titulo) VALUES (:i, :t, 'TP2', 'Secuenciales')"
        ),
        {"i": str(tp), "t": str(TENANT)},
    )
    await academic_session.execute(
        text(
            "INSERT INTO ejercicios (id, tenant_id, titulo) VALUES (:i, :t, 'Ficha del alumno (2027)')"
        ),
        {"i": str(ej), "t": str(TENANT)},
    )
    await academic_session.commit()
    t0 = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)
    ep = await _episodio(
        ctr_session, comision_id, student, t0, meta={"ejercicio_id": str(ej)}, problema_id=tp
    )
    ds = RealLongitudinalDataSource(ctr_session, classifier_session, TENANT)
    assert hasattr(ds, "resumen_de_episodios"), "falta resumen_de_episodios"
    filas = await ds.resumen_de_episodios([ep], comision_id, academic_session)
    assert len(filas) == 1
    f = filas[0]
    assert f["episode_id"] == str(ep)
    assert f["student_pseudonym"] == str(student)
    assert f["tarea_titulo"] == "Secuenciales"
    assert f["ejercicio_titulo"] == "Ficha del alumno (2027)"
    assert f["opened_at"]


async def test_n01_el_resumen_no_cruza_comisiones(
    ctr_session, classifier_session, academic_session
):
    from platform_ops.real_datasources import RealLongitudinalDataSource

    mia, otra = uuid4(), uuid4()
    t0 = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)
    ajeno = await _episodio(ctr_session, otra, uuid4(), t0)
    ds = RealLongitudinalDataSource(ctr_session, classifier_session, TENANT)
    assert hasattr(ds, "resumen_de_episodios"), "falta resumen_de_episodios"
    assert await ds.resumen_de_episodios([ajeno], mia, academic_session) == []
