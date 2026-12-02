"""Tests de apoyo de HU-072 (constructor). La aceptación es
`test_hu072_desanimo.py`; acá van más frases y la lista de episodios del alumno."""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from platform_ops import senales_de_desanimo
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

ROOT = Path(__file__).parent.parent.parent.parent
sys.path.insert(0, str(ROOT / "apps/ctr-service/src"))
sys.path.insert(0, str(ROOT / "apps/classifier-service/src"))


@compiles(JSONB, "sqlite")
def _jsonb_sqlite(element, compiler, **kw):
    return "JSON"


TENANT = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")


@pytest.mark.parametrize(
    "frase",
    [
        "ya fue, abandono la materia",
        "quiero dejar todo",
        "me doy por vencida",
        "no doy más",
        "soy una inútil",
        "estoy podrido de esto",
        "nunca me sale nada",
        "Me cansé. Lo dejo.",
    ],
)
def test_otras_frases_de_desanimo(frase: str) -> None:
    assert senales_de_desanimo([frase]) == [frase]


@pytest.mark.parametrize(
    "frase",
    [
        "no puedo masticar el enunciado jaja",
        "lo dejo acá el código, fijate",
        "el programa no sirve para negativos",
        "dejo la variable en 0 y sumo",
        "no puedo entender el Mientras",
        "¿me sale nada si no ingreso el nombre?",
    ],
)
def test_frases_que_no_son_desanimo(frase: str) -> None:
    assert senales_de_desanimo([frase]) == []


def test_ignora_lo_que_no_es_texto() -> None:
    assert senales_de_desanimo([None, 3, "me rindo"]) == ["me rindo"]  # type: ignore[list-item]


def test_la_cita_recortada_mide_160() -> None:
    (cita,) = senales_de_desanimo(["me rindo " + "x" * 400])
    assert len(cita) == 160
    assert cita.endswith("…")


# ── La lista de episodios del alumno ──────────────────────────────────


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
    async with async_sessionmaker(engine, expire_on_commit=False)() as s:
        yield s
    await engine.dispose()


_ID = iter(range(1, 10_000))


async def _episodio(session, comision_id, student, opened_at, eventos) -> UUID:
    from ctr_service.models import Episode, Event

    ep = Episode(
        id=uuid4(),
        tenant_id=TENANT,
        comision_id=comision_id,
        student_pseudonym=student,
        problema_id=uuid4(),
        opened_at=opened_at,
        meta={},
        closed_at=opened_at + timedelta(minutes=30),
        estado="closed",
        prompt_system_hash="p" * 64,
        prompt_system_version="v1.0.0",
        classifier_config_hash="c" * 64,
        curso_config_hash="d" * 64,
        events_count=len(eventos),
        last_chain_hash="0" * 64,
    )
    session.add(ep)
    for seq, (tipo, payload) in enumerate(eventos):
        session.add(
            Event(
                id=next(_ID),
                event_uuid=uuid4(),
                episode_id=ep.id,
                tenant_id=TENANT,
                seq=seq,
                event_type=tipo,
                ts=opened_at + timedelta(seconds=seq),
                payload=payload,
                self_hash="a" * 64,
                chain_hash="b" * 64,
                prev_chain_hash="0" * 64,
                prompt_system_hash="p" * 64,
                prompt_system_version="v1.0.0",
                classifier_config_hash="c" * 64,
            )
        )
    await session.commit()
    return ep.id


def _prompt(texto: str) -> tuple[str, dict]:
    return ("prompt_enviado", {"content": texto, "prompt_kind": "solicitud_directa"})


async def test_la_lista_del_docente_trae_solo_las_citas_de_cada_episodio(
    ctr_session, classifier_session, academic_session
) -> None:
    from platform_ops.real_datasources import RealLongitudinalDataSource

    comision_id, student = uuid4(), uuid4()
    t0 = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)
    triste = await _episodio(
        ctr_session,
        comision_id,
        student,
        t0,
        [
            ("episodio_abierto", {}),
            _prompt("que es Definir?"),
            ("tutor_respondio", {"content": "me rindo"}),  # no es del alumno
            _prompt("mejor dejo la carrera"),
            _prompt("me rindo"),
        ],
    )
    tranquilo = await _episodio(
        ctr_session,
        comision_id,
        student,
        t0 + timedelta(hours=1),
        [("episodio_abierto", {}), _prompt("no puedo creer que ande!")],
    )
    ds = RealLongitudinalDataSource(ctr_session, classifier_session, TENANT)

    eps = {
        e["episode_id"]: e
        for e in await ds.list_episodes_with_classifications_for_student(
            student, comision_id, academic_session, con_desanimo=True
        )
    }
    assert eps[str(triste)]["desanimo"] == ["mejor dejo la carrera", "me rindo"]
    assert eps[str(tranquilo)]["desanimo"] == []


async def test_sin_el_flag_no_lee_mensajes(
    ctr_session, classifier_session, academic_session
) -> None:
    from platform_ops.real_datasources import RealLongitudinalDataSource

    comision_id, student = uuid4(), uuid4()
    t0 = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)
    ep = await _episodio(
        ctr_session, comision_id, student, t0, [("episodio_abierto", {}), _prompt("me rindo")]
    )
    ds = RealLongitudinalDataSource(ctr_session, classifier_session, TENANT)
    (fila,) = await ds.list_episodes_with_classifications_for_student(
        student, comision_id, academic_session
    )
    assert fila["episode_id"] == str(ep)
    assert fila["desanimo"] == []
