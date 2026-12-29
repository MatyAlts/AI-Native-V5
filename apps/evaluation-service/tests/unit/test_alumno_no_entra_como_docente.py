"""Ninguna ruta de docente del evaluation-service se abre sin ser docente de la comisión.

El motor, las tres cuentas y los límites están en
`platform_test_utils.acceso_docente`. Con `pytest -s` imprime ruta por ruta.

Las entregas sembradas son de OTROS alumnos, así que la cuenta `alumno` prueba
«un compañero de la comisión». Varias rutas niegan con 404 y no con 403, a
propósito: un 403 confirmaría que la entrega existe.

Las tablas académicas salen de los modelos del academic-service (es la misma
base). AL AGREGAR UNA RUTA: sumala a `RUTAS` con su clase, o este test falla.
"""

from __future__ import annotations

import shutil
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from academic_service.models.base import Base as BaseAcademica
from evaluation_service.config import settings
from evaluation_service.db import session as db_session
from evaluation_service.main import app
from evaluation_service.models.base import Base
from evaluation_service.routes import correccion_ia as rutas_correccion
from platform_test_utils.acceso_docente import (
    CUENTAS,
    Cerrada,
    Clase,
    Compartida,
    Docente,
    Exenta,
    Filtrada,
    Pedido,
    insertar,
    motor_sqlite,
    pedir,
    recorrer,
)
from sqlalchemy.ext.asyncio import async_sessionmaker

IDS = [
    "tenant",
    "ajena",
    "alumno",
    "docente",
    "comision_id",
    "comision_b",
    "tarea_id",
    "tarea_suelta",
    "ejercicio_id",
    "entrega_id",
    "borrador_id",
    "calificada_id",
    "correccion_id",
    "pedido_id",
    # HU-122: borrador del propio `alumno`.
    "borrador_propio",
]


async def _sembrar(archivo: Path, m: dict[str, Any]) -> None:
    motor = motor_sqlite(archivo, uuid_sin_guiones=True)
    async with motor.begin() as conexion:
        await conexion.run_sync(BaseAcademica.metadata.create_all)
        await conexion.run_sync(Base.metadata.create_all)

    async def fila(tabla: str, **valores: Any) -> None:
        metadata = Base.metadata if tabla in Base.metadata.tables else BaseAcademica.metadata
        await insertar(motor, metadata.tables[tabla], tenant_id=m["tenant"], **valores)

    vigencia = date.today() - timedelta(days=30)
    for comision, docente in (("comision_id", "docente"), ("comision_b", "ajena")):
        await fila("comisiones", id=m[comision], materia_id=uuid.uuid4(), codigo=comision)
        await fila(
            "usuarios_comision",
            comision_id=m[comision],
            user_id=m[docente],
            rol="titular",
            fecha_desde=vigencia,
        )
    await fila(
        "inscripciones",
        comision_id=m["comision_id"],
        student_pseudonym=m["alumno"],
        estado="activa",
        fecha_inscripcion=vigencia,
    )
    for clave in ("tarea_id", "tarea_suelta"):
        await fila(
            "tareas_practicas",
            id=m[clave],
            comision_id=m["comision_id"],
            codigo=clave,
            titulo="Trabajo practico",
            enunciado="consigna",
            estado="published",
            version=1,
            language="python",
            test_cases=[],
        )
    await fila(
        "ejercicios",
        id=m["ejercicio_id"],
        materia_id=uuid.uuid4(),
        titulo="Ejercicio",
        enunciado_md="enunciado",
        unidad_tematica="secuenciales",
        language="python",
        test_cases=[],
        rubrica={"criterios": [{"nombre": "Funciona", "puntaje_max": 10}]},
    )
    await fila(
        "tp_ejercicios", tarea_practica_id=m["tarea_id"], ejercicio_id=m["ejercicio_id"], orden=1
    )
    for clave, tarea, estado in (
        ("entrega_id", "tarea_id", "submitted"),
        ("borrador_id", "tarea_suelta", "draft"),
        ("calificada_id", "tarea_id", "graded"),
    ):
        await fila(
            "entregas",
            id=m[clave],
            tarea_practica_id=m[tarea],
            student_pseudonym=uuid.uuid4(),
            comision_id=m["comision_id"],
            estado=estado,
            ejercicio_estados=[],
        )
    await fila(
        "entregas",
        id=m["borrador_propio"],
        tarea_practica_id=m["tarea_suelta"],
        student_pseudonym=m["alumno"],
        comision_id=m["comision_id"],
        estado="draft",
        ejercicio_estados=[],
    )
    await fila(
        "entrega_artefactos",
        entrega_id=m["entrega_id"],
        orden=1,
        ejercicio_id=m["ejercicio_id"],
        codigo="print(1)",
        language="python",
        sha256="0" * 64,
    )
    await fila(
        "calificaciones",
        entrega_id=m["calificada_id"],
        graded_by=m["docente"],
        nota_final=7,
        detalle_criterios=[],
        version=1,
    )
    await fila(
        "correcciones_ia",
        id=m["correccion_id"],
        entrega_id=m["entrega_id"],
        orden=1,
        disparado_por=m["docente"],
        rubrica_id="r",
        artefacto_sha256="0" * 64,
        estado="done",
        nota_100=80,
        desglose=[],
        tests_snapshot={},
        pdf_storage_key="pdf/devolucion.pdf",
    )
    await fila(
        "pedidos_ayuda",
        id=m["pedido_id"],
        comision_id=m["comision_id"],
        student_pseudonym=uuid.uuid4(),
        tarea_practica_id=m["tarea_id"],
        categoria="error_plataforma",
        estado="pendiente",
        contexto={},
    )
    await motor.dispose()


