"""Cliente HTTP del academic-service: en qué comisiones es docente una persona.

El content-service no tiene las tablas de pertenencia (`usuarios_comision` vive
en `academic_main`, ADR-003), así que se lo pregunta al dueño de esos datos.

La consulta va con la identidad de la PERSONA, no con una cuenta de servicio:
`GET /api/v1/comisiones/mis` devuelve las comisiones donde ese `user_id` figura
en `usuarios_comision`. El rol que viaja es `estudiante`, el mínimo que deja
leer la ruta; no habilita nada por sí solo.
"""

from __future__ import annotations

from uuid import UUID

import httpx
from platform_observability import service_token_headers

from content_service.config import settings

_POR_PAGINA = 200
# Tope de páginas: nadie es docente de miles de comisiones, y un cursor que no
# termina no puede dejar colgado el pedido.
_MAX_PAGINAS = 10


class AcademicNoDisponibleError(RuntimeError):
    """No se pudo saber en qué comisiones es docente: falta la URL o falló el pedido."""


async def comisiones_como_staff(
    *,
    user_id: UUID,
    tenant_id: UUID,
    email: str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[tuple[UUID, UUID]]:
    """Pares `(comision_id, materia_id)` de las comisiones donde la persona es docente.

    Raises:
        AcademicNoDisponibleError: sin `ACADEMIC_SERVICE_URL`, red caída o
            respuesta distinta de 200. Nunca devuelve una lista vacía por un
            error: quien llama tiene que poder fallar cerrado.
    """
    base = settings.academic_service_url.rstrip("/")
    if not base:
        raise AcademicNoDisponibleError("ACADEMIC_SERVICE_URL no esta configurada")
    headers = {
        "X-User-Id": str(user_id),
        "X-Tenant-Id": str(tenant_id),
        "X-User-Email": email,
        "X-User-Roles": "estudiante",
        **service_token_headers(settings.internal_service_token),
    }
    comisiones: list[tuple[UUID, UUID]] = []
    cursor: str | None = None
    try:
        async with httpx.AsyncClient(timeout=5.0, transport=transport) as client:
            for _ in range(_MAX_PAGINAS):
                params = {"limit": str(_POR_PAGINA)}
                if cursor:
                    params["cursor"] = cursor
                resp = await client.get(
                    f"{base}/api/v1/comisiones/mis", headers=headers, params=params
                )
                if resp.status_code != 200:
                    raise AcademicNoDisponibleError(f"comisiones/mis respondio {resp.status_code}")
                cuerpo = resp.json()
                comisiones.extend(
                    (UUID(str(c["id"])), UUID(str(c["materia_id"]))) for c in cuerpo["data"]
                )
                cursor = (cuerpo.get("meta") or {}).get("cursor_next")
                if not cursor:
                    return comisiones
    except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
        raise AcademicNoDisponibleError(f"fallo la consulta de comisiones: {exc}") from exc
    raise AcademicNoDisponibleError("la lista de comisiones no termina")
