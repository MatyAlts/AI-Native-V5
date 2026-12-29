"""Ninguna ruta de docente del academic-service se abre sin ser docente de la comisión.

El motor, las tres cuentas y los límites están en
`platform_test_utils.acceso_docente`. Con `pytest -s` imprime ruta por ruta.

AL AGREGAR UNA RUTA: sumala a `RUTAS` con su clase, o este test falla.
"""

from __future__ import annotations

import shutil
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import casbin
import pytest
from academic_service.auth import casbin_setup
from academic_service.db import session as db_session
from academic_service.main import app
from academic_service.models.base import Base
from academic_service.seeds.casbin_policies import POLICIES
from academic_service.services import instrumentos_content as instrumentos
from platform_test_utils.acceso_docente import (
    CUENTAS,
    Cerrada,
    Clase,
    Compartida,
    Docente,
    Exenta,
    Pedido,
    Vacia,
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
    "universidad",
    "materia",
    "materia_b",
    "periodo",
    "comision_id",
    "comision_b",
    "tarea_id",
    "version_vieja_id",
    "unidad_sin_abrir",
    "otro_alumno",
    "borrador_id",
    "unidad_id",
    "template_id",
    "template_borrador_id",
    "ejercicio_id",
    "ejercicio_libre",
    "plantilla_id",
    "uc_id",
    "insc_id",
    # HU-120
    "borrador_b",
    "vencida",
    "ejercicio_sin_materia",
    # HU-121
    "alumno_baja",
]


def _respuestas(items: list[dict[str, Any]]) -> dict[str, Any]:
    def valor(item: dict[str, Any]) -> Any:
        if item["type"] == "likert":
            return item.get("scale_min", 1)
        if item["type"] == "multiple_choice":
            return [item["options"][0]]
        return item["options"][0]

    return {i["id"]: valor(i) for i in items}


# Textos que solo debe recibir el staff.
_CASO_TP = "caso-oculto-de-la-tp"
_CASO_BANCO = "caso-oculto-del-banco"
_INTRO = "introduccion-sin-abrir"
_CASO_SIN_MATERIA = "caso-oculto-sin-materia"


def _caso(nombre: str, publico: bool) -> dict[str, Any]:
    return {
        "id": nombre,
        "name": nombre,
        "type": "stdin_stdout",
        "code": "",
        "expected": "1",
        "is_public": publico,
        "weight": 1,
    }