class _StoragePdf:
    """El bucket de PDFs: la membresía se decide antes de llegar acá."""

    async def get(self, clave: str) -> bytes:
        return b"%PDF-1.4"


@pytest.fixture
def mundo_nuevo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # Los kill switches prendidos: apagados responden 503 antes de mirar quién es.
    monkeypatch.setattr(settings, "activeia_enabled", True)
    monkeypatch.setattr(settings, "correccion_motor", "nativa")
    monkeypatch.setattr(rutas_correccion, "get_storage_pdf", _StoragePdf)

    m: dict[str, Any] = {clave: uuid.uuid4() for clave in IDS}
    m["orden"] = 1
    m["secretos"] = [
        s for c in ("entrega_id", "tarea_id", "calificada_id") for s in (m[c], m[c].hex)
    ]
    plantilla_db = tmp_path / "plantilla.db"

    async def nuevo() -> dict[str, Any]:
        if not plantilla_db.exists():
            await _sembrar(plantilla_db, m)
        copia = tmp_path / f"{uuid.uuid4().hex}.db"
        shutil.copy(plantilla_db, copia)
        motor = motor_sqlite(copia, uuid_sin_guiones=True)
        monkeypatch.setattr(db_session, "_engine", motor)
        monkeypatch.setattr(
            db_session, "_session_factory", async_sessionmaker(motor, expire_on_commit=False)
        )
        return m

    return nuevo


def _docente(json: Any = None, *, entrega: str | None = None, **kwargs: Any) -> Docente:
    ids = {"entrega_id": entrega} if entrega else {}
    return Docente(Pedido(json=json, ids=ids), deniega=404, **kwargs)


_PROPIO = Exenta("solo lee o escribe lo del que llama")
_BASE = "/api/v1/entregas/{entrega_id}"
_TP = "/api/v1/activeia/tp/{tarea_practica_id}"
_DE_LA_TP = Pedido(ids={"tarea_practica_id": "tarea_id"})
_MARCAR = "PATCH /api/v1/entregas/{entrega_id}/ejercicio/{orden}"
_SUBMIT = Pedido(json={"artefactos": []}, ids={"entrega_id": "borrador_id"})
_MARCADO = Pedido(json={"completado": True}, ids={"entrega_id": "borrador_id"})


def _solo_el_dueno(pedido: Pedido) -> Cerrada:
    return Cerrada("solo el dueño entrega o marca su borrador", pedido, deniega=(403, 404))


