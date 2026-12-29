"""Middleware de validación JWT del api-gateway.

Flujo por request:
  1. Rutas exentas (health, docs) y avisos de CSP → pasa sin validar
  2. Si el header Authorization está presente → valida
  3. Si NO hay Authorization pero hay X-User-Id + X-Tenant-Id y
     `dev_trust_headers=True` → pasa (solo para desarrollo local)
  4. De lo contrario → 401

Al validar exitosamente:
  - Reemplaza headers X-* con los claims del JWT (no se puede confiar en
    X-* que vengan del cliente; el gateway los setea autoritativamente)
  - Agrega X-Request-Id si no existe
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Callable

from fastapi import Request, Response
from platform_observability import sign_headers, sign_headers_v2
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from api_gateway.services.avisos_csp import es_aviso_csp
from api_gateway.services.jwt_validator import (
    JWTValidationError,
    JWTValidator,
    ValidatedPrincipal,
    extract_bearer_token,
)

logger = logging.getLogger(__name__)

# Ruta del academic-service que ata por email las asignaciones docentes.
RUTA_PERFIL_PROPIO = "/api/v1/users/me/profile"


class JWTMiddleware(BaseHTTPMiddleware):
    """Valida JWT y setea headers X-* autoritativamente downstream.

    CRÍTICO: este middleware es la única fuente de verdad de la identidad.
    Los servicios internos confían CIEGAMENTE en los headers X-* que vienen
    del api-gateway. Si este middleware se saltea o rompe, se rompe la
    autorización completa.
    """

    EXEMPT_PATHS = (
        "/",
        "/health",
        "/api/v1/health",
        "/metrics",
        "/docs",
        "/openapi.json",
        "/redoc",
    )

    def __init__(
        self,
        app,
        validator: JWTValidator | None,
        dev_trust_headers: bool = False,
        demo_user_id: str = "",
        demo_tenant_id: str = "",
        demo_user_email: str = "",
        demo_user_roles: str = "",
        demo_user_realm: str = "",
        gateway_shared_secret: str = "",
        emit_legacy_signature: bool = True,
    ) -> None:
        super().__init__(app)
        self.validator = validator
        self.dev_trust_headers = dev_trust_headers
        self.demo_user_id = demo_user_id
        self.demo_tenant_id = demo_tenant_id
        self.demo_user_email = demo_user_email
        self.demo_user_roles = demo_user_roles
        self.demo_user_realm = demo_user_realm
        # Defensa en profundidad: si está seteado, el gateway firma los
        # headers X-* de identidad (HMAC-SHA256) para que los servicios
        # internos puedan PROBAR que vienen del gateway. Vacío => no firma
        # (comportamiento legacy intacto).
        self.gateway_shared_secret = gateway_shared_secret
        # Transición (ANV5-AUTH-002): además de la firma versión 2 se sigue
        # mandando la vieja en `X-Gateway-Signature`, para que un servicio que
        # todavía corre el verificador viejo no rechace los pedidos.
        self.emit_legacy_signature = emit_legacy_signature

    async def dispatch(self, request: Request, call_next: Callable) -> Response:  # noqa: PLR0911
        path = request.url.path
        # Los avisos de CSP van aparte de EXEMPT_PATHS porque esa lista no mira
        # el método: un GET a esa ruta llegaría al proxy sin identidad validada.
        if (
            path in self.EXEMPT_PATHS
            or path.startswith("/health")
            or es_aviso_csp(request.method, path)
        ):
            return await call_next(request)

        # Intentar JWT primero
        auth_header = request.headers.get("authorization")
        principal = None

        if auth_header:
            try:
                token = extract_bearer_token(auth_header)
                if self.validator is not None:
                    principal = await self.validator.validate(token)
                elif not self.dev_trust_headers:
                    return _error_response(
                        500,
                        "JWT validator no configurado pero se recibió un token",
                    )
                # validator=None + dev_trust_headers=True → ignorar Bearer,
                # caer al fallback X-* de dev
            except JWTValidationError as e:
                return _error_response(e.status_code, str(e))

        # Fallback a headers X-* si está en modo dev
        if principal is None and self.dev_trust_headers:
            x_user_id = request.headers.get("x-user-id")
            x_tenant_id = request.headers.get("x-tenant-id")
            if x_user_id and x_tenant_id:
                # Completar realm demo si no vino desde proxy.
                if self.demo_user_realm and not request.headers.get("x-user-realm"):
                    headers = [
                        (k, v) for k, v in request.scope["headers"] if k.lower() != b"x-user-realm"
                    ]
                    headers.append((b"x-user-realm", self.demo_user_realm.encode()))
                    request.scope["headers"] = headers
                # Pasar sin modificar (dev trust)
                return await _add_request_id(request, call_next)
            if self.demo_user_id and self.demo_tenant_id:
                # Fallback demo local: inyectar X-* si proxy no los seteó.
                headers = [
                    (k, v)
                    for k, v in request.scope["headers"]
                    if k.lower()
                    not in (
                        b"x-user-id",
                        b"x-tenant-id",
                        b"x-user-email",
                        b"x-user-roles",
                    )
                ]
                headers.extend(
                    [
                        (b"x-user-id", self.demo_user_id.encode()),
                        (b"x-tenant-id", self.demo_tenant_id.encode()),
                        (b"x-user-email", self.demo_user_email.encode()),
                        (b"x-user-roles", self.demo_user_roles.encode()),
                        (b"x-user-realm", self.demo_user_realm.encode()),
                    ]
                )
                request.scope["headers"] = headers
                return await _add_request_id(request, call_next)

        if principal is None:
            return _error_response(401, "Autenticación requerida")

        # Reescribir headers X-* autoritativamente
        # (scope["headers"] es una lista de tuplas byte-encoded)
        # También se purgan los headers de firma que pudiera traer el cliente
        # (x-gateway-signature, x-gateway-signature-v2 y x-gateway-ts) y el
        # de email verificado: solo el gateway los emite.
        headers = [
            (k, v)
            for k, v in request.scope["headers"]
            if k.lower()
            not in (
                b"x-user-id",
                b"x-tenant-id",
                b"x-user-email",
                b"x-user-roles",
                b"x-user-realm",
                b"x-user-email-verified",
                b"x-gateway-signature",
                b"x-gateway-signature-v2",
                b"x-gateway-ts",
            )
        ]
        roles_str = ",".join(sorted(principal.roles))
        # Resultado ya resuelto por el validador (claim + EMAIL_VERIFIED_REQUIRED).
        email_verificado = getattr(principal, "email_verified", False) is True
        headers.extend(
            [
                (b"x-user-id", principal.user_id.encode()),
                (b"x-tenant-id", principal.tenant_id.encode()),
                (b"x-user-email", principal.email.encode()),
                (b"x-user-email-verified", b"true" if email_verificado else b"false"),
                (b"x-user-roles", roles_str.encode()),
                (b"x-user-realm", principal.realm.encode()),
            ]
        )
        # Defensa en profundidad: firmar los headers de identidad para que el
        # servicio downstream pueda probar que vienen del gateway. Solo si hay
        # secreto compartido configurado (default vacío => no firma).
        # Firma versión 2 (ANV5-AUTH-002), en `X-Gateway-Signature-V2`: cubre
        # también el email y si está verificado, así un servicio puede vincular
        # por email sabiendo que es el que validó el gateway. Mientras dure la
        # transición, `X-Gateway-Signature` lleva además la firma vieja, igual
        # que antes, para los servicios que todavía no verifican la versión 2.
        if self.gateway_shared_secret:
            ts = int(time.time())
            signature_v2 = sign_headers_v2(
                self.gateway_shared_secret,
                principal.user_id,
                principal.tenant_id,
                roles_str,
                ts,
                principal.email,
                email_verificado,
            )
            headers.extend(
                [
                    (b"x-gateway-signature-v2", signature_v2.encode()),
                    (b"x-gateway-ts", str(ts).encode()),
                ]
            )
            if self.emit_legacy_signature:
                signature = sign_headers(
                    self.gateway_shared_secret,
                    principal.user_id,
                    principal.tenant_id,
                    roles_str,
                    ts,
                )
                headers.append((b"x-gateway-signature", signature.encode()))
        request.scope["headers"] = headers

        response = await _add_request_id(request, call_next)
        self._olvidar_membresia_si_se_vinculo(request, principal, response)
        return response

    def _olvidar_membresia_si_se_vinculo(
        self, request: Request, principal: ValidatedPrincipal, response: Response
    ) -> None:
        """Tras guardar el perfil, la membresía docente se vuelve a preguntar.

        `POST /api/v1/users/me/profile` es donde el academic-service ata por
        email las asignaciones de un docente recién invitado. Con
        `DOCENTE_POR_MEMBRESIA` su primer pedido guardó «sin asignación»; sin
        descartarlo seguiría sin rol `docente` hasta que venza la caché. Con el
        flag apagado no hay nada que descartar.
        """
        membresia = getattr(self.validator, "membresia_docente", None)
        if membresia is None:
            return
        if (
            request.method == "POST"
            and request.url.path.rstrip("/") == RUTA_PERFIL_PROPIO
            and response.status_code < 400
        ):
            membresia.olvidar(principal.user_id, principal.tenant_id)


async def _add_request_id(request: Request, call_next: Callable) -> Response:
    """Inyecta X-Request-Id si no existe (ayuda a correlación en logs)."""
    request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
    response = await call_next(request)
    response.headers["x-request-id"] = request_id
    return response


def _error_response(status_code: int, detail: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"detail": detail},
        headers={"WWW-Authenticate": "Bearer"} if status_code == 401 else {},
    )
