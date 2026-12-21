"""Toda ruta de escritura del academic-service declara qué control la protege.

Con Clerk toda cuenta trae `estudiante,docente`: el rol no separa a nadie. Este
test recorre las rutas POST, PUT, PATCH y DELETE de la app y falla si aparece
una que no esté en `RUTAS`, o si el control declarado dejó de estar en el
código. El motor y sus límites están en `platform_test_utils.rutas_mutantes`.

AL AGREGAR UNA RUTA DE ESCRITURA: sumala a `RUTAS` con el control que la
protege. Si todavía no tiene uno, no la declares `Pendiente` por comodidad:
`Pendiente` es para rutas que ya existían y tienen un arreglo planificado.

Las categorías de este servicio:
- `Membresia`: el service llama a `assert_comision_member` (staff de la
  comisión), `assert_staff_de_materia` (staff de alguna comisión de la
  materia) o `assert_comision_access` (staff o alumno inscripto).
- `SupervisionCasbin`: el seed da ese permiso solo a `superadmin` y
  `docente_admin`. Si alguien se lo da a `docente`, este test falla.
- `Propio`: la ruta solo escribe filas del que llama.
"""

from __future__ import annotations

import inspect

from academic_service.main import app
from academic_service.routes.bulk import _RESOURCE_BY_ENTITY
from academic_service.seeds.casbin_policies import POLICIES
from academic_service.services import bulk_import
from academic_service.services.tarea_practica_service import TareaPracticaService
from platform_test_utils.rutas_mutantes import (
    ROLES_DE_SUPERVISION,
    Control,
    Especial,
    Membresia,
    Pendiente,
    Propio,
    Reglas,
    SupervisionCasbin,
    errores_de_arquitectura,
    nombres_llamados,
    roles_con_permiso,
)

_S = "academic_service.services."
_TP = _S + "tarea_practica_service:TareaPracticaService."
_TP_EJ = _S + "tp_ejercicio_service:TpEjercicioService."
_EJ = _S + "ejercicio_service:EjercicioService."
_TPL = _S + "tarea_practica_template_service:TareaPracticaTemplateService."
_UNI = _S + "unidad_service:UnidadService."
_COM = _S + "comision_service:ComisionService."
_PLA = _S + "plantilla_campus_service:PlantillaCampusService."


def _de_comision(en: str) -> Membresia:
    return Membresia("assert_comision_member", en=en)


def _de_materia(en: str) -> Membresia:
    return Membresia("assert_staff_de_materia", en=en)


def _composicion(metodo: str) -> Membresia:
    """Altas, cambios y bajas de ejercicios de una TP pasan por `_assert_tp_draft`."""
    return Membresia(
        "assert_comision_member", en=_TP_EJ + "_assert_tp_draft", via=(_TP_EJ + metodo,)
    )


def _template(metodo: str) -> Membresia:
    """Las escrituras sobre un template existente pasan por `_get_para_escribir`."""
    return Membresia(
        "assert_staff_de_materia", en=_TPL + "_get_para_escribir", via=(_TPL + metodo,)
    )


def _crud_de_supervision(prefijo: str, recurso: str, parametro: str) -> dict[str, Control]:
    return {
        f"POST {prefijo}": SupervisionCasbin(recurso, "create"),
        f"PATCH {prefijo}/{{{parametro}}}": SupervisionCasbin(recurso, "update"),
        f"DELETE {prefijo}/{{{parametro}}}": SupervisionCasbin(recurso, "delete"),
    }


_ACCESO_DE_ALUMNO = Membresia("assert_comision_access")

