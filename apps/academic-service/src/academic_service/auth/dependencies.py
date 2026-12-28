"""Dependencies de FastAPI para auth y tenant context.

En F1 el JWT se valida contra Keycloak. Para tests, se inyecta un User
mock. La validación real con firma de JWT se completa en F3 cuando el
api-gateway toma ese rol.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, Header, HTTPException, status
from platform_observability import (
    email_respaldado_por_firma,
    valid_service_token,
    verify_gateway_signature,
)
from platform_observability.arranque import es_desarrollo
from sqlalchemy.ext.asyncio import AsyncSession

from academic_service.config import settings
from academic_service.db import tenant_session


def _enforce_gateway_signature(
    x_user_id: str | None,
    x_tenant_id: str | None,
    x_user_roles: str | None,
    x_gateway_signature: str | None,
    x_gateway_ts: str | None,
    x_internal_service_token: str | None = None,
    x_gateway_signature_version: str | None = None,
    x_user_email: str | None = None,
    x_user_email_verified: str | None = None,
) -> None:
    """Defensa en profundidad: exige firma HMAC del gateway si el flag está ON.

    Con ``require_gateway_signature=False`` (default) es un no-op total — el
    comportamiento runtime no cambia. Con el flag ON, valida que los headers
    de identidad vengan firmados por el gateway (procedencia), sin re-verificar
    el JWT. Firma ausente o inválida => 401.
    """
    if not settings.require_gateway_signature:
        return
    # Llamada directa de otro servicio, que no pasa por el gateway y no trae
    # su firma: la procedencia la prueba el token de service-account.
    if valid_service_token(settings.internal_service_token, x_internal_service_token):
        return
    ok = verify_gateway_signature(
        settings.gateway_shared_secret,
        x_user_id or "",
        x_tenant_id or "",
        x_user_roles or "",
        x_gateway_ts,  # type: ignore[arg-type]  # verify maneja None/no-int
        x_gateway_signature or "",
        version=x_gateway_signature_version,
        email=x_user_email or "",
        email_verified=x_user_email_verified,
        accept_legacy=settings.gateway_signature_accept_legacy,
    )
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Firma del gateway ausente o invalida",
        )


@dataclass(frozen=True)
class User:
    """Usuario autenticado extraído del JWT."""

    id: UUID
    tenant_id: UUID
    email: str
    roles: frozenset[str]
    realm: str
    comisiones_activas: frozenset[UUID] = frozenset()
    # ANV5-AUTH-002: el email solo sirve para VINCULAR una fila a este usuario
    # si vino en una firma versión 2 del gateway y el gateway lo dio por
    # verificado. Para mostrarlo o guardarlo como dato de contacto no hace
    # falta. Default False: un User armado sin pasar por la firma no vincula.
    email_confiable: bool = False

    @property
    def email_para_vincular(self) -> str:
        """El email si sirve para vincular; vacío si no (se trata como ausente)."""
        return (self.email or "").strip() if self.email_confiable else ""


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
    x_user_id: str | None,
    x_tenant_id: str | None,
    x_user_roles: str | None,
    x_user_email: str | None,
    x_user_email_verified: str | None,
    x_gateway_signature: str | None,
    x_gateway_ts: str | None,
    x_gateway_signature_version: str | None,
) -> bool:
    """True si `X-User-Email` sirve para vincular una fila a este usuario.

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
        return bool(x_user_email)
    # Sin secreto y sin exigir firma el servicio no puede verificar nada y ya
    # confía en todos los headers: el email vale como antes, con un WARNING al
    # arrancar. Así desplegar sin el secreto cargado no corta las vinculaciones.
    if _sin_como_comprobar_el_email():
        return bool(x_user_email)
    return email_respaldado_por_firma(
        settings.gateway_shared_secret,
        x_user_id or "",
        x_tenant_id or "",
        x_user_roles or "",
        x_gateway_ts,
        x_gateway_signature,
        version=x_gateway_signature_version,
        email=x_user_email or "",
        email_verified=x_user_email_verified,
    )


