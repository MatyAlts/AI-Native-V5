"""Auth del ctr-service.

El CTR es escrito principalmente por service-accounts (tutor-service),
no por usuarios finales directamente. Los docentes pueden LEER episodios
completos de sus comisiones; el alumno, los suyos (HU-017).
Superadmin puede leer cualquiera.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from fastapi import Depends, Header, HTTPException, status
from platform_contracts.academic.membresia import ASIGNACION_VIGENTE_SQL
from platform_observability import comprobar_procedencia
from sqlalchemy.ext.asyncio import AsyncSession

from ctr_service.config import settings
from ctr_service.db import tenant_session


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
                detail=f"Se requiere uno de: {', '.join(allowed_roles)}",
            )
        return user

    return checker


# Publicar eventos: solo service-accounts (en F3 usar cliente autenticado
# con credenciales de servicio)
PUBLISH_ROLES = ("tutor_service", "superadmin")

# Leer episodios: docentes (solo los de sus comisiones; ABAC adicional),
# docente_admin del tenant, superadmin, y el alumno (solo los suyos).
# `estudiante` está porque el dueño lee su propio episodio: el pie de auditoría
# y la clasificación al cierre, donde el classifier-service reenvía la identidad
# del alumno. Con `DOCENTE_POR_MEMBRESIA` (ANV5-AUTH-001) un alumno ya no trae
# `docente`, y sin esto el control de rol lo cortaba antes de mirar de quién es
# el episodio. El rol no abre nada por sí solo: todas las rutas que usan esta
# lista comprueban después el objeto (`assert_puede_leer_episodio`,
# `_assert_puede_buscar_episodios_de`).
READ_ROLES = (
    "docente",
    "docente_admin",
    "superadmin",
    "tutor_service",
    "classifier_worker",
    "estudiante",
)

# Roles con visión total del CTR: oversight académico del tenant
# (superadmin / docente_admin) + service-accounts internos que leen
# service-to-service (tutor_service para idempotencia, classifier_worker para
# clasificar). Un `docente` "pelado" NO está acá: debe ser miembro de la
# comisión del episodio que quiere leer/verificar (gate A0.6).
CTR_OVERSIGHT_ROLES = frozenset(
    {"superadmin", "docente_admin", "tutor_service", "classifier_worker"}
)


async def _is_comision_member(tenant_id: UUID, user_id: UUID, comision_id: UUID) -> bool:
    """`True` si `user_id` es docente asignado a `comision_id` en academic_main.

    Query de solo-lectura contra `usuarios_comision` (academic_main) con RLS por
    tenant. Solo asignaciones no borradas y vigentes (`fecha_hasta` nula o no
    vencida, HU-017). El CTR no hace joins cross-base — usa una conexión
    separada. Seam aislado para poder testear el gate sin una DB académica real.
    """
    from platform_ops import set_tenant_rls
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from ctr_service.db import get_academic_engine

    engine = get_academic_engine()
    async with async_sessionmaker(engine, expire_on_commit=False)() as s:
        await set_tenant_rls(s, tenant_id)
        row = (
            await s.execute(
                text(
                    "SELECT 1 FROM usuarios_comision "
                    "WHERE comision_id = :c AND user_id = :u "
                    f"AND {ASIGNACION_VIGENTE_SQL} LIMIT 1"
                ),
                {"c": str(comision_id), "u": str(user_id)},
            )
        ).first()
    return row is not None


async def assert_comision_member(user: User, comision_id: UUID) -> None:
    """Lanza 403 si `user` no puede leer el CTR de `comision_id` (gate A0.6).

    Cierra el leak: en prod todos los docentes comparten un tenant fijo, así que
    la RLS por tenant NO los separa — el aislamiento entre comisiones lo da la
    asignación `usuarios_comision`. Roles oversight y service-accounts internos
    (``CTR_OVERSIGHT_ROLES``) ven todo. Con ``enforce_comision_access=False``
    (opt-out explícito de dev) el guard es no-op.

    HU-017: sin ``academic_db_url`` el guard falla CERRADO con 503. Antes era
    no-op, y como en producción el ctr-service no tenía la variable, cualquier
    cuenta (con Clerk toda cuenta trae ``estudiante,docente``) leía el CTR de
    cualquier episodio. El dueño del episodio no pasa por acá: lo resuelve
    ``assert_puede_leer_episodio`` antes de llegar a la membresía.
    """
    if user.roles & CTR_OVERSIGHT_ROLES:
        return
    if not settings.enforce_comision_access:
        return
    if not settings.academic_db_url:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "No se puede verificar el acceso a la comision: falta ACADEMIC_DB_URL "
                "en el ctr-service."
            ),
        )
    if not await _is_comision_member(user.tenant_id, user.id, comision_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tenes acceso al CTR de esta comision (no sos docente asignado).",
        )


async def assert_puede_leer_episodio(user: User, ep: Any) -> None:
    """Autoriza leer o verificar el CTR de `ep` (HU-017). Lanza 403/503.

    Orden (el contrato de la aceptación HU-017, no cambiarlo sin ella):
      1. ``CTR_OVERSIGHT_ROLES``: pasan sin consultar nada.
      2. El dueño (``ep.student_pseudonym == user.id``): pasa sin consultar
         nada. De esto dependen el pie de auditoría del alumno y la
         clasificación al cierre (el classifier-service reenvía la identidad
         del alumno al pedir el episodio).
      3. ``enforce_comision_access=False`` (opt-out de dev): no-op.
      4. Sin ``academic_db_url``: 503 (falla cerrado).
      5. Membresía real en ``usuarios_comision``; si no, 403.
    """
    if user.roles & CTR_OVERSIGHT_ROLES:
        return
    if str(ep.student_pseudonym) == str(user.id):
        return
    await assert_comision_member(user, ep.comision_id)