async def _sembrar(archivo: Path, m: dict[str, Any]) -> None:
    motor = motor_sqlite(archivo, uuid_sin_guiones=True)
    async with motor.begin() as conexion:
        await conexion.run_sync(Base.metadata.create_all)

    async def fila(tabla: str, **valores: Any) -> None:
        await insertar(motor, Base.metadata.tables[tabla], tenant_id=m["tenant"], **valores)

    await fila("universidades", id=m["universidad"])
    for materia in ("materia", "materia_b"):
        await fila("materias", id=m[materia], plan_id=uuid.uuid4(), codigo=materia)
    await fila(
        "periodos",
        id=m["periodo"],
        fecha_inicio=date.today() - timedelta(days=30),
        fecha_fin=date.today() + timedelta(days=90),
        estado="abierto",
    )
    for comision, materia in (("comision_id", "materia"), ("comision_b", "materia_b")):
        await fila(
            "comisiones",
            id=m[comision],
            materia_id=m[materia],
            periodo_id=m["periodo"],
            codigo=comision,
        )
    vigencia = date.today() - timedelta(days=30)
    await fila(
        "usuarios_comision",
        id=m["uc_id"],
        comision_id=m["comision_id"],
        user_id=m["docente"],
        rol="titular",
        fecha_desde=vigencia,
    )
    await fila(
        "usuarios_comision",
        comision_id=m["comision_b"],
        user_id=m["ajena"],
        rol="titular",
        fecha_desde=vigencia,
    )
    # HU-120: staff de la materia con la asignación vencida.
    await fila(
        "usuarios_comision",
        comision_id=m["comision_id"],
        user_id=m["vencida"],
        rol="titular",
        fecha_desde=vigencia,
        fecha_hasta=date.today() - timedelta(days=1),
    )
    await fila(
        "inscripciones",
        id=m["insc_id"],
        comision_id=m["comision_id"],
        student_pseudonym=m["alumno"],
        estado="activa",
        fecha_inscripcion=vigencia,
    )
    # HU-121: alumno dado de baja por el staff.
    await fila(
        "inscripciones",
        comision_id=m["comision_id"],
        student_pseudonym=m["alumno_baja"],
        estado="baja",
        fecha_inscripcion=vigencia,
    )
    await fila(
        "inscripciones",
        comision_id=m["comision_id"],
        student_pseudonym=m["otro_alumno"],
        estado="activa",
        fecha_inscripcion=vigencia,
    )
    await fila(
        "unidades",
        id=m["unidad_sin_abrir"],
        comision_id=m["comision_id"],
        nombre="Unidad 3",
        orden=3,
        fecha_apertura=date.today() + timedelta(days=30),
        introduccion_html=_INTRO,
        declaraciones=[],
    )
    await fila(
        "unidades",
        id=m["unidad_id"],
        comision_id=m["comision_id"],
        nombre="Unidad 1",
        orden=1,
        declaraciones=["Se declarar variables"],
    )
    # `version_vieja_id` es el borrador del que salió la publicada.
    for clave, estado, codigo, version, padre in (
        ("version_vieja_id", "draft", "TP1", 1, None),
        ("tarea_id", "published", "TP1", 2, "version_vieja_id"),
        ("borrador_id", "draft", "TP2", 1, None),
    ):
        await fila(
            "tareas_practicas",
            id=m[clave],
            comision_id=m["comision_id"],
            codigo=codigo,
            titulo="Trabajo practico",
            enunciado="consigna",
            estado=estado,
            version=version,
            parent_tarea_id=m[padre] if padre else None,
            language="python",
            test_cases=[_caso("publico", True), _caso(_CASO_TP, False)],
        )
    # Una publicada y un borrador del docente: un borrador ajeno ya da 404.
    for clave, estado, codigo in (
        ("template_id", "published", "T1"),
        ("template_borrador_id", "draft", "T2"),
    ):
        await fila(
            "tareas_practicas_templates",
            id=m[clave],
            materia_id=m["materia"],
            periodo_id=m["periodo"],
            codigo=codigo,
            titulo="Plantilla",
            consigna="consigna",
            estado=estado,
            version=1,
            created_by=m["docente"],
        )
    for clave in ("ejercicio_id", "ejercicio_libre"):
        await fila(
            "ejercicios",
            id=m[clave],
            materia_id=m["materia"],
            titulo="Ejercicio",
            enunciado_md="enunciado",
            unidad_tematica="secuenciales",
            language="python",
            test_cases=[_caso("publico", True), _caso(_CASO_BANCO, False)],
            prerequisitos={"sintacticos": [], "conceptuales": []},
        )
    # HU-120: borrador de la comisión de `ajena` (otra materia).
    await fila(
        "tareas_practicas",
        id=m["borrador_b"],
        comision_id=m["comision_b"],
        codigo="TPB",
        titulo="Trabajo de otra materia",
        enunciado="consigna",
        estado="draft",
        version=1,
        language="python",
        test_cases=[],
    )
    await fila(
        "ejercicios",
        id=m["ejercicio_sin_materia"],
        materia_id=None,
        titulo="Ejercicio sin materia",
        enunciado_md="enunciado",
        unidad_tematica="secuenciales",
        language="python",
        test_cases=[_caso("publico", True), _caso(_CASO_SIN_MATERIA, False)],
        prerequisitos={"sintacticos": [], "conceptuales": []},
    )
    for tarea in ("borrador_id", "tarea_id"):
        await fila(
            "tp_ejercicios",
            tarea_practica_id=m[tarea],
            ejercicio_id=m["ejercicio_id"],
            orden=1,
        )
    await fila(
        "plantillas_campus",
        id=m["plantilla_id"],
        materia_id=m["materia"],
        nombre="Campus",
        contenido={"version": "campus_v1", "bienvenida_html": None, "unidades": []},
    )
    await motor.dispose()


