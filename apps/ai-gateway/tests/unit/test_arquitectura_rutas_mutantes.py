"""Toda ruta de escritura del ai-gateway declara qué control la protege.

Con Clerk toda cuenta trae `estudiante,docente`: el rol no separa a nadie. Este
test recorre las rutas POST, PUT, PATCH y DELETE de la app y falla si aparece
una que no esté en `RUTAS`, o si el control declarado dejó de estar en el
código. El motor y sus límites están en `platform_test_utils.rutas_mutantes`.

AL AGREGAR UNA RUTA DE ESCRITURA: sumala a `RUTAS` con el control que la
protege. `Pendiente` es para rutas que ya existían y tienen un arreglo
planificado, no para rutas nuevas.

`require_gateway_auth`, que llevan los dos routers, no cuenta: comprueba de
dónde viene el pedido, y con `REQUIRE_GATEWAY_SIGNATURE` apagado no hace nada.
"""

from __future__ import annotations

from ai_gateway.main import app
from platform_test_utils.rutas_mutantes import (
    Control,
    Pendiente,
    Reglas,
    SupervisionRol,
    errores_de_arquitectura,
)

# `_get_actor` es una dependencia de las rutas BYOK y llama a `_check_admin`,
# que solo deja pasar a `superadmin` y `docente_admin`.
_ADMIN_DE_CLAVES = SupervisionRol("_check_admin", en="ai_gateway.routes.byok:_get_actor")

RUTAS: dict[str, Control] = {
    "POST /api/v1/byok/keys": _ADMIN_DE_CLAVES,
    "POST /api/v1/byok/keys/{key_id}/rotate": _ADMIN_DE_CLAVES,
    "POST /api/v1/byok/keys/{key_id}/revoke": _ADMIN_DE_CLAVES,
    "POST /api/v1/byok/keys/{key_id}/test": _ADMIN_DE_CLAVES,
    "POST /api/v1/complete": Pendiente(
        "AI-002", "el proxy de LLM todavía no exige el token de servicio"
    ),
    "POST /api/v1/stream": Pendiente(
        "AI-002", "el proxy de LLM todavía no exige el token de servicio"
    ),
}

REGLAS = Reglas(
    helpers_de_supervision=frozenset({"_check_admin"}),
    hallazgos_abiertos=frozenset({"AI-002"}),
)


def test_toda_ruta_de_escritura_declara_un_control_que_esta_en_el_codigo() -> None:
    errores = errores_de_arquitectura(app, RUTAS, REGLAS)

    assert errores == [], "\n" + "\n".join(errores)