RUTAS: dict[str, Clase] = {
    "GET /": Exenta("publica"),
    "GET /health": Exenta("publica"),
    "GET /health/live": Exenta("publica"),
    "GET /health/ready": Exenta("publica"),
    # ── Entregas ──────────────────────────────────────────────────────
    "POST /api/v1/entregas": Compartida(
        Pedido(json={"tarea_practica_id": "$tarea_id", "comision_id": "$comision_id"})
    ),
    "GET /api/v1/entregas": Filtrada(),
    "GET /api/v1/entregas/conteos": Filtrada(marca='"submitted":1'),
    "GET /api/v1/entregas/declaracion-pendiente": _PROPIO,
    "GET /api/v1/entregas/estado-academico.xlsx": Docente(
        Pedido(query={"comision_id": "$comision_id"})
    ),
    f"GET {_BASE}": _docente(),
    f"GET {_BASE}/artefacto": _docente(),
    f"GET {_BASE}/calificacion": _docente(entrega="calificada_id"),
    # HU-122: el borrador lo entrega y lo marca solo su dueño. Lo prueba
    # también `test_hu122_*`.
    f"POST {_BASE}/submit": _solo_el_dueno(_SUBMIT),
    _MARCAR: _solo_el_dueno(_MARCADO),
    f"POST {_BASE}/calificar": _docente({"nota_final": 8}),
    f"PATCH {_BASE}/calificacion": _docente({"nota_final": 8}, entrega="calificada_id"),
    f"POST {_BASE}/return": _docente(entrega="calificada_id"),
    # ── Corrección con IA ─────────────────────────────────────────────
    f"POST {_BASE}/correccion-ia": _docente({"ejercicio_orden": 1}),
    f"GET {_BASE}/correccion-ia": _docente(),
    "GET /api/v1/entregas/{entrega_id}/correccion-ia/{correccion_id}": _docente(),
    "GET /api/v1/entregas/{entrega_id}/correccion-ia/{correccion_id}/pdf": _docente(),
    # 502: pasado el control no hay governance-service a quien pedirle el prompt.
    f"POST {_BASE}/devolucion-propuesta": _docente({}, docente_admite=(502,)),
    # ── Presencia de quién está corrigiendo ───────────────────────────
    f"PUT {_BASE}/presencia": _docente(),
    f"DELETE {_BASE}/presencia": Exenta("borra solo la fila propia y responde siempre 204"),
    # ── Active-IA ─────────────────────────────────────────────────────
    "POST /api/v1/activeia/credenciales": _PROPIO,
    "GET /api/v1/activeia/credenciales": _PROPIO,
    "DELETE /api/v1/activeia/credenciales": _PROPIO,
    f"GET {_TP}/sincronizacion": Docente(_DE_LA_TP, deniega=404),
    f"POST {_TP}/sincronizar": Docente(_DE_LA_TP, deniega=404, docente_admite=(502, 503)),
    # ── Pedidos de ayuda ──────────────────────────────────────────────
    "POST /api/v1/pedidos-ayuda": Exenta("lo crea el alumno inscripto"),
    "GET /api/v1/pedidos-ayuda/mios": _PROPIO,
    "GET /api/v1/pedidos-ayuda": Docente(
        Pedido(query={"comision_id": "$comision_id"}), deniega=404
    ),
    "PATCH /api/v1/pedidos-ayuda/{pedido_id}/resolver": Docente(deniega=404),
}


async def test_ninguna_ruta_de_docente_se_abre_sin_ser_de_la_comision(mundo_nuevo) -> None:
    informe, fallas = await recorrer(app, RUTAS, mundo_nuevo)

    print("\n".join(informe))
    assert fallas == [], "\n" + "\n".join(fallas)


# ── HU-122 · Nadie entrega ni marca el borrador de otro ───────────────

_PROPIO = {"entrega_id": "borrador_propio"}


async def test_hu122_c01_el_dueno_entrega_y_marca_su_borrador(mundo_nuevo) -> None:
    marcar = await pedir(
        app, _MARCAR, Pedido(json={"completado": True}, ids=_PROPIO), await mundo_nuevo(), "alumno"
    )
    entregar = await pedir(
        app,
        f"POST {_BASE}/submit",
        Pedido(json={"artefactos": []}, ids=_PROPIO),
        await mundo_nuevo(),
        "alumno",
    )

    assert 200 <= marcar.status_code < 300, marcar.text
    assert 200 <= entregar.status_code < 300, entregar.text


async def test_hu122_n01_un_intento_rechazado_no_cambia_el_borrador(mundo_nuevo) -> None:
    m = await mundo_nuevo()
    marcar = await pedir(app, _MARCAR, _MARCADO, m, "docente")
    entregar = await pedir(app, f"POST {_BASE}/submit", _SUBMIT, m, "docente")
    leida = await pedir(
        app, f"GET {_BASE}", Pedido(ids={"entrega_id": "borrador_id"}), m, "docente"
    )

    assert marcar.status_code in (403, 404)
    assert entregar.status_code in (403, 404)
    assert leida.status_code == 200
    assert leida.json()["estado"] == "draft"
    assert leida.json()["ejercicio_estados"] == []


async def test_hu122_n02_la_supervision_tampoco(mundo_nuevo) -> None:
    import httpx

    m = await mundo_nuevo()
    headers = {
        "X-User-Id": str(uuid.uuid4()),
        "X-Tenant-Id": str(m["tenant"]),
        "X-User-Email": "admin@example.test",
        "X-User-Roles": "superadmin,docente_admin,docente,estudiante",
    }
    transporte = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transporte, base_url="http://test") as cliente:
        base = f"/api/v1/entregas/{m['borrador_id']}"
        marcar = await cliente.patch(
            f"{base}/ejercicio/1", json={"completado": True}, headers=headers
        )
        entregar = await cliente.post(f"{base}/submit", json={"artefactos": []}, headers=headers)

    assert marcar.status_code in (403, 404), marcar.text
    assert entregar.status_code in (403, 404), entregar.text
    assert CUENTAS  # las tres cuentas de la suite también quedan afuera (tabla RUTAS)
