"""Auth cross-service del governance-service (A0.4).

governance-service es interno by-design (NO está en el ROUTE_MAP del
api-gateway — ver CLAUDE.md "governance-service NO expuesto en ROUTE_MAP"),
pero vive en la misma red que los demás servicios. Sin auth, cualquiera con
acceso de red lee todos los prompts y configs.

PATRÓN (espejo del evaluation-service `auth/dependencies.py`): se reusa el
helper compartido ``platform_observability.verify_gateway_signature`` para
validar la *procedencia* de los headers de identidad (que fueron emitidos por
el gateway), sin re-verificar el JWT aguas abajo. El invariante del sistema se
respeta: el api-gateway sigue siendo el único source of truth de identidad.

DIFERENCIA CLAVE con evaluation-service: governance NO se alcanza vía gateway.
El consumidor legítimo principal — ``tutor-service`` — llama a governance
DIRECTO (``GET /api/v1/prompts/tutor/vX``) al abrir cada episodio, sin pasar
por el gateway y por lo tanto sin firma. Por eso:

  1. El enforcement va TOTALMENTE detrás de ``firma_exigida`` (``require_gateway_signature``)
     (automático, ANV5-AUTH-003). Sin exigir la firma es un no-op — el runtime es idéntico al
     actual y el tutor sigue funcionando. (evaluation exige headers X-User-*
     siempre; acá no, porque el tutor no los manda y romperíamos episodios.)

  2. Con el flag ON se aceptan DOS caminos de procedencia:
       (a) firma HMAC del gateway (para callers que sí pasan por el gateway); o
       (b) un token de service-account (``X-Internal-Service-Token``) para el
           tutor-service y otros callers internos directos.
     Ausencia de ambos => 401.
"""

from __future__ import annotations

from fastapi import Header, HTTPException
from platform_observability import comprobar_procedencia

from governance_service.config import settings

# Nombre del header del token de service-account. El caller interno
# (tutor-service) debe mandarlo para autenticarse cuando el flag está ON.
INTERNAL_SERVICE_TOKEN_HEADER = "X-Internal-Service-Token"


async def require_gateway_auth(
    x_tenant_id: str | None = Header(default=None),
    x_user_id: str | None = Header(default=None),
    x_user_roles: str | None = Header(default=None),
    x_gateway_signature: str | None = Header(default=None),
    x_gateway_ts: str | None = Header(default=None),
    x_internal_service_token: str | None = Header(default=None),
    x_gateway_signature_v2: str | None = Header(default=None),
    x_user_email: str | None = Header(default=None),
    x_user_email_verified: str | None = Header(default=None),
    x_internal_service_name: str | None = Header(default=None),
) -> None:
    """Dependency de auth para los endpoints de prompts/configs.

    Cuando la firma no se exige (``firma_exigida``: en desarrollo, o sin
    ``GATEWAY_SHARED_SECRET``, o con el flag en ``false``) es un no-op total:
    preserva el comportamiento actual y NO rompe el llamado directo del
    tutor-service.

    Con el flag ON, exige procedencia probada por firma del gateway O por token
    de service-account. Sin ninguna de las dos => 401.
    """
    # La comprobación es la misma en todos los servicios (ANV5-AUTH-003): no se
    # exige nada si la firma no está exigida; si lo está, entra un token interno
    # válido (dentro de lo que su emisor puede declarar) o la firma del gateway.
    rechazo = comprobar_procedencia(
        settings,
        user_id=x_user_id,
        tenant_id=x_tenant_id,
        roles=x_user_roles,
        ts=x_gateway_ts,
        signature=x_gateway_signature,
        signature_v2=x_gateway_signature_v2,
        email=x_user_email,
        email_verified=x_user_email_verified,
        token=x_internal_service_token,
        emisor=x_internal_service_name,
    )
    if rechazo is not None:
        raise HTTPException(status_code=rechazo.status, detail=rechazo.detalle)
