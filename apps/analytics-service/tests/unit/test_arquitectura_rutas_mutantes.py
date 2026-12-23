"""Toda ruta de escritura del analytics-service declara qué control la protege.

Con Clerk toda cuenta trae `estudiante,docente`: el rol no separa a nadie. Este
test recorre las rutas POST, PUT, PATCH y DELETE de la app y falla si aparece
una que no esté en `RUTAS`, o si el control declarado dejó de estar en el
código. El motor y sus límites están en `platform_test_utils.rutas_mutantes`.

AL AGREGAR UNA RUTA DE ESCRITURA: sumala a `RUTAS` con el control que la
protege. `Pendiente` es para rutas que ya existían y tienen un arreglo
planificado, no para rutas nuevas.

`require_gateway_auth`, que llevan todos los routers, no cuenta: comprueba de
dónde viene el pedido, no quién puede hacerlo.
"""

from __future__ import annotations

from analytics_service.main import app
from platform_test_utils.rutas_mutantes import (
    Control,
    Membresia,
    Reglas,
    SupervisionRol,
    errores_de_arquitectura,
)

RUTAS: dict[str, Control] = {
    "POST /api/v1/analytics/cohort/export": Membresia("assert_comision_member"),
    # Calcula sobre los ratings que manda el caller; `cohort_id`, si viene,
    # exige ser staff de esa comisión.
    "POST /api/v1/analytics/kappa": Membresia("assert_comision_member"),
    "POST /api/v1/analytics/ab-test-profiles": SupervisionRol("require_admin"),
}

REGLAS = Reglas(
    helpers_de_membresia=frozenset({"assert_comision_member"}),
    helpers_de_supervision=frozenset({"require_admin"}),
)


def test_toda_ruta_de_escritura_declara_un_control_que_esta_en_el_codigo() -> None:
    errores = errores_de_arquitectura(app, RUTAS, REGLAS)

    assert errores == [], "\n" + "\n".join(errores)
