"""Aceptacion HU-115: Excel con el estado academico y las notas para Moodle.

La escribe el orquestador antes de construir; el constructor no la modifica.

DISENO PEDIDO
-------------
`GET /api/v1/entregas/estado-academico.xlsx?comision_id=<uuid>` (registrada ANTES
de `/{entrega_id}`). Solo staff de esa comision (`usuarios_comision`) o
superadmin/docente_admin; el resto 403. El ROL `docente` no alcanza: con Clerk
lo trae toda cuenta, tambien la de un alumno.

Hoja «Estado académico»: titulo con la comision y la fecha (dd/mm/aaaa) arriba;
dos filas de encabezado. La segunda dice «Alumno», «Email», por TP «Estado» /
«Ejercicios» / «Nota», y al final «Entregados» / «Promedio». La primera lleva el
titulo de cada TP sobre su columna «Estado».

Hoja «Notas para Moodle»: fila 1 = «Email», «Alumno» y por TP
«<titulo> - Nota» / «<titulo> - Comentario». Nada mas.

Corre contra un Postgres propio (testcontainers) con las tablas de los modelos
reales. No se saltea: sin Docker falla.
"""

from __future__ import annotations

import io
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from academic_service.models import Base as AcademicBase
from evaluation_service.auth import get_db
from evaluation_service.main import app
from evaluation_service.models.base import Base as EvaluationBase
from httpx import ASGITransport, AsyncClient, Response
from openpyxl import load_workbook
from openpyxl.workbook.workbook import Workbook
from openpyxl.worksheet.worksheet import Worksheet
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from testcontainers.postgres import PostgresContainer

RUTA = "/api/v1/entregas/estado-academico.xlsx"
MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
TENANT = uuid.uuid4()
COMISION = uuid.uuid4()
OTRA_COMISION = uuid.uuid4()
DOCENTE = uuid.uuid4()
DOCENTE_AJENO = uuid.uuid4()
CREADOR = uuid.uuid4()

ANA, BETO, CARLA, DARIO, ELSA, FEDE, SINMAIL, BAJA = (uuid.uuid4() for _ in range(8))

TP1 = "TP 1 · Secuenciales"
TP2 = "TP 2 · Condicionales"
TP3 = "TP 3 · Repetitivas"
VIEJO = "TP 0 · Diagnóstico"
TITULOS = [VIEJO, TP1, TP2, TP3]


@pytest.fixture(scope="module")
def dsn() -> Iterator[str]:
    with PostgresContainer("postgres:16-alpine") as pg:
        host, port = pg.get_container_host_ip(), pg.get_exposed_port(5432)
        yield f"postgresql+asyncpg://{pg.username}:{pg.password}@{host}:{port}/{pg.dbname}"


class Siembra:
    def __init__(self, s: AsyncSession) -> None:
        self.s = s

    async def fila(self, tabla: str, **valores: Any) -> uuid.UUID:
        valores = {"id": uuid.uuid4(), "tenant_id": TENANT, **valores}
        if tabla == "student_profiles":
            valores.pop("id")
        meta = EvaluationBase if tabla in ("entregas", "calificaciones") else AcademicBase
        await self.s.execute(meta.metadata.tables[tabla].insert().values(**valores))
        return valores.get("id", uuid.uuid4())

    async def alumno(
        self, uid: uuid.UUID, nombre: str, email: str | None, *, baja: bool = False
    ) -> None:
        await self.fila(
            "inscripciones",
            comision_id=COMISION,
            student_pseudonym=uid,
            fecha_inscripcion=datetime.now(UTC).date(),
            deleted_at=datetime.now(UTC) if baja else None,
        )
        await self.fila(
            "student_profiles",
            student_pseudonym=uid,
            full_name=nombre,
            email=email,
            updated_at=datetime.now(UTC),
        )

    async def tp(
        self,
        titulo: str,
        estado: str,
        unidad: uuid.UUID | None,
        *,
        codigo: str | None = None,
        version: int = 1,
        padre: uuid.UUID | None = None,
        ejercicios: int = 2,
        comision: uuid.UUID = COMISION,
    ) -> uuid.UUID:
        tp = await self.fila(
            "tareas_practicas",
            comision_id=comision,
            codigo=codigo or titulo[:20],
            titulo=titulo,
            enunciado="x",
            estado=estado,
            version=version,
            parent_tarea_id=padre,
            unidad_id=unidad,
            created_by=CREADOR,
        )
        for n in range(1, ejercicios + 1):
            await self.fila(
                "tp_ejercicios",
                tarea_practica_id=tp,
                ejercicio_id=uuid.uuid4(),
                orden=n,
                peso_en_tp=0.5,
            )
        return tp

    async def entrega(
        self,
        tp: uuid.UUID,
        alumno: uuid.UUID,
        estado: str,
        *,
        completos: int = 0,
        nota: float | None = None,
        comentario: str | None = None,
    ) -> None:
        e = await self.fila(
            "entregas",
            tarea_practica_id=tp,
            student_pseudonym=alumno,
            comision_id=COMISION,
            estado=estado,
            ejercicio_estados=[{"orden": n, "completado": n <= completos} for n in (1, 2)],
            submitted_at=None if estado == "draft" else datetime.now(UTC),
        )
        if nota is not None:
            await self.fila(
                "calificaciones",
                entrega_id=e,
                graded_by=DOCENTE,
                nota_final=nota,
                feedback_general=comentario,
            )