@pytest.fixture
def mundo_nuevo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    enforcer = casbin.Enforcer(str(Path(casbin_setup.__file__).parent / "casbin_model.conf"))
    for politica in POLICIES:
        enforcer.add_policy(*politica)
    monkeypatch.setattr(casbin_setup, "get_enforcer", lambda: enforcer)

    m: dict[str, Any] = {clave: uuid.uuid4() for clave in IDS}
    m["entidad"] = "tareas_practicas"
    m["secretos"] = []  # ninguna ruta de este servicio es `Filtrada`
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


def _json(cuerpo: Any, **kwargs: Any) -> Pedido:
    return Pedido(json=cuerpo, **kwargs)


def _q(**query: Any) -> Pedido:
    return Pedido(query=query)


_BORRADOR = Pedido(ids={"tarea_id": "borrador_id"})
_SUPERVISION = Cerrada("el seed solo da el permiso a superadmin y docente_admin")
_CATALOGO = Exenta("catalogo del tenant: lo lee cualquier cuenta")
_PROPIO = Exenta("solo lee o escribe lo del que llama")
_INSTRUMENTO_ME = Exenta("el alumno lee sus propias respuestas")


def _instrumento(version: str, respuestas: dict[str, Any]) -> Compartida:
    return Compartida(
        _json(
            {
                "comision_id": "$comision_id",
                "student_pseudonym": "$alumno",
                "instrument_version": version,
                "responses": respuestas,
            }
        )
    )


def _estructura(prefijo: str, parametro: str) -> dict[str, Clase]:
    return {
        f"POST {prefijo}": _SUPERVISION,
        f"GET {prefijo}": _CATALOGO,
        f"GET {prefijo}/{{{parametro}}}": _CATALOGO,
        f"PATCH {prefijo}/{{{parametro}}}": _SUPERVISION,
        f"DELETE {prefijo}/{{{parametro}}}": _SUPERVISION,
    }


_DEL_BORRADOR = {"template_id": "template_borrador_id"}
_PAR = "/api/v1/tareas-practicas/{tarea_id}/ejercicios/{ejercicio_id}"
_BULK_CSV = "comision_id,codigo,titulo,enunciado\n$comision_id,TP9,Trabajo nuevo,consigna\n"

