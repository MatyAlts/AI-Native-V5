"""Auth del classifier-service."""

import logging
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


def _sin_como_comprobar_el_email() -> bool:
    """El servicio no tiene secreto y no exige firma: hoy no puede verificar
    nada y ya confía en todos los headers que le llegan."""
    return not settings.gateway_shared_secret and not settings.require_gateway_signature


def avisar_si_el_email_no_se_puede_comprobar() -> None:
    """WARNING al arrancar (una vez) si el email se acepta sin comprobar.

    Fuera de desarrollo, sin `GATEWAY_SHARED_SECRET` y sin exigir firma, el
    servicio no puede saber si `X-User-Email` es el que validó el gateway y lo
    usa igual para vincular, como antes de ANV5-AUTH-002.
    """
    if _sin_como_comprobar_el_email() and not es_desarrollo(settings.environment):
        logging.getLogger(__name__).warning(
            "GATEWAY_SHARED_SECRET sin configurar: el email de X-User-Email no se puede "
            "comprobar y se usa igual para vincular. Cargar el secreto del api-gateway."
        )


def _email_confiable(
    x_user_id: str,
    x_tenant_id: str,
    x_user_roles: str | None,
    x_user_email: str,
    x_user_email_verified: str | None,
    x_gateway_signature: str | None,
    x_gateway_ts: str | None,
    x_gateway_signature_v2: str | None,
) -> bool:
    """True si `X-User-Email` sirve para atar una membresía a este usuario.

    Hace falta una firma versión 2 del gateway (que cubre el email) con el
    email verificado. La firma vieja, el token de servicio y la falta de firma
    no alcanzan, esté o no prendido `require_gateway_signature`.

    En desarrollo y sin exigir firma el email vale como siempre: el stack
    local, los tests y el smoke autentican por headers X-* sin firma.

    Si el servicio no tiene `GATEWAY_SHARED_SECRET` y no exige firma, tampoco
    puede comprobar nada: el email vale como antes de ANV5-AUTH-002 y queda un
    WARNING al arrancar. Con el secreto cargado rige la regla de arriba.
    """
    if es_desarrollo(settings.environment) and not settings.require_gateway_signature:
        return True
    # Sin secreto y sin exigir firma el servicio no puede verificar nada y ya
    # confía en todos los headers: el email vale como antes, con un WARNING al
    # arrancar. Así desplegar sin el secreto cargado no corta las vinculaciones.
    if _sin_como_comprobar_el_email():
        return True
    return email_respaldado_por_firma(
        settings.gateway_shared_secret,
        x_user_id,
        x_tenant_id,
        x_user_roles or "",
        x_gateway_ts,
        x_gateway_signature_v2,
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
    x_gateway_signature_v2: str | None = Header(default=None),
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
                x_gateway_signature_v2,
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


# `estudiante` está porque quien pide la clasificación al cerrar un episodio es
# el alumno, desde su navegador (ANV5-AUTH-001: con `DOCENTE_POR_MEMBRESIA` un
# alumno ya no trae `docente`). El rol no decide de quién es el episodio: eso lo
# decide el ctr-service cuando se le pide la traza con la identidad del usuario
# (dueño, docente de la comisión o supervisión).
CLASSIFY_ROLES = ("docente", "docente_admin", "superadmin", "classifier_worker", "estudiante")
READ_ROLES = ("docente", "docente_admin", "superadmin", "estudiante")


__all__ = [
    "CLASSIFY_ROLES",
    "INTERNAL_SERVICE_TOKEN_HEADER",
    "READ_ROLES",
    "User",
    "avisar_si_el_email_no_se_puede_comprobar",
    "get_current_user",
    "require_gateway_auth",
    "require_role",
]