async def _sembrar(s: AsyncSession) -> None:
    sb = Siembra(s)
    # Sin FKs: el escenario no necesita universidad, carrera ni plan.
    await s.execute(text("SET session_replication_role = replica"))
    for cid, nombre in ((COMISION, "Comisión Ñandú"), (OTRA_COMISION, "Ajena")):
        await sb.fila(
            "comisiones",
            id=cid,
            materia_id=uuid.uuid4(),
            periodo_id=uuid.uuid4(),
            codigo=nombre[:10],
            nombre=nombre,
        )
    for uid, cid in ((DOCENTE, COMISION), (DOCENTE_AJENO, OTRA_COMISION)):
        await sb.fila(
            "usuarios_comision",
            comision_id=cid,
            user_id=uid,
            rol="titular",
            fecha_desde=datetime.now(UTC).date(),
        )

    # Inscriptos a proposito fuera de orden.
    await sb.alumno(ELSA, "Elsa Sosa", "elsa@x.com")
    await sb.alumno(ANA, "Ana Pérez", "ana@x.com")
    await sb.alumno(SINMAIL, "Gina Vega", None)
    await sb.alumno(CARLA, "Carla Ruiz", "carla@x.com")
    await sb.alumno(BETO, "=2+3", "beto@x.com")
    await sb.alumno(FEDE, "Fede Toro", "fede@x.com")
    await sb.alumno(DARIO, "Darío Luna", "dario@x.com")
    await sb.alumno(BAJA, "Alguien Que Se Fue", "baja@x.com", baja=True)

    # Las unidades se crean al reves: manda `orden`.
    u: dict[int, uuid.UUID] = {}
    for orden in (3, 1, 2, 0):
        u[orden] = await sb.fila(
            "unidades", comision_id=COMISION, nombre=f"U{orden}", orden=orden, created_by=CREADOR
        )
    await sb.tp(TP3, "published", u[3])
    tp2_v1 = await sb.tp(TP2 + " (vieja)", "archived", u[2], codigo="TP2")
    tp2 = await sb.tp(TP2, "published", u[2], codigo="TP2", version=2, padre=tp2_v1)
    tp1 = await sb.tp(TP1, "published", u[1], codigo="TP1")
    # Una version nueva todavia en borrador no reemplaza a la publicada.
    await sb.tp(TP1 + " (nueva)", "draft", u[1], codigo="TP1", version=2, padre=tp1)
    viejo = await sb.tp(VIEJO, "archived", u[0])
    await sb.tp("Archivado sin entregas", "archived", u[3])
    await sb.tp("Borrador", "draft", u[3])
    await sb.tp("De otra comision", "published", None, comision=OTRA_COMISION)

    await sb.entrega(viejo, ANA, "graded", completos=2, nota=4)
    await sb.entrega(
        tp1, ANA, "graded", completos=2, nota=8.5, comentario="Muy bien.\nCuidá\tlos nombres."
    )
    await sb.entrega(tp1, BETO, "graded", completos=2, nota=7, comentario="=SUMA(A1:A9)")
    await sb.entrega(tp1, CARLA, "returned", completos=1, nota=3)
    await sb.entrega(tp1, DARIO, "submitted", completos=2, nota=2)  # reentrega
    await sb.entrega(tp1, ELSA, "draft", completos=1)
    await sb.entrega(tp1, FEDE, "draft", completos=0)
    await sb.entrega(tp1, BAJA, "graded", completos=2, nota=10)
    # Beto entrego la version vieja del TP 2; Ana, la nueva.
    await sb.entrega(
        tp2_v1, BETO, "graded", completos=2, nota=0, comentario="-1 por entregar tarde"
    )
    await sb.entrega(tp2, ANA, "graded", completos=2, nota=9)
    await s.execute(text("SET session_replication_role = DEFAULT"))