RUTAS: dict[str, Clase] = {
    "GET /": Exenta("publica"),
    "GET /health": Exenta("publica"),
    "GET /health/live": Exenta("publica"),
    "GET /health/ready": Exenta("publica"),
    "GET /api/v1/interno/staff-vigente": Exenta("solo con token de servicio"),
    # ── Estructura académica ──────────────────────────────────────────
    **_estructura("/api/v1/universidades", "universidad_id"),
    "GET /api/v1/universidades/mine": _PROPIO,
    **_estructura("/api/v1/facultades", "facultad_id"),
    **_estructura("/api/v1/carreras", "carrera_id"),
    **_estructura("/api/v1/planes", "plan_id"),
    **_estructura("/api/v1/materias", "materia_id"),
    "GET /api/v1/materias/mias": _PROPIO,
    "POST /api/v1/periodos": _SUPERVISION,
    "GET /api/v1/periodos": _CATALOGO,
    "PATCH /api/v1/periodos/{periodo_id}": _SUPERVISION,
    "DELETE /api/v1/periodos/{periodo_id}": _SUPERVISION,
    # ── Comisiones ────────────────────────────────────────────────────
    "POST /api/v1/comisiones": _SUPERVISION,
    "GET /api/v1/comisiones": Vacia(),
    "GET /api/v1/comisiones/mis": _PROPIO,
    "POST /api/v1/comisiones/join": Exenta("inscribe al que llama con el codigo"),
    # HU-121: la comisión la leen su staff y sus alumnos inscriptos.
    "GET /api/v1/comisiones/{comision_id}": Compartida(),
    "GET /api/v1/comisiones/{comision_id}/config-hashes": Compartida(),
    "PATCH /api/v1/comisiones/{comision_id}": _SUPERVISION,
    "DELETE /api/v1/comisiones/{comision_id}": _SUPERVISION,
    "GET /api/v1/comisiones/{comision_id}/bienvenida": Compartida(),
    "PUT /api/v1/comisiones/{comision_id}/bienvenida": Docente(_json({"html": "<p>x</p>"})),
    "POST /api/v1/comisiones/{comision_id}/invite-code/rotate": Docente(),
    "GET /api/v1/comisiones/{comision_id}/docentes": _SUPERVISION,
    "POST /api/v1/comisiones/{comision_id}/docentes": _SUPERVISION,
    "DELETE /api/v1/comisiones/{comision_id}/docentes/{uc_id}": _SUPERVISION,
    "DELETE /api/v1/comisiones/{comision_id}/inscripcion": _PROPIO,
    "GET /api/v1/comisiones/{comision_id}/inscripciones": Compartida(solo_staff="$otro_alumno"),
    "POST /api/v1/comisiones/{comision_id}/inscripciones": _SUPERVISION,
    "DELETE /api/v1/comisiones/{comision_id}/inscripciones/{insc_id}": _SUPERVISION,
    "GET /api/v1/comisiones/{comision_id}/students/profiles": Docente(),
    "POST /api/v1/users/me/profile": _PROPIO,
    # ── Tareas prácticas ──────────────────────────────────────────────
    "GET /api/v1/tareas-practicas": Compartida(
        _q(comision_id="$comision_id"), solo_staff="$borrador_id"
    ),
    "GET /api/v1/tareas-practicas/{tarea_id}": Compartida(solo_staff=_CASO_TP),
    "GET /api/v1/tareas-practicas/{tarea_id}/test-cases": Compartida(),
    "GET /api/v1/tareas-practicas/{tarea_id}/ejercicios": Compartida(solo_staff=_CASO_BANCO),
    "GET /api/v1/tareas-practicas/{tarea_id}/versions": Compartida(solo_staff="$version_vieja_id"),
    "POST /api/v1/tareas-practicas": Docente(
        _json(
            {
                "comision_id": "$comision_id",
                "codigo": "TP9",
                "titulo": "Trabajo nuevo",
                "enunciado": "consigna",
            }
        )
    ),
    "PATCH /api/v1/tareas-practicas/{tarea_id}": Docente(
        _json({"titulo": "Otro"}, ids={"tarea_id": "borrador_id"})
    ),
    "DELETE /api/v1/tareas-practicas/{tarea_id}": Docente(_BORRADOR),
    "POST /api/v1/tareas-practicas/{tarea_id}/publish": Docente(_BORRADOR),
    "POST /api/v1/tareas-practicas/{tarea_id}/archive": Docente(),
    "POST /api/v1/tareas-practicas/{tarea_id}/new-version": Docente(_json({"patch": {}})),
    "POST /api/v1/tareas-practicas/{tarea_id}/ejercicios": Docente(
        _json(
            {"ejercicio_id": "$ejercicio_libre", "orden": 2, "peso_en_tp": 0.5},
            ids={"tarea_id": "borrador_id"},
        )
    ),
    f"PATCH {_PAR}": Docente(_json({"orden": 3}, ids={"tarea_id": "borrador_id"})),
    f"DELETE {_PAR}": Docente(_BORRADOR),
    "POST /api/v1/tareas-practicas/generate": Docente(
        _json({"materia_id": "$materia", "descripcion_nl": "un trabajo sobre variables"}),
        docente_admite=(502, 503),
    ),
    # ── Templates de TP ───────────────────────────────────────────────
    # HU-121: las plantillas de TP las lee el staff vigente de su materia. Sin
    # `materia_id` el listado se filtra: lo prueba `test_hu121_c03_...`.
    "GET /api/v1/tareas-practicas-templates": Docente(_q(materia_id="$materia")),
    "GET /api/v1/tareas-practicas-templates/{template_id}": Docente(),
    "GET /api/v1/tareas-practicas-templates/{template_id}/instances": Docente(),
    "GET /api/v1/tareas-practicas-templates/{template_id}/prompt": Docente(),
    "GET /api/v1/tareas-practicas-templates/{template_id}/versions": Docente(),
    "POST /api/v1/tareas-practicas-templates": Docente(
        _json(
            {
                "materia_id": "$materia",
                "periodo_id": "$periodo",
                "codigo": "T9",
                "titulo": "Nueva",
                "consigna": "consigna",
            }
        )
    ),
    "PATCH /api/v1/tareas-practicas-templates/{template_id}": Docente(
        _json({"titulo": "Otro"}, ids=_DEL_BORRADOR), deniega=404
    ),
    "DELETE /api/v1/tareas-practicas-templates/{template_id}": Docente(),
    "POST /api/v1/tareas-practicas-templates/{template_id}/publish": Docente(
        Pedido(ids=_DEL_BORRADOR), deniega=404
    ),
    "POST /api/v1/tareas-practicas-templates/{template_id}/archive": Docente(),
    "POST /api/v1/tareas-practicas-templates/{template_id}/new-version": Docente(
        _json({"patch": {}})
    ),
    # ── Banco de ejercicios ───────────────────────────────────────────
    # HU-120: el banco de una materia es de su staff vigente. Sin `materia_id`
    # el listado se filtra: lo prueba `test_hu120_c02_...`.
    "GET /api/v1/ejercicios": Docente(_q(materia_id="$materia")),
    "GET /api/v1/ejercicios/{ejercicio_id}": Docente(),
    "POST /api/v1/ejercicios": Docente(
        _json(
            {
                "materia_id": "$materia",
                "titulo": "Nuevo",
                "enunciado_md": "enunciado",
                "unidad_tematica": "secuenciales",
            }
        )
    ),
    "PATCH /api/v1/ejercicios/{ejercicio_id}": Docente(_json({"titulo": "Otro"})),
    "DELETE /api/v1/ejercicios/{ejercicio_id}": Docente(
        Pedido(ids={"ejercicio_id": "ejercicio_libre"})
    ),
    "POST /api/v1/ejercicios/generate": Docente(
        _json(
            {
                "materia_id": "$materia",
                "descripcion_nl": "un ejercicio sobre variables",
                "unidad_tematica": "secuenciales",
            }
        ),
        docente_admite=(502, 503),
    ),
    # ── Unidades y campus ─────────────────────────────────────────────
    "GET /api/v1/unidades": Compartida(_q(comision_id="$comision_id"), solo_staff=_INTRO),
    "GET /api/v1/unidades/{unidad_id}": Compartida(
        Pedido(ids={"unidad_id": "unidad_sin_abrir"}), solo_staff=_INTRO
    ),
    "GET /api/v1/unidades/{unidad_id}/declaracion": Compartida(),
    "POST /api/v1/unidades/{unidad_id}/declaracion": Compartida(
        _json({"marcadas": ["Se declarar variables"]})
    ),
    "GET /api/v1/unidades/{unidad_id}/declaraciones": Docente(),
    "POST /api/v1/unidades": Docente(
        _json({"comision_id": "$comision_id", "nombre": "Unidad 2", "orden": 2})
    ),
    "POST /api/v1/unidades/reorder": Docente(
        Pedido(
            query={"comision_id": "$comision_id"},
            json={"items": [{"id": "$unidad_id", "orden": 5}]},
        )
    ),
    "PATCH /api/v1/unidades/{unidad_id}": Docente(_json({"nombre": "Otra"})),
    "DELETE /api/v1/unidades/{unidad_id}": Docente(),
    "GET /api/v1/plantillas-campus": Docente(_q(comision_id="$comision_id")),
    "POST /api/v1/plantillas-campus": Docente(
        _json({"comision_id": "$comision_id", "nombre": "Copia"})
    ),
    "POST /api/v1/plantillas-campus/{plantilla_id}/aplicar": Docente(
        _json({"comision_id": "$comision_id"})
    ),
    # La única entidad que el seed le abre al rol `docente`.
    "POST /api/v1/bulk/{entity}": Docente(
        Pedido(cuerpo=_BULK_CSV, archivo="tps.csv", ids={"entity": "entidad"})
    ),
    # ── Instrumentos ──────────────────────────────────────────────────
    "GET /api/v1/instrumentos/cuestionario-ia/catalogo": _CATALOGO,
    "GET /api/v1/instrumentos/pretest-autoeficacia/catalogo": _CATALOGO,
    "GET /api/v1/instrumentos/transferencia/catalogo": _CATALOGO,
    "GET /api/v1/instrumentos/cuestionario-ia/me": _INSTRUMENTO_ME,
    "GET /api/v1/instrumentos/pretest-autoeficacia/me": _INSTRUMENTO_ME,
    "GET /api/v1/instrumentos/transferencia/me": _INSTRUMENTO_ME,
    "GET /api/v1/instrumentos/cuestionario-ia/{comision_id}/summary": Docente(),
    "GET /api/v1/instrumentos/pretest-autoeficacia/{comision_id}/summary": Docente(),
    "GET /api/v1/instrumentos/transferencia/{comision_id}/summary": Docente(),
    "POST /api/v1/instrumentos/cuestionario-ia": _instrumento(
        instrumentos.CUESTIONARIO_IA_VERSION, _respuestas(instrumentos.CUESTIONARIO_IA_ITEMS)
    ),
    "POST /api/v1/instrumentos/pretest-autoeficacia": _instrumento(
        instrumentos.PRETEST_AUTOEFICACIA_VERSION,
        _respuestas(instrumentos.PRETEST_AUTOEFICACIA_ITEMS),
    ),
    "POST /api/v1/instrumentos/transferencia": Compartida(
        _json(
            {
                "comision_id": "$comision_id",
                "student_pseudonym": "$alumno",
                "instrument_version": instrumentos.TEST_TRANSFERENCIA_VERSION,
                "group_assignment": "experimental",
                "test_id": "transfer-01",
                "time_taken_seconds": 1,
                "response_detail": {},
            }
        )
    ),
}


