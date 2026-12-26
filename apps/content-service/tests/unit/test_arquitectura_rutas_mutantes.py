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

import inspect

from content_service.main import app
from platform_test_utils.rutas_mutantes import (
    Control,
    Especial,
    Membresia,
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
    "POST /api/v1/materiales/probar-retrieval": Membresia("assert_staff_de_materia"),
    # Fuera del ROUTE_MAP del api-gateway: sólo la llaman otros servicios.
    "POST /api/v1/retrieve": Especial(
        "solo cuentas de servicio: el tutor y los generadores del academic-service",
        cubierta_por="test_la_busqueda_entre_servicios_no_acepta_roles_de_persona",
    ),
}


def _reglas() -> Reglas:
    return Reglas(
        helpers_de_propiedad=frozenset({"assert_material_owner"}),
        helpers_de_membresia=frozenset({"assert_staff_de_materia"}),
        tests_del_archivo=frozenset(n for n in globals() if n.startswith("test_")),
    )


def test_toda_ruta_de_escritura_declara_un_control_que_esta_en_el_codigo() -> None:
    errores = errores_de_arquitectura(app, RUTAS, _reglas())

    assert errores == [], "\n" + "\n".join(errores)


def test_la_busqueda_entre_servicios_no_acepta_roles_de_persona() -> None:
    """`POST /api/v1/retrieve` busca en cualquier materia: no hay persona que deba llamarla.

    El gateway no la expone y pisa `X-User-Roles`, así que estos roles sólo los
    trae otro servicio con el token entre servicios.
    """
    from content_service.auth.dependencies import RETRIEVAL_ROLES
    from content_service.routes import retrieve

    assert set(RETRIEVAL_ROLES) == {"tutor_service", "academic_service"}
    dependencia = inspect.signature(retrieve.retrieve).parameters["user"].default.dependency
    permitidos = dependencia.__closure__[0].cell_contents
    assert set(permitidos) == set(RETRIEVAL_ROLES)