@pytest.fixture
async def cliente(dsn: str) -> AsyncIterator[AsyncClient]:
    engine = create_async_engine(dsn)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as c:
        await c.execute(text("DROP SCHEMA public CASCADE"))
        await c.execute(text("CREATE SCHEMA public"))
        await c.execute(text('CREATE EXTENSION IF NOT EXISTS "uuid-ossp"'))
        await c.run_sync(AcademicBase.metadata.create_all)
        await c.run_sync(EvaluationBase.metadata.create_all)
    async with factory() as s:
        await _sembrar(s)
        await s.commit()

    async def _db() -> AsyncIterator[AsyncSession]:
        async with factory() as s:
            yield s

    app.dependency_overrides[get_db] = _db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        yield c
    app.dependency_overrides.pop(get_db, None)
    await engine.dispose()


async def _pedir(
    c: AsyncClient,
    uid: uuid.UUID = DOCENTE,
    roles: str = "estudiante,docente",
    comision: uuid.UUID = COMISION,
) -> Response:
    return await c.get(
        RUTA,
        params={"comision_id": str(comision)},
        headers={
            "X-User-Id": str(uid),
            "X-Tenant-Id": str(TENANT),
            "X-User-Email": "d@x.com",
            "X-User-Roles": roles,
        },
    )


async def _libro(c: AsyncClient) -> Workbook:
    r = await _pedir(c)
    assert r.status_code == 200, f"el Excel no se pudo bajar: {r.status_code} {r.text[:200]}"
    return load_workbook(io.BytesIO(r.content))


def _fila_encabezado(ws: Worksheet) -> int:
    for f in range(1, 20):
        valores = [c.value for c in ws[f]]
        if "Alumno" in valores and "Email" in valores:
            return f
    pytest.fail("no hay fila de encabezado con «Alumno» y «Email»")


def _tps(ws: Worksheet) -> list[str]:
    """Titulos de TP, de izquierda a derecha, sobre cada columna «Estado»."""
    h = _fila_encabezado(ws)
    return [ws.cell(h - 1, c.column).value for c in ws[h] if c.value == "Estado"]


def _celda(ws: Worksheet, alumno: str, tp: str | None, col: str) -> Any:
    h = _fila_encabezado(ws)
    fila = next(f for f in range(h + 1, ws.max_row + 1) if _valor(ws, f, "Alumno") == alumno)
    if tp is None:
        n = next(c.column for c in ws[h] if c.value == col)
    else:
        base = next(
            c.column for c in ws[h] if c.value == "Estado" and ws.cell(h - 1, c.column).value == tp
        )
        n = base + ["Estado", "Ejercicios", "Nota"].index(col)
        assert ws.cell(h, n).value == col
    return ws.cell(fila, n)


def _valor(ws: Worksheet, fila: int, col: str) -> Any:
    h = _fila_encabezado(ws)
    return ws.cell(fila, next(c.column for c in ws[h] if c.value == col)).value


def _alumnos(ws: Worksheet) -> list[str]:
    h = _fila_encabezado(ws)
    return [v for f in range(h + 1, ws.max_row + 1) if (v := _valor(ws, f, "Alumno"))]


