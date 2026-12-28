"""Auth del classifier-service."""

from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, Header, HTTPException, status
from platform_observability import email_respaldado_por_firma
from platform_observability.arranque import es_desarrollo

from classifier_service.auth.gateway_auth import (
    INTERNAL_SERVICE_TOKEN_HEADER,
    require_gateway_auth,
)
from classifier_service.config import settings


@dataclass(frozen=True)
class User:
    id: UUID
    tenant_id: UUID
    email: str
    roles: frozenset[str]
    realm: str
    # ANV5-AUTH-002: el email solo sirve para ATAR una fila a este usuario si
    # vino en una firma versión 2 del gateway y el gateway lo dio por
    # verificado. Default False: un User armado sin pasar por la firma no ata.
    email_confiable: bool = False


def _email_confiable(
    x_user_id: str,
    x_tenant_id: str,
    x_user_roles: str | None,
    x_user_email: str,
    x_user_email_verified: str | None,
    x_gateway_signature: str | None,
    x_gateway_ts: str | None,
    x_gateway_signature_version: str | None,
) -> bool:
    """True si `X-User-Email` sirve para atar una membresía a este usuario.

    Hace falta una firma versión 2 del gateway (que cubre el email) con el
    email verificado. La firma vieja, el token de servicio y la falta de firma
    no alcanzan, esté o no prendido `require_gateway_signature`.

    En desarrollo y sin exigir firma el email vale como siempre: el stack
    local, los tests y el smoke autentican por headers X-* sin firma.
    """
    if es_desarrollo(settings.environment) and not settings.require_gateway_signature:
        return True
    return email_respaldado_por_firma(
        settings.gateway_shared_secret,
        x_user_id,
        x_tenant_id,
        x_user_roles or "",
        x_gateway_ts,
        x_gateway_signature,
        version=x_gateway_signature_version,
        email=x_user_email,
        email_verified=x_user_email_verified,
    )


async def get_current_user(
    x_tenant_id: str | None = Header(default=None),
    x_user_id: str | None = Header(default=None),
    x_user_email: str | None = Header(default=None),
    x_user_roles: str | None = Header(default=None),
    x_gateway_signature: str | None = Header(default=None),
    x_gateway_ts: str | None = Header(default=None),
    x_gateway_signature_version: str | None = Header(default=None),
    x_user_email_verified: str | None = Header(default=None),
) -> User:
    if x_user_id and x_tenant_id and x_user_email:
        return User(
            id=UUID(x_user_id),
            tenant_id=UUID(x_tenant_id),
            email=x_user_email,
            roles=frozenset((x_user_roles or "").split(",")) if x_user_roles else frozenset(),
            realm=x_tenant_id,
            email_confiable=_email_confiable(
                x_user_id,
                x_tenant_id,
                x_user_roles,
                x_user_email,
                x_user_email_verified,
                x_gateway_signature,
                x_gateway_ts,
                x_gateway_signature_version,
            ),
        )
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Auth required")


def require_role(*roles: str):
    async def checker(user: User = Depends(get_current_user)) -> User:
        if not user.roles.intersection(roles):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail=f"Requiere: {', '.join(roles)}"
            )
        return user

    return checker


CLASSIFY_ROLES = ("docente", "docente_admin", "superadmin", "classifier_worker")
READ_ROLES = ("docente", "docente_admin", "superadmin", "estudiante")


__all__ = [
    "CLASSIFY_ROLES",
    "INTERNAL_SERVICE_TOKEN_HEADER",
    "READ_ROLES",
    "User",
    "get_current_user",
    "require_gateway_auth",
    "require_role",
]
