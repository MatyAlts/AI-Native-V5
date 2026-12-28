"""Auth del tutor-service (mismo patrón que otros servicios)."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, Header, HTTPException, status
from platform_observability import comprobar_procedencia

from tutor_service.config import settings


def _enforce_gateway_signature(
    x_user_id: str | None,
    x_tenant_id: str | None,
    x_user_roles: str | None,
    x_gateway_signature: str | None,
    x_gateway_ts: str | None,
    x_internal_service_token: str | None = None,
    x_gateway_signature_v2: str | None = None,
    x_user_email: str | None = None,
    x_user_email_verified: str | None = None,
    x_internal_service_name: str | None = None,
) -> None:
    """Defensa en profundidad: exige firma HMAC del gateway si el flag está ON.

    Cuando la firma no se exige (``firma_exigida``: en desarrollo, o sin
    ``GATEWAY_SHARED_SECRET``, o con el flag en ``false``) es un no-op total. Con el
    flag ON, valida procedencia de los headers de identidad sin re-verificar el
    JWT. Firma ausente/invalida => 401.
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


@dataclass(frozen=True)
class User:
    id: UUID
    tenant_id: UUID
    email: str
    roles: frozenset[str]
    realm: str


async def get_current_user(
    authorization: str | None = Header(default=None),
    x_tenant_id: str | None = Header(default=None),
    x_user_id: str | None = Header(default=None),
    x_user_email: str | None = Header(default=None),
    x_user_roles: str | None = Header(default=None),
    x_gateway_signature: str | None = Header(default=None),
    x_gateway_ts: str | None = Header(default=None),
    x_internal_service_token: str | None = Header(default=None),
    x_gateway_signature_v2: str | None = Header(default=None),
    x_user_email_verified: str | None = Header(default=None),
    x_internal_service_name: str | None = Header(default=None),
) -> User:
    # Defensa en profundidad (automática fuera de desarrollo, ANV5-AUTH-003): exigir firma del gateway si el flag
    # está ON, antes de confiar en los headers X-*.
    _enforce_gateway_signature(
        x_user_id,
        x_tenant_id,
        x_user_roles,
        x_gateway_signature,
        x_gateway_ts,
        x_internal_service_token,
        x_gateway_signature_v2,
        x_user_email,
        x_user_email_verified,
        x_internal_service_name,
    )
    if x_user_id and x_tenant_id and x_user_email:
        return User(
            id=UUID(x_user_id),
            tenant_id=UUID(x_tenant_id),
            email=x_user_email,
            roles=frozenset((x_user_roles or "").split(",")) if x_user_roles else frozenset(),
            realm=x_tenant_id,
        )

    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Authorization header",
            headers={"WWW-Authenticate": "Bearer"},
        )

    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="JWT validation pending F5 api-gateway integration",
    )


def require_role(*allowed_roles: str):
    async def checker(user: User = Depends(get_current_user)) -> User:
        if not user.roles.intersection(allowed_roles):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requiere uno de: {', '.join(allowed_roles)}",
            )
        return user

    return checker