def _moodle(wb: Workbook) -> dict[str, dict[str, Any]]:
    ws = wb["Notas para Moodle"]
    enc = [c.value for c in ws[1]]
    return {
        f[enc.index("Alumno")].value: dict(zip(enc, f, strict=True))
        for f in ws.iter_rows(min_row=2)
    }


NOMBRES = ["Ana Pérez", "Carla Ruiz", "Darío Luna", "Elsa Sosa", "Fede Toro", "Gina Vega"]


async def test_c01_baja_un_xlsx_con_las_dos_hojas(cliente: AsyncClient) -> None:
    r = await _pedir(cliente)
    assert r.status_code == 200, r.text[:200]
    assert r.headers["content-type"].startswith(MIME)
    assert ".xlsx" in r.headers["content-disposition"]
    assert load_workbook(io.BytesIO(r.content)).sheetnames == [
        "Estado académico",
        "Notas para Moodle",
    ]


async def test_c02_una_fila_por_inscripto_ordenada_y_sin_bajas(cliente: AsyncClient) -> None:
    wb = await _libro(cliente)
    for alumnos in (_alumnos(wb["Estado académico"]), list(_moodle(wb))):
        assert len(alumnos) == 7
        assert "Alguien Que Se Fue" not in alumnos
        assert [a for a in alumnos if a != "=2+3"] == NOMBRES


async def test_c03_las_columnas_salen_de_los_tp_en_orden_de_unidad(cliente: AsyncClient) -> None:
    wb = await _libro(cliente)
    assert _tps(wb["Estado académico"]) == TITULOS
    esperado = ["Email", "Alumno"]
    for t in TITULOS:
        esperado += [f"{t} - Nota", f"{t} - Comentario"]
    assert [c.value for c in wb["Notas para Moodle"][1]] == esperado


async def test_c03_la_version_vieja_entregada_cuenta_en_la_unica_columna(
    cliente: AsyncClient,
) -> None:
    ws = (await _libro(cliente))["Estado académico"]
    assert _celda(ws, "=2+3", TP2, "Estado").value == "Corregido"
    assert _celda(ws, "=2+3", TP2, "Nota").value == 0
    assert _celda(ws, "Ana Pérez", TP2, "Nota").value == 9


@pytest.mark.parametrize(
    ("alumno", "estado", "ejercicios", "nota"),
    [
        ("Ana Pérez", "Corregido", "2/2", 8.5),
        ("Carla Ruiz", "Devuelto", "1/2", None),
        ("Darío Luna", "Entregado", "2/2", None),
        ("Elsa Sosa", "En curso", "1/2", None),
        ("Fede Toro", "Sin empezar", "0/2", None),
        ("Gina Vega", "Sin empezar", "0/2", None),
    ],
)
async def test_c04_estado_ejercicios_y_nota_por_tp(
    cliente: AsyncClient, alumno: str, estado: str, ejercicios: str, nota: float | None
) -> None:
    ws = (await _libro(cliente))["Estado académico"]
    assert [_celda(ws, alumno, TP1, c).value for c in ("Estado", "Ejercicios", "Nota")] == [
        estado,
        ejercicios,
        nota,
    ]


@pytest.mark.parametrize(
    ("alumno", "entregados", "promedio"),
    [
        ("Ana Pérez", "3/4", pytest.approx(7.17, abs=0.01)),
        ("=2+3", "2/4", pytest.approx(3.5)),
        ("Darío Luna", "1/4", None),  # reentrego: entregado, sin nota firme
        ("Carla Ruiz", "0/4", None),  # devuelto: lo tiene el alumno
        ("Gina Vega", "0/4", None),
    ],
)
async def test_c04_entregados_y_promedio(
    cliente: AsyncClient, alumno: str, entregados: str, promedio: Any
) -> None:
    ws = (await _libro(cliente))["Estado académico"]
    assert _celda(ws, alumno, None, "Entregados").value == entregados
    assert _celda(ws, alumno, None, "Promedio").value == promedio


