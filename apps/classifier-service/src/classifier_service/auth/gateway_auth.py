"""Auth de procedencia cross-service del classifier-service (A0.1).

El api-gateway es el ÚNICO source of truth de identidad: valida el JWT e
inyecta ``X-Tenant-Id`` / ``X-User-Id`` / ``X-User-Roles`` a los servicios
internos, que confían en esos headers sin re-verificar el JWT aguas abajo
(ver CLAUDE.md "Propiedades críticas"). El classifier ya consume esos headers
(``classifier_service.auth.get_current_user``) para autorizar por rol y scopear
el tenant — pero HOY no prueba que hayan sido emitidos por el gateway. Si el
puerto interno queda expuesto, cualquiera los forja (bug A0.1).

Este dependency NO viola el invariante: reusa el helper compartido
``platform_observability.verify_gateway_signature`` para validar la
*procedencia* de los headers (firma HMAC del gateway), sin re-verificar el JWT.
Es defensa en profundidad, TOTALMENTE detrás del flag
``require_gateway_signature`` (automático, ANV5-AUTH-003).

DIFERENCIA con el flujo del gateway: hay callers legítimos que llegan DIRECTO,
sin pasar por el gateway y por lo tanto sin firma:

  - ``reclassify_all.py`` corre dentro del contenedor y pega a ``localhost``
    (backfill de re-clasificación) con ``X-User-Roles=classifier_worker``.
  - ``academic-service`` pega directo a ``GET /api/v1/classifier/config-hash``
    al resolver ``GET /comisiones/{id}/nes``.

Por eso, igual que governance (A0.4):

  1. Cuando la firma no se exige es un no-op — el runtime es idéntico al actual y
     ningún caller directo se rompe.
  2. Con el flag ON se aceptan DOS caminos de procedencia:
       (a) firma HMAC del gateway (para callers que pasan por el gateway); o
       (b) un token de service-account (``X-Internal-Service-Token``) para los
           callers internos directos.
     Ausencia de ambos => 401.
"""

from __future__ import annotations

from fastapi import Header, HTTPException
from platform_observability import comprobar_procedencia

from classifier_service.config import settings

# Nombre del header del token de service-account. Los callers internos directos
# (reclassify_all, academic-service) deben mandarlo para autenticarse con el
# flag ON.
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
    """Dependency de procedencia para los routers de datos/metadata del classifier.

    Cuando la firma no se exige (``firma_exigida``: en desarrollo, o sin
    ``GATEWAY_SHARED_SECRET``, o con el flag en ``false``) es un no-op total:
    preserva el comportamiento actual y NO rompe a los callers directos
    (reclassify_all + academic-service).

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
