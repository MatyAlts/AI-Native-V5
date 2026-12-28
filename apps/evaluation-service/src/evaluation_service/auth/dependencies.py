"""Dependencies de FastAPI para auth del evaluation-service.

Mismo patron que academic-service: los headers X-* son inyectados por
el api-gateway (que valida el JWT). Los servicios internos confian en
esos headers sin re-validar.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, Header, HTTPException, status
from platform_observability import comprobar_procedencia
from sqlalchemy.ext.asyncio import AsyncSession

from evaluation_service.config import settings
from evaluation_service.db import tenant_session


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
    flag ON, valida procedencia de los headers de identidad (vienen del
    gateway), sin re-verificar el JWT. Firma ausente/invalida => 401.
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
    if not (x_user_id and x_tenant_id and x_user_email):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing auth headers (X-User-Id, X-Tenant-Id, X-User-Email)",
        )
    return User(
        id=UUID(x_user_id),
        tenant_id=UUID(x_tenant_id),
        email=x_user_email,
        roles=frozenset((x_user_roles or "").split(",")) if x_user_roles else frozenset(),
        realm=x_tenant_id,
    )


async def get_db(user: User = Depends(get_current_user)) -> AsyncIterator[AsyncSession]:
    async with tenant_session(user.tenant_id) as session:
        yield session


def require_permission(resource: str, action: str):
    """Simplificado: en v1 usamos roles directos sin Casbin enforcer completo.

    El Casbin completo del academic-service es la fuente de verdad para
    politicas — evaluation-service verifica roles directamente por ahora.
    Roles con permisos amplios: superadmin, docente_admin, docente.
    """
    DOCENTE_ROLES = frozenset({"superadmin", "docente_admin", "docente", "jtp", "auxiliar"})
    STUDENT_READABLE = {"entrega", "calificacion"}

    async def checker(user: User = Depends(get_current_user)) -> User:
        # superadmin bypasa todo
        if "superadmin" in user.roles:
            return user

        # docentes pueden leer/crear/actualizar dentro de su scope
        if user.roles & DOCENTE_ROLES:
            return user

        # estudiantes pueden leer sus propios datos
        if "estudiante" in user.roles:
            if resource in STUDENT_READABLE and action == "read":
                return user
            if resource == "entrega" and action == "create":
                return user
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permiso denegado: {action} sobre {resource}",
            )

        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Permiso denegado: {action} sobre {resource}",
        )

    return checker


# Quién puede conectar una cuenta de Active-IA y disparar correcciones.
#
# NO incluye `estudiante`: disparar una corrección manda el código de un alumno
# a un servicio externo y gasta cuota que se paga. Es una acción docente.
#
# Constante propia y no una entrada en el seed de Casbin porque este servicio
# no tiene enforcer (ver `require_permission` arriba): agregar la policy al
# seed daría la impresión de que rige acá, y no rige.
CORRECCION_IA_ROLES = frozenset({"superadmin", "docente_admin", "docente", "jtp"})


def require_correccion_ia(user: User = Depends(get_current_user)) -> User:
    """Gate de rol para los endpoints de Active-IA."""
    if not (user.roles & CORRECCION_IA_ROLES):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo un docente puede operar la corrección asistida.",
        )
    return user


# Pedidos de ayuda: el alumno pide, el docente de la comision lee y resuelve.
#
# Gates propios y no `require_permission`: sin Casbin, el alumno no tiene
# `create` sobre un recurso nuevo, y meterlo en `STUDENT_READABLE` lo vuelve
# mas confuso (mismo criterio que `require_correccion_ia`). El scope por
# comision del docente va en la ruta (404), no aca.
PEDIDOS_AYUDA_DOCENTE_ROLES = frozenset(
    {"superadmin", "docente_admin", "docente", "jtp", "auxiliar"}
)


def require_estudiante(user: User = Depends(get_current_user)) -> User:
    """Solo un alumno crea pedidos de ayuda."""
    if "estudiante" not in user.roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo un estudiante puede pedir ayuda a su docente.",
        )
    return user


def require_docente(user: User = Depends(get_current_user)) -> User:
    """Solo un docente (o supervision) lee y resuelve pedidos de ayuda."""
    if not (user.roles & PEDIDOS_AYUDA_DOCENTE_ROLES):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo un docente puede ver los pedidos de ayuda.",
        )
    return user