async def test_c05_titulo_resumen_filtros_y_paneles_fijos(cliente: AsyncClient) -> None:
    ws = (await _libro(cliente))["Estado académico"]
    h = _fila_encabezado(ws)
    arriba = " ".join(
        str(c.value) for f in ws.iter_rows(max_row=h - 2) for c in f if c.value is not None
    )
    hoy = datetime.now(ZoneInfo("America/Argentina/Mendoza")).strftime("%d/%m/%Y")
    assert "Comisión Ñandú" in arriba
    assert hoy in arriba
    for rotulo in ("Alumnos", "Entregas", "Sin corregir", "Promedio"):
        assert rotulo.lower() in arriba.lower()
    assert ws.freeze_panes is not None
    fijo = ws[ws.freeze_panes]
    assert fijo.row == h + 1
    assert fijo.column >= 2
    assert ws.auto_filter.ref is not None
    assert ws.auto_filter.ref.startswith(f"A{h}:")


async def test_c05_cada_estado_tiene_su_color(cliente: AsyncClient) -> None:
    ws = (await _libro(cliente))["Estado académico"]
    colores = {
        _celda(ws, a, TP1, "Estado").value: _celda(ws, a, TP1, "Estado").fill.fgColor.rgb
        for a in NOMBRES
    }
    assert len(colores) == 5
    assert len(set(colores.values())) == 5, colores


async def test_c06_la_hoja_de_moodle_es_plana_y_numerica(cliente: AsyncClient) -> None:
    wb = await _libro(cliente)
    ws = wb["Notas para Moodle"]
    assert not ws.merged_cells.ranges
    assert ws.max_row == 8
    ana = _moodle(wb)["Ana Pérez"]
    assert ana["Email"].value == "ana@x.com"
    assert ana[f"{TP1} - Nota"].value == 8.5
    assert ana[f"{TP1} - Nota"].data_type == "n"
    assert ana[f"{TP1} - Comentario"].value == "Muy bien. Cuidá los nombres."


async def test_c07_el_alumno_sin_mail_queda_marcado(cliente: AsyncClient) -> None:
    ws = (await _libro(cliente))["Estado académico"]
    sin, con = (_celda(ws, a, None, "Email") for a in ("Gina Vega", "Ana Pérez"))
    assert sin.value == "Sin mail"
    assert sin.fill.fgColor.rgb != con.fill.fgColor.rgb


async def test_n01_lo_que_no_tiene_nota_firme_va_vacio_y_el_cero_real_no(
    cliente: AsyncClient,
) -> None:
    notas = _moodle(await _libro(cliente))
    for alumno in ("Carla Ruiz", "Darío Luna", "Elsa Sosa", "Fede Toro", "Gina Vega"):
        for t in TITULOS:
            assert notas[alumno][f"{t} - Nota"].value is None, (alumno, t)
            assert notas[alumno][f"{t} - Comentario"].value is None, (alumno, t)
    assert notas["=2+3"][f"{TP2} - Nota"].value == 0


@pytest.mark.parametrize(
    ("quien", "roles"),
    [
        (ANA, "estudiante"),
        (ANA, "estudiante,docente"),  # asi llega un alumno con Clerk
        (DOCENTE_AJENO, "estudiante,docente"),
    ],
)
async def test_n02_quien_no_es_docente_de_la_comision_recibe_403(
    cliente: AsyncClient, quien: uuid.UUID, roles: str
) -> None:
    r = await _pedir(cliente, quien, roles)
    assert r.status_code == 403, r.status_code
    assert b"ana@x.com" not in r.content
    assert not r.content.startswith(b"PK")


async def test_n03_nada_se_guarda_como_formula(cliente: AsyncClient) -> None:
    wb = await _libro(cliente)
    for ws in wb.worksheets:
        for fila in ws.iter_rows():
            for c in fila:
                assert c.data_type != "f", f"{ws.title}!{c.coordinate} es una formula: {c.value}"
    beto = _moodle(wb)["=2+3"]
    assert beto[f"{TP1} - Comentario"].value == "=SUMA(A1:A9)"
    assert beto[f"{TP2} - Comentario"].value == "-1 por entregar tarde"