async def get_current_user(
    authorization: str | None = Header(default=None),
    x_tenant_id: str | None = Header(default=None),  # solo para tests locales
    x_user_id: str | None = Header(default=None),
    x_user_email: str | None = Header(default=None),
    x_user_roles: str | None = Header(default=None),
    x_gateway_signature: str | None = Header(default=None),
    x_gateway_ts: str | None = Header(default=None),
    x_internal_service_token: str | None = Header(default=None),
    x_gateway_signature_version: str | None = Header(default=None),
    x_user_email_verified: str | None = Header(default=None),
) -> User:
    """Extrae el usuario del header Authorization (JWT Keycloak).

    En F1/F2 (antes de que api-gateway tome el rol de validar JWTs)
    aceptamos headers X-* para facilitar pruebas end-to-end locales.
    En F3, el api-gateway valida el JWT y agrega estos headers; los
    servicios downstream solo los leen, confiando en la validación
    del gateway.
    """
    # Defensa en profundidad (default OFF): si el flag está ON, exigir que el
    # gateway haya firmado los headers de identidad ANTES de confiar en ellos.
    _enforce_gateway_signature(
        x_user_id,
        x_tenant_id,
        x_user_roles,
        x_gateway_signature,
        x_gateway_ts,
        x_internal_service_token,
        x_gateway_signature_version,
        x_user_email,
        x_user_email_verified,
    )
    # Path de desarrollo/test: headers X-* inyectados por el api-gateway
    # o por el cliente de tests
    if x_user_id and x_tenant_id and x_user_email:
        return User(
            id=UUID(x_user_id),
            tenant_id=UUID(x_tenant_id),
            email=x_user_email,
            roles=frozenset((x_user_roles or "").split(",")) if x_user_roles else frozenset(),
            realm=x_tenant_id,  # por simplicidad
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

    # DEFERRED F3: validar firma JWT contra Keycloak y extraer claims acá.
    # Bloqueante hasta que el api-gateway tome rol de validador (ADR auth/F3).
    # Mientras tanto el path X-* arriba cubre dev/test y prod via gateway.
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Authorization header",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Placeholder: en F3 esto valida firma del JWT
    raise HTTPException(
        status_code=status.HTTP_501_NOT_IMPLEMENTED,
        detail="JWT validation pending F3 api-gateway integration",
    )


async def _tenant_db(user: User = Depends(get_current_user)) -> AsyncIterator[AsyncSession]:
    """Sesión DB con tenant del user activo seteado en RLS.

    NO se usa directo desde las rutas: se consume via `get_db`, que la pide con
    `scope="function"`. Ver el docstring de `get_db` — ahí está el porqué.
    """
    async with tenant_session(user.tenant_id) as session:
        yield session


async def get_db(
    session: AsyncSession = Depends(_tenant_db, scope="function"),
) -> AsyncSession:
    """Sesión DB del request. El commit pasa ANTES de que salga la respuesta.

    Hasta el 2026-08-28 esto era, directamente::

        async def get_db(user=Depends(get_current_user)):
            async with tenant_session(user.tenant_id) as session:
                yield session

    y ahí estaba el bug. `tenant_session` tiene el `await session.commit()` en
    el teardown del generador, y FastAPI corre el teardown de una dependencia
    con `yield` en el `AsyncExitStack` de la REQUEST, que se cierra **después**
    de emitir la respuesta. Se ve literal en el fuente de la versión instalada
    (`fastapi/routing.py::request_response`, FastAPI 0.139.2)::

        async with AsyncExitStack() as request_stack:       # teardown "request"
            async with AsyncExitStack() as function_stack:  # teardown "function"
                response = await f(request)
            # cierra function_stack
            await response(scope, receive, send)            # SALE LA RESPUESTA
        # cierra request_stack  <- el commit corría ACÁ

    Y ningún handler de ejercicios/TPs commitea por su cuenta —los únicos
    `commit()` explícitos del servicio están en `routes/instrumentos.py` y
    `routes/student_profiles.py`— así que el 100% de las escrituras dependía de
    ese commit tardío. Un cliente que escribía y leía enseguida podía no ver lo
    que acababa de escribir:

        POST ejercicio         -> 201
        POST TP                -> 201
        POST /{tp}/ejercicios  -> 201
        POST /{tp}/publish     -> 422 "Una TP no se puede publicar vacia"

    (smoke E2E, misma corrida, mismo commit). No es flaky: es el orden de
    operaciones. `web-teacher/.../TareasPracticasView.tsx:1352-1362` hace esa
    misma secuencia contra un docente real.

    **El fix.** La sesión pasa a pedirse con `scope="function"`, que es
    exactamente para esto — la doc de `Depends` lo dice así: «end the dependency
    after the *path operation function* ends, but **before** the response is
    sent back to the client». El teardown se muda al `function_stack`, que cierra
    una línea ANTES de `await response(...)`.

    Se hace acá y no en los 95 `Depends(get_db)` de las rutas a propósito: el
    scope se declara en el sitio de llamada, así que ponerlo en cada ruta lo
    volvería un detalle que alguien puede olvidar en la ruta 96. Acá es
    imposible equivocarse: `get_db` ya no es un generador —no tiene teardown
    propio— y todo el que lo pida hereda el orden correcto sin escribir nada.

    **Cambia el manejo de errores, y es deliberado.** Si el commit falla, ahora
    la excepción sale antes de emitir la respuesta y el cliente recibe un 500.
    Antes recibía el `201` con el id de una fila que no existía, y la excepción
    se perdía en el log del servidor. Está cubierto por
    `tests/unit/test_commit_antes_de_la_respuesta.py`, que verifica el orden
    contra `http.response.start` (no con un `sleep`).
    """
    return session


def require_role(*allowed_roles: str):
    """Dependency factory que exige al menos uno de los roles."""

    async def checker(user: User = Depends(get_current_user)) -> User:
        if not user.roles.intersection(allowed_roles):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Se requiere uno de los roles: {', '.join(allowed_roles)}",
            )
        return user

    return checker
