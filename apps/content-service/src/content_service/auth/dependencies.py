"""Auth dependencies para content-service.

Reutiliza el patrón del academic-service: headers X-* en F1/F2, JWT real
en F3 cuando el api-gateway valide firma.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, Header, HTTPException, status
from platform_observability import comprobar_procedencia
from sqlalchemy.ext.asyncio import AsyncSession

from content_service.config import settings
from content_service.db import tenant_session
from content_service.models import Material
from content_service.services.academic_client import (
    AcademicNoDisponibleError,
    comisiones_como_staff,
)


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
        detail="JWT validation pending F3 api-gateway integration",
    )


async def get_db(user: User = Depends(get_current_user)) -> AsyncIterator[AsyncSession]:
    async with tenant_session(user.tenant_id) as session:
        yield session


def require_role(*allowed_roles: str):
    async def checker(user: User = Depends(get_current_user)) -> User:
        if not user.roles.intersection(allowed_roles):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Se requiere uno de los roles: {', '.join(allowed_roles)}",
            )
        return user

    return checker


# Roles que pueden subir material (F2)
MATERIAL_UPLOAD_ROLES = ("docente", "docente_admin", "superadmin")

# `POST /api/v1/retrieve` es sólo para cuentas de servicio: el tutor y los
# generadores del academic-service. No está en el ROUTE_MAP del api-gateway, y
# el gateway pisa `X-User-Roles`, así que estos roles no pueden venir de una
# persona. Los docentes prueban su corpus con `/materiales/probar-retrieval`,
# que sí comprueba de qué materia son.
RETRIEVAL_ROLES = ("tutor_service", "academic_service")


# ── Propiedad/acceso por material (FIX C) ─────────────────────────────
#
# En prod el tenant = universidad, así que la RLS por tenant NO aísla docentes
# entre sí: sin este scope adicional cualquier docente del tenant podría leer el
# `contenido` de los chunks de OTRA materia, correr retrieval sobre cualquier
# `materia_id`, y —lo grave— `reingest` (destructivo) sobre CUALQUIER material.
#
# content-service NO tiene las tablas de pertenencia académica
# (`usuarios_comision` / `inscripciones` viven en academic_main, ADR-003; no se
# hacen joins cross-base). El scope mínimo defendible y fail-closed es la
# PROPIEDAD del material (`Material.uploaded_by`). Oversight académico del tenant
# (superadmin / docente_admin) ve todo — no rompe superadmin ni la coordinación.
#
# FOLLOW-UP (ABAC completo por comisión): resolver materia→comisión→membresía
# cruzando a academic-service (conexión `academic_db_url` dedicada + gate
# `enforce_comision_access`, mismo patrón que ctr-service/analytics-service)
# para habilitar co-docencia (docente B de la misma materia que no subió el
# material). Hoy queda fuera de scope: el owner-scoping ya cierra el leak y el
# reingest destructivo.
CONTENT_OVERSIGHT_ROLES = frozenset({"superadmin", "docente_admin"})


def assert_material_owner(user: User, material: Material) -> None:
    """Fail-closed: el caller sólo accede a un material que subió él.

    Scope de propiedad por `Material.uploaded_by` (la RLS por tenant no aísla
    docentes en prod). Oversight (superadmin / docente_admin) ve todo. Devuelve
    404 (no 403) para no filtrar la existencia de materiales ajenos del tenant.
    """
    if user.roles & CONTENT_OVERSIGHT_ROLES:
        return
    if material.uploaded_by != user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Material {material.id} no encontrado",
        )


async def _comisiones_o_503(user: User) -> list[tuple[UUID, UUID]]:
    """Comisiones donde el caller es docente, o 503 si no se puede saber.

    Falla CERRADA: sin respuesta del academic-service no se asume ni que es
    docente ni que no lo es.
    """
    try:
        return await comisiones_como_staff(
            user_id=user.id, tenant_id=user.tenant_id, email=user.email
        )
    except AcademicNoDisponibleError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No se pudo comprobar tu pertenencia a la materia. Proba de nuevo.",
        ) from exc


async def materias_como_staff(user: User) -> set[UUID]:
    """Materias donde el caller es docente de alguna comisión. 503 si no se puede saber."""
    return {materia for _, materia in await _comisiones_o_503(user)}


async def assert_staff_de_materia(
    user: User, materia_id: UUID, comision_id: UUID | None = None
) -> None:
    """Subir material a una materia, o probar su búsqueda, es de su equipo docente.

    Pasa quien es docente de alguna comisión de esa materia (lo dice el
    academic-service, que es el dueño de `usuarios_comision`) y la supervisión
    (superadmin / docente_admin). El rol `docente` del token no cuenta: lo trae
    toda cuenta.

    Si viene `comision_id`, tiene que ser una comisión de esa materia donde el
    caller es docente: el material queda asociado a ella.

    Falla CERRADA: si no se puede consultar al academic-service, 503 y no se
    hace nada. Al revés, una caída le abriría cualquier materia a cualquier
    cuenta.
    """
    if user.roles & CONTENT_OVERSIGHT_ROLES:
        return
    comisiones = await _comisiones_o_503(user)
    de_la_materia = {comision for comision, materia in comisiones if materia == materia_id}
    if not de_la_materia:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No sos docente de esta materia.",
        )
    if comision_id is not None and comision_id not in de_la_materia:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="La comision no es de esta materia o no sos docente de ella.",
        )


async def assert_lee_material(user: User, material: Material) -> None:
    """Leer un material es de quien lo subió o del equipo docente de su materia.

    Pasan la supervisión, el dueño (`Material.uploaded_by`, sin consultar a
    nadie) y quien es docente de alguna comisión de la materia del material.
    Cualquier otra cuenta recibe 404, no 403: no se confirma que el material
    existe.

    Es el control de LECTURA. Reingestar y borrar siguen siendo sólo del dueño
    (`assert_material_owner`).
    """
    if user.roles & CONTENT_OVERSIGHT_ROLES:
        return
    if material.uploaded_by == user.id:
        return
    if material.materia_id in await materias_como_staff(user):
        return
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=f"Material {material.id} no encontrado",
    )
