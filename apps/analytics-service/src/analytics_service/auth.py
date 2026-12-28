"""Auth cross-service del analytics-service (A0.1).

analytics-service YA valida la PRESENCIA de los headers de identidad
(``X-Tenant-Id`` / ``X-User-Id``): sin ellos los endpoints devuelven 401/403
(ver ``routes/analytics.py::get_tenant_id`` / ``get_user_id``). Pero esa
validación NO prueba la PROCEDENCIA de los headers — cualquiera con acceso de
red al servicio interno puede forjarlos y leer análisis de otra comisión/tenant
(A0.1).

PATRÓN (espejo del governance-service `auth.py`, A0.4): se reusa el helper
compartido ``platform_observability.verify_gateway_signature`` para validar que
los headers fueron emitidos por el gateway (firma HMAC), sin re-verificar el JWT
aguas abajo. El invariante del sistema se respeta: el api-gateway sigue siendo
el único source of truth de identidad.

Esta dependency corre ADEMÁS de la validación de headers existente — NO la
reemplaza. Cuando la firma no se exige es un no-op total: el runtime es idéntico
al actual y los comandos ``make kappa/progression/export-academic`` (que pegan
por curl directo con ``TOKEN=dev-token``, sin firma) siguen funcionando.

Con el flag ON se aceptan DOS caminos de procedencia:
  (a) firma HMAC del gateway (para callers que pasan por el gateway); o
  (b) un token de service-account (``X-Internal-Service-Token``) para callers
      internos directos — ej. los comandos make en prod, que no pasan por el
      gateway y por lo tanto no firman.
Ausencia de ambos => 401.
"""

from __future__ import annotations

from fastapi import Header, HTTPException, status
from platform_observability import comprobar_procedencia

from analytics_service import config

# Nombre del header del token de service-account. Los callers internos directos
# (ej. curls de los comandos make en prod) deben mandarlo cuando el flag está ON.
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
    """Dependency de auth para los routers analíticos.

    Cuando la firma no se exige (``firma_exigida``: en desarrollo, o sin
    ``GATEWAY_SHARED_SECRET``, o con el flag en ``false``) es un no-op total:
    preserva el comportamiento actual (incluida la validación de headers, que
    vive en otras dependencies) y NO rompe los comandos make.

    Con el flag ON, exige procedencia probada por firma del gateway O por token
    de service-account. Sin ninguna de las dos => 401. La validación de
    presencia de headers (get_tenant_id / get_user_id) sigue corriendo aparte.
    """
    settings = config.settings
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


# Roles de administración del tenant. Con Clerk toda cuenta trae `docente`, así
# que el rol `docente` NO alcanza para las vistas institucionales: hace falta
# uno de estos dos, que el gateway solo asigna a los admins configurados.
ADMIN_ROLES = frozenset({"superadmin", "docente_admin"})


async def require_admin(x_user_roles: str | None = Header(default=None)) -> None:
    """Exige rol de administración (superadmin o docente_admin).

    Para vistas que abarcan TODO el tenant (panel pedagógico, eventos de
    governance): no se aíslan por membresía de comisión. El gateway ya validó
    el JWT y escribió ``X-User-Roles``; acá solo se chequea el rol.
    """
    roles = {r.strip() for r in (x_user_roles or "").split(",") if r.strip()}
    if not (roles & ADMIN_ROLES):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requiere rol de administración (superadmin o docente_admin).",
        )
