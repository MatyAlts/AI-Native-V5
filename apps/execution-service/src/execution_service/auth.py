"""Auth del execution-service (mismo patron que el resto de los servicios).

El api-gateway es el UNICO source of truth de identidad: los servicios internos
confian en los headers `X-Tenant-Id` / `X-User-Id` / `X-User-Roles` que el
gateway inyecta autoritativamente, y NO re-verifican el JWT aguas abajo.

`require_gateway_signature` (automático, ANV5-AUTH-003) agrega defensa en profundidad: con el
flag ON se exige la firma HMAC del gateway sobre esos headers antes de confiar
en ellos. Se prende recien despues de configurar el secreto compartido en todos
los callers, o se corta el trafico legitimo.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, Header, HTTPException, status
from platform_observability import comprobar_procedencia

from execution_service.config import settings


@dataclass(frozen=True)
class User:
    id: UUID
    tenant_id: UUID
    email: str
    roles: frozenset[str]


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
    """No-op si la firma no se exige (``firma_exigida``). Si se exige, firma ausente => 401."""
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


async def get_current_user(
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
    if not (x_user_id and x_tenant_id):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Faltan headers de identidad del gateway",
        )
    try:
        user_id = UUID(x_user_id)
        tenant_id = UUID(x_tenant_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Headers de identidad malformados",
        ) from exc

    return User(
        id=user_id,
        tenant_id=tenant_id,
        email=x_user_email or "",
        roles=frozenset((x_user_roles or "").split(",")) if x_user_roles else frozenset(),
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
