"""Auth cross-service del integrity-attestation-service (A0.1).

El integrity-attestation-service es infraestructura institucional interna del
piloto (NO está en el ROUTE_MAP del api-gateway — ver CLAUDE.md "completamente
excluidos del ROUTE_MAP by-design"), pero expone endpoints HTTP en la red
interna. Sin auth, cualquiera con acceso de red puede forjar los headers de
identidad `X-User-*` y, vía el POST, hacer que la clave Ed25519 institucional
firme + appendee al journal attestations arbitrarias (episodios fabricados con
firma legítima de la institución).

PATRÓN (espejo de governance-service `auth.py` A0.4 y ai-gateway `auth.py`
A0.1): se reusa el helper compartido ``platform_observability.verify_gateway_signature``
para validar la *procedencia* de los headers de identidad (que fueron emitidos
por el gateway), sin re-verificar el JWT aguas abajo. El invariante del sistema
se respeta: el api-gateway sigue siendo el único source of truth de identidad.

ALCANCE: este dependency SOLO se cablea en el POST /api/v1/attestations (el
único verbo que muta el journal). Los GET (/pubkey, /{date}) quedan ABIERTOS
por diseño (ADR-021): son públicos para que auditores externos verifiquen las
firmas SIN credenciales del gateway. El /health también queda abierto (probes).

  1. El enforcement va TOTALMENTE detrás de ``firma_exigida`` (``require_gateway_signature``)
     (automático, ANV5-AUTH-003). Sin exigir la firma es un no-op — el runtime es idéntico al
     actual.

  2. Con el flag ON se aceptan DOS caminos de procedencia:
       (a) firma HMAC del gateway (para callers que sí pasan por el gateway); o
       (b) un token de service-account (``X-Internal-Service-Token``) para
           callers internos directos que no pasan por el gateway.
     Ausencia de ambos => 401.
"""

from __future__ import annotations

from fastapi import Header, HTTPException
from platform_observability import comprobar_procedencia

from integrity_attestation_service.config import settings

# Nombre del header del token de service-account. Los callers internos directos
# deben mandarlo para autenticarse cuando el flag está ON.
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
    """Dependency de auth para el POST de attestations.

    Cuando la firma no se exige (``firma_exigida``: en desarrollo, o sin
    ``GATEWAY_SHARED_SECRET``, o con el flag en ``false``) es un no-op total:
    preserva el comportamiento actual.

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