async def test_ninguna_ruta_de_docente_se_abre_sin_ser_de_la_comision(mundo_nuevo) -> None:
    informe, fallas = await recorrer(app, RUTAS, mundo_nuevo)

    print("\n".join(informe))
    assert fallas == [], "\n" + "\n".join(fallas)


async def test_los_casos_ocultos_de_una_tp_los_pide_solo_el_staff(mundo_nuevo) -> None:
    ruta = "GET /api/v1/tareas-practicas/{tarea_id}/test-cases"
    pedido = _q(include_hidden="true")
    codigos, cuerpos = {}, {}
    for cuenta in CUENTAS:
        respuesta = await pedir(app, ruta, pedido, await mundo_nuevo(), cuenta)
        codigos[cuenta], cuerpos[cuenta] = respuesta.status_code, respuesta.text

    assert codigos == {"ajena": 403, "alumno": 403, "docente": 200}
    assert _CASO_TP in cuerpos["docente"]


# ── HU-120 · El banco de ejercicios se lee por materia ────────────────


async def _pedir_con_roles(m: dict[str, Any], ruta: str, user_id: Any, roles: str) -> Any:
    import httpx

    metodo, path = ruta.split(" ", 1)
    headers = {
        "X-User-Id": str(user_id),
        "X-Tenant-Id": str(m["tenant"]),
        "X-User-Email": "servicio@example.test",
        "X-User-Roles": roles,
    }
    transporte = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transporte, base_url="http://test") as cliente:
        return await cliente.request(metodo, path, headers=headers)


