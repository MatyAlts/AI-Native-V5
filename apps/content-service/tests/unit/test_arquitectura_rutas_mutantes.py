"""Toda ruta de escritura del content-service declara qué control la protege.

Con Clerk toda cuenta trae `estudiante,docente`: el rol no separa a nadie. Este
test recorre las rutas POST, PUT, PATCH y DELETE de la app y falla si aparece
una que no esté en `RUTAS`, o si el control declarado dejó de estar en el
código. El motor y sus límites están en `platform_test_utils.rutas_mutantes`.

AL AGREGAR UNA RUTA DE ESCRITURA: sumala a `RUTAS` con el control que la
protege. `Pendiente` es para rutas que ya existían y tienen un arreglo
planificado, no para rutas nuevas.

Este servicio no tiene las tablas de membresía: su control es la propiedad del
material (`uploaded_by`). `require_role` no cuenta.
"""

from __future__ import annotations

from content_service.main import app
from platform_test_utils.rutas_mutantes import (
    Control,
    Membresia,
    Pendiente,
    Propio,
    Reglas,
    errores_de_arquitectura,
)

_DUENO_DEL_MATERIAL = Propio(
    "actúa sobre un material que subió el que llama", helper="assert_material_owner"
)

RUTAS: dict[str, Control] = {
    # Docente de alguna comisión de la materia, según el academic-service.
    "POST /api/v1/materiales": Membresia("assert_staff_de_materia"),
    "POST /api/v1/materiales/{material_id}/reingest": _DUENO_DEL_MATERIAL,
    "DELETE /api/v1/materiales/{material_id}": _DUENO_DEL_MATERIAL,
    "POST /api/v1/materiales/probar-retrieval": Propio(
        "busca solo en materias donde el que llama subió material",
        helper="assert_materia_upload_access",
    ),
    "POST /api/v1/retrieve": Pendiente("AUTHZ-010", "la búsqueda todavía se autoriza solo por rol"),
}

REGLAS = Reglas(
    helpers_de_propiedad=frozenset({"assert_material_owner", "assert_materia_upload_access"}),
    helpers_de_membresia=frozenset({"assert_staff_de_materia"}),
    hallazgos_abiertos=frozenset({"AUTHZ-010"}),
)


def test_toda_ruta_de_escritura_declara_un_control_que_esta_en_el_codigo() -> None:
    errores = errores_de_arquitectura(app, RUTAS, REGLAS)

    assert errores == [], "\n" + "\n".join(errores)