RUTAS: dict[str, Control] = {
    # ── Estructura académica: solo supervisión ────────────────────────
    **_crud_de_supervision("/api/v1/universidades", "universidad", "universidad_id"),
    **_crud_de_supervision("/api/v1/facultades", "facultad", "facultad_id"),
    **_crud_de_supervision("/api/v1/carreras", "carrera", "carrera_id"),
    **_crud_de_supervision("/api/v1/planes", "plan", "plan_id"),
    **_crud_de_supervision("/api/v1/materias", "materia", "materia_id"),
    **_crud_de_supervision("/api/v1/periodos", "periodo", "periodo_id"),
    **_crud_de_supervision("/api/v1/comisiones", "comision", "comision_id"),
    "POST /api/v1/comisiones/{comision_id}/docentes": SupervisionCasbin(
        "usuario_comision", "create"
    ),
    "DELETE /api/v1/comisiones/{comision_id}/docentes/{uc_id}": SupervisionCasbin(
        "usuario_comision", "delete"
    ),
    "POST /api/v1/comisiones/{comision_id}/inscripciones": SupervisionCasbin(
        "inscripcion", "create"
    ),
    "DELETE /api/v1/comisiones/{comision_id}/inscripciones/{insc_id}": SupervisionCasbin(
        "inscripcion", "delete"
    ),
    "POST /api/v1/bulk/{entity}": Especial(
        "el permiso depende de la entidad del path",
        cubierta_por="test_bulk_import_solo_abre_al_docente_lo_que_pasa_por_membresia",
    ),
    # ── Comisión: lo que hace su staff y lo que hace cada alumno ──────
    "PUT /api/v1/comisiones/{comision_id}/bienvenida": _de_comision(_COM + "actualizar_bienvenida"),
    "POST /api/v1/comisiones/join": Propio(
        "inscribe solo al que llama; la capacidad es el código de invitación",
        en=_COM + "join_by_invite_code",
    ),
    "DELETE /api/v1/comisiones/{comision_id}/inscripcion": Propio(
        "da de baja solo la inscripción del que llama", en=_COM + "leave_comision"
    ),
    "POST /api/v1/users/me/profile": Propio("escribe el perfil del que llama"),
    # ── Tareas prácticas ──────────────────────────────────────────────
    "POST /api/v1/tareas-practicas": _de_comision(_TP + "create"),
    "PATCH /api/v1/tareas-practicas/{tarea_id}": _de_comision(_TP + "update"),
    "DELETE /api/v1/tareas-practicas/{tarea_id}": _de_comision(_TP + "soft_delete"),
    "POST /api/v1/tareas-practicas/{tarea_id}/publish": _de_comision(_TP + "publish"),
    "POST /api/v1/tareas-practicas/{tarea_id}/archive": _de_comision(_TP + "archive"),
    "POST /api/v1/tareas-practicas/{tarea_id}/new-version": _de_comision(_TP + "new_version"),
    "POST /api/v1/tareas-practicas/{tarea_id}/ejercicios": _composicion("add_ejercicio"),
    "PATCH /api/v1/tareas-practicas/{tarea_id}/ejercicios/{ejercicio_id}": _composicion(
        "update_pair"
    ),
    "DELETE /api/v1/tareas-practicas/{tarea_id}/ejercicios/{ejercicio_id}": _composicion(
        "remove_ejercicio"
    ),
    "POST /api/v1/tareas-practicas/generate": Pendiente(
        "AUTHZ-003", "el generador con IA todavía se autoriza solo por rol"
    ),
    # ── Templates de TP ───────────────────────────────────────────────
    "POST /api/v1/tareas-practicas-templates": _de_materia(_TPL + "create"),
    "PATCH /api/v1/tareas-practicas-templates/{template_id}": _template("update"),
    "DELETE /api/v1/tareas-practicas-templates/{template_id}": _template("soft_delete"),
    "POST /api/v1/tareas-practicas-templates/{template_id}/publish": _template("publish"),
    "POST /api/v1/tareas-practicas-templates/{template_id}/archive": _template("archive"),
    "POST /api/v1/tareas-practicas-templates/{template_id}/new-version": _template("new_version"),
    # ── Banco de ejercicios ───────────────────────────────────────────
    "POST /api/v1/ejercicios": _de_materia(_EJ + "create"),
    "PATCH /api/v1/ejercicios/{ejercicio_id}": _de_materia(_EJ + "update"),
    "DELETE /api/v1/ejercicios/{ejercicio_id}": _de_materia(_EJ + "soft_delete"),
    "POST /api/v1/ejercicios/generate": Pendiente(
        "AUTHZ-003", "el generador con IA todavía se autoriza solo por rol"
    ),
    # ── Unidades y campus ─────────────────────────────────────────────
    "POST /api/v1/unidades": _de_comision(_UNI + "create"),
    "POST /api/v1/unidades/reorder": _de_comision(_UNI + "reorder"),
    "PATCH /api/v1/unidades/{unidad_id}": _de_comision(_UNI + "update"),
    "DELETE /api/v1/unidades/{unidad_id}": _de_comision(_UNI + "soft_delete"),
    "POST /api/v1/unidades/{unidad_id}/declaracion": _ACCESO_DE_ALUMNO,
    "POST /api/v1/plantillas-campus": _de_comision(_PLA + "guardar"),
    "POST /api/v1/plantillas-campus/{plantilla_id}/aplicar": _de_comision(_PLA + "aplicar"),
    # ── Instrumentos de investigación: los responde el alumno inscripto ──
    "POST /api/v1/instrumentos/cuestionario-ia": _ACCESO_DE_ALUMNO,
    "POST /api/v1/instrumentos/pretest-autoeficacia": _ACCESO_DE_ALUMNO,
    "POST /api/v1/instrumentos/transferencia": _ACCESO_DE_ALUMNO,
}


def _reglas() -> Reglas:
    return Reglas(
        helpers_de_membresia=frozenset(
            {"assert_comision_member", "assert_staff_de_materia", "assert_comision_access"}
        ),
        policies=tuple(POLICIES),
        hallazgos_abiertos=frozenset({"AUTHZ-003"}),
        tests_del_archivo=frozenset(n for n in globals() if n.startswith("test_")),
    )


def test_toda_ruta_de_escritura_declara_un_control_que_esta_en_el_codigo() -> None:
    errores = errores_de_arquitectura(app, RUTAS, _reglas())

    assert errores == [], "\n" + "\n".join(errores)


def test_bulk_import_solo_abre_al_docente_lo_que_pasa_por_membresia() -> None:
    """`POST /bulk/{entity}` pide `create` sobre el recurso de la entidad.

    Para casi todas las entidades ese permiso es solo de la supervisión. La
    única que el seed le abre al rol `docente` es `tareas_practicas`, y esa
    crea cada fila con `TareaPracticaService.create`, que exige ser staff de
    la comisión. Una entidad nueva abierta al docente tiene que entrar acá con
    su propio control.
    """
    abiertas = {
        entidad
        for entidad, recurso in _RESOURCE_BY_ENTITY.items()
        if roles_con_permiso(POLICIES, recurso, "create") - ROLES_DE_SUPERVISION
    }

    assert abiertas == {"tareas_practicas"}
    assert "TareaPracticaService" in inspect.getsource(bulk_import)
    assert "assert_comision_member" in nombres_llamados(TareaPracticaService.create)
