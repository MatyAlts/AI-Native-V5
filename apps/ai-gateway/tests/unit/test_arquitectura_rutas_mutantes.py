"""Toda ruta de escritura del ai-gateway declara qué control la protege.

Con Clerk toda cuenta trae `estudiante,docente`: el rol no separa a nadie. Este
test recorre las rutas POST, PUT, PATCH y DELETE de la app y falla si aparece
una que no esté en `RUTAS`, o si el control declarado dejó de estar en el
código. El motor y sus límites están en `platform_test_utils.rutas_mutantes`.

AL AGREGAR UNA RUTA DE ESCRITURA: sumala a `RUTAS` con el control que la
protege. `Pendiente` es para rutas que ya existían y tienen un arreglo
planificado, no para rutas nuevas.

`require_gateway_auth`, que lleva el router de BYOK, no cuenta: comprueba de
dónde viene el pedido, y con `REQUIRE_GATEWAY_SIGNATURE` apagado no hace nada.
El proxy de LLM lleva `require_service_token`: solo entra otro servicio.
"""

from __future__ import annotations

from ai_gateway.auth import require_service_token
from ai_gateway.main import app
from ai_gateway.routes import complete
from platform_test_utils.rutas_mutantes import (
    Control,
    Especial,
    Reglas,
    SupervisionRol,
    errores_de_arquitectura,
)

# `_get_actor` es una dependencia de las rutas BYOK y llama a `_check_admin`,
# que solo deja pasar a `superadmin` y `docente_admin`.
_ADMIN_DE_CLAVES = SupervisionRol("_check_admin", en="ai_gateway.routes.byok:_get_actor")

# Fuera del ROUTE_MAP del api-gateway: el proxy de LLM lo llaman el tutor, el
# academic, el evaluation y el classifier, cada uno con el token entre servicios.
_SOLO_SERVICIOS = Especial(
    "solo otros servicios, con el token entre servicios (ANV5-AI-002)",
    cubierta_por="test_el_proxy_de_llm_lleva_la_dependencia_del_token_de_servicio",
)

RUTAS: dict[str, Control] = {
    "POST /api/v1/byok/keys": _ADMIN_DE_CLAVES,
    "POST /api/v1/byok/keys/{key_id}/rotate": _ADMIN_DE_CLAVES,
    "POST /api/v1/byok/keys/{key_id}/revoke": _ADMIN_DE_CLAVES,
    "POST /api/v1/byok/keys/{key_id}/test": _ADMIN_DE_CLAVES,
    "POST /api/v1/complete": _SOLO_SERVICIOS,
    "POST /api/v1/stream": _SOLO_SERVICIOS,
}


def _reglas() -> Reglas:
    return Reglas(
        helpers_de_supervision=frozenset({"_check_admin"}),
        tests_del_archivo=frozenset(n for n in globals() if n.startswith("test_")),
    )


def test_toda_ruta_de_escritura_declara_un_control_que_esta_en_el_codigo() -> None:
    errores = errores_de_arquitectura(app, RUTAS, _reglas())

    assert errores == [], "\n" + "\n".join(errores)


def test_el_proxy_de_llm_lleva_la_dependencia_del_token_de_servicio() -> None:
    """Las tres rutas del proxy de LLM cuelgan de un router que exige el token.

    El comportamiento (401 sin token, aunque venga la firma del gateway) está en
    `test_proxy_llm_exige_token_de_servicio.py`.
    """
    dependencias = [d.dependency for d in complete.router.dependencies]
    assert dependencias == [require_service_token]

    rutas = {r.path for r in complete.router.routes}
    assert rutas == {"/api/v1/complete", "/api/v1/stream", "/api/v1/budget"}