async def _por_cuenta(mundo_nuevo, ruta: str, pedido: Pedido | None = None) -> dict[str, Any]:
    respuestas = {}
    for cuenta in (*CUENTAS, "vencida"):
        respuestas[cuenta] = await pedir(app, ruta, pedido or Pedido(), await mundo_nuevo(), cuenta)
    return respuestas


async def test_hu120_c01_el_ejercicio_completo_es_del_staff_vigente_de_su_materia(
    mundo_nuevo,
) -> None:
    r = await _por_cuenta(mundo_nuevo, "GET /api/v1/ejercicios/{ejercicio_id}")

    codigos = {c: x.status_code for c, x in r.items()}
    assert codigos == {"ajena": 403, "alumno": 403, "docente": 200, "vencida": 403}
    assert _CASO_BANCO in r["docente"].text
    for cuenta in ("ajena", "alumno", "vencida"):  # N05: el rechazo no trae el ejercicio
        assert "enunciado" not in r[cuenta].text and _CASO_BANCO not in r[cuenta].text


async def test_hu120_c02_el_listado_sin_materia_trae_solo_lo_de_quien_pide(mundo_nuevo) -> None:
    r = await _por_cuenta(mundo_nuevo, "GET /api/v1/ejercicios")
    m = await mundo_nuevo()
    de_la_materia = [str(m["ejercicio_id"]), str(m["ejercicio_libre"])]

    assert r["alumno"].status_code == 403
    assert r["vencida"].status_code == 403
    assert r["ajena"].status_code == 200
    assert not any(i in r["ajena"].text for i in de_la_materia)
    assert _CASO_BANCO not in r["ajena"].text
    assert r["docente"].status_code == 200
    assert all(i in r["docente"].text for i in de_la_materia)
    assert _CASO_BANCO in r["docente"].text


