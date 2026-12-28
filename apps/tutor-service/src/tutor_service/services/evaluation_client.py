"""Cliente HTTP del evaluation-service para el tutor (HU-089).

Pregunta si al alumno le falta la declaración «¿Estás listo para el TP?» de la
unidad antes de abrir un episodio de un TP que todavía no empezó. Quien decide
es el evaluation-service: es dueño de `entregas` (con entrega propia no hay
nada pendiente) y lee `unidades`/`declaraciones_unidad` en la misma base.

Va con la identidad del ALUMNO (no la del service-account del tutor), igual
que `_validate_ejercicio_secuencialidad`: la declaración es por alumno.
"""

from __future__ import annotations

from uuid import UUID

import httpx
from platform_observability import headers_de_servicio


def _token_de_servicio() -> dict[str, str]:
    """`X-Internal-Service-Token` para las llamadas directas a otros servicios.

    Sin él, un servicio con `REQUIRE_GATEWAY_SIGNATURE` prendido rechaza la
    llamada con 401 (no lleva la firma del gateway). Con el token propio del
    servicio manda también su nombre (ANV5-AUTH-003). Sin token => `{}`.
    """
    from tutor_service.config import settings

    return headers_de_servicio(settings, "tutor")


class EvaluationClient:
    """Cliente del evaluation-service. Ante red caída o status != 200, levanta:
    qué hacer con la falla lo decide `TutorCore`."""

    def __init__(self, base_url: str, timeout: float = 3.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def declaracion_pendiente(
        self,
        tarea_id: UUID,
        tenant_id: UUID,
        student_pseudonym: UUID,
    ) -> UUID | None:
        """La unidad cuya declaración le falta al alumno para empezar el TP, o None.

        Raises:
            httpx.HTTPError: red caída o respuesta distinta de 200.
        """
        headers = {
            "X-User-Id": str(student_pseudonym),
            "X-Tenant-Id": str(tenant_id),
            "X-User-Email": "student@platform.internal",
            "X-User-Roles": "estudiante",
            **_token_de_servicio(),
        }
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.get(
                f"{self.base_url}/api/v1/entregas/declaracion-pendiente",
                headers=headers,
                params={"tarea_practica_id": str(tarea_id)},
            )
        if resp.status_code != 200:
            raise httpx.HTTPStatusError(
                f"declaracion-pendiente respondió {resp.status_code}",
                request=resp.request,
                response=resp,
            )
        body = resp.json()
        if not body.get("pendiente"):
            return None
        unidad = body.get("unidad_id")
        return UUID(str(unidad)) if unidad else None