async def test_hu120_c03_n01_no_se_lava_un_ejercicio_por_un_tp_de_otra_materia(
    mundo_nuevo,
) -> None:
    m = await mundo_nuevo()
    asociar = await pedir(
        app,
        "POST /api/v1/tareas-practicas/{tarea_id}/ejercicios",
        Pedido(
            json={"ejercicio_id": "$ejercicio_libre", "orden": 1, "peso_en_tp": 1},
            ids={"tarea_id": "borrador_b"},
        ),
        m,
        "ajena",
    )
    leer = await pedir(
        app,
        "GET /api/v1/tareas-practicas/{tarea_id}/ejercicios",
        Pedido(ids={"tarea_id": "borrador_b"}),
        m,
        "ajena",
    )

    assert asociar.status_code in (403, 422), asociar.text
    assert leer.status_code == 200
    assert _CASO_BANCO not in leer.text


async def test_hu120_c04_n04_el_tutor_la_ejecucion_y_la_supervision_ven_todo(
    mundo_nuevo,
) -> None:
    m = await mundo_nuevo()
    for roles in ("tutor_service", "execution_service", "superadmin", "docente_admin"):
        r = await _pedir_con_roles(
            m, f"GET /api/v1/ejercicios/{m['ejercicio_id']}", uuid.uuid4(), roles
        )
        assert r.status_code == 200, (roles, r.text)
        assert _CASO_BANCO in r.text, roles


async def test_hu120_c05_sin_materia_lo_ve_completo_cualquier_staff_vigente(mundo_nuevo) -> None:
    r = await _por_cuenta(
        mundo_nuevo,
        "GET /api/v1/ejercicios/{ejercicio_id}",
        Pedido(ids={"ejercicio_id": "ejercicio_sin_materia"}),
    )

    codigos = {c: x.status_code for c, x in r.items()}
    assert codigos == {"ajena": 200, "alumno": 403, "docente": 200, "vencida": 403}
    assert _CASO_SIN_MATERIA in r["ajena"].text
    assert _CASO_SIN_MATERIA in r["docente"].text


# ── HU-121 · Comisión y plantillas de TP se leen con membresía ────────


async def test_hu121_c02_n01_el_tutor_sigue_leyendo_la_comision(mundo_nuevo) -> None:
    m = await mundo_nuevo()
    r = await _pedir_con_roles(
        m, f"GET /api/v1/comisiones/{m['comision_id']}", uuid.uuid4(), "tutor_service"
    )

    assert r.status_code == 200, r.text
    assert r.json()["tenant_id"] == str(m["tenant"])


async def test_hu121_n03_el_alumno_dado_de_baja_no_lee_la_comision(mundo_nuevo) -> None:
    for ruta in (
        "GET /api/v1/comisiones/{comision_id}",
        "GET /api/v1/comisiones/{comision_id}/config-hashes",
    ):
        r = await pedir(app, ruta, Pedido(), await mundo_nuevo(), "alumno_baja")
        assert r.status_code == 403, (ruta, r.status_code)


async def test_hu121_c03_el_listado_de_plantillas_sin_materia_trae_solo_lo_propio(
    mundo_nuevo,
) -> None:
    ruta = "GET /api/v1/tareas-practicas-templates"
    r = {c: await pedir(app, ruta, Pedido(), await mundo_nuevo(), c) for c in CUENTAS}
    m = await mundo_nuevo()

    assert r["alumno"].status_code == 403
    assert r["ajena"].status_code == 200
    assert str(m["template_id"]) not in r["ajena"].text
    assert r["docente"].status_code == 200
    assert str(m["template_id"]) in r["docente"].text
