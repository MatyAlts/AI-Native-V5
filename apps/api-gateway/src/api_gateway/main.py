"""api-gateway: entrada única con JWT validation, rate limit y proxy."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import redis.asyncio as redis
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi.errors import RateLimitExceeded

from api_gateway.config import settings
from api_gateway.middleware import (
    JWTMiddleware,
    RateLimitMiddleware,
    UserRateLimitMiddleware,
    user_rate_limit_exceeded_handler,
    user_rate_limiter,
)
from api_gateway.observability import setup_observability
from api_gateway.routes import health, proxy
from api_gateway.services import JWTValidator, JWTValidatorConfig
from api_gateway.services.jwt_validator import ClerkJWTValidator

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    setup_observability(app)
    # HTTP client compartido de larga vida para el proxy (P-3). Se crea UNA vez
    # al startup y se reusa en cada request (streaming y buffered) para no pagar
    # una connection pool nueva por request. `limits` acota keepalive + techo
    # concurrente hacia los servicios downstream. Se cierra en el shutdown.
    app.state.http_client = httpx.AsyncClient(
        timeout=settings.proxy_client_timeout_seconds,
        limits=httpx.Limits(
            max_keepalive_connections=settings.proxy_max_keepalive_connections,
            max_connections=settings.proxy_max_connections,
        ),
    )
    try:
        yield
    finally:
        await app.state.http_client.aclose()


app = FastAPI(
    title="api-gateway",
    description="Entrada única de la plataforma — JWT + rate limit + proxy",
    version="0.1.0",
    lifespan=lifespan,
    # SAFETY: /docs, /redoc y /openapi.json apagados por default (enable_docs=False).
    # En prod exponen esquemas y rutas internas; activar solo en dev via ENABLE_DOCS=true.
    docs_url="/docs" if settings.enable_docs else None,
    redoc_url="/redoc" if settings.enable_docs else None,
    openapi_url="/openapi.json" if settings.enable_docs else None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── JWT validation (F5) ─────────────────────────────────────────────
# El validator se construye solo si hay issuer configurado. Si no, el
# middleware corre en modo dev_trust_headers (acepta X-* tal cual vienen).
_jwt_validator: JWTValidator | None = None
if settings.jwt_issuer:
    _validator_config = JWTValidatorConfig(
        issuer=settings.jwt_issuer,
        audience=settings.jwt_audience,
        jwks_uri=settings.jwt_jwks_uri,
        jwks_cache_ttl_seconds=settings.jwt_jwks_cache_ttl,
        email_verified_claim=settings.jwt_email_verified_claim,
        email_verified_required=settings.email_verified_required,
    )
    if not settings.email_verified_required:
        logger.warning(
            "EMAIL_VERIFIED_REQUIRED apagado: un token sin el claim '%s' se toma como "
            "email verificado. Agregar el claim en el proveedor de identidad y prenderlo.",
            settings.jwt_email_verified_claim,
        )
    if settings.auth_provider == "clerk":
        _jwt_validator = ClerkJWTValidator(
            config=_validator_config,
            fixed_tenant_id=settings.demo_tenant_id,
            base_roles=frozenset(
                r.strip() for r in settings.clerk_base_roles.split(",") if r.strip()
            ),
            admin_emails=frozenset(
                e.strip().lower() for e in settings.clerk_admin_emails.split(",") if e.strip()
            ),
        )
    else:
        _jwt_validator = JWTValidator(config=_validator_config)


def instalar_auth_y_rate_limit(
    target: FastAPI,
    *,
    jwt_options: dict[str, Any],
    rate_limit_redis: Any,
    user_rate_limit_enabled: bool,
) -> None:
    """Registra el JWTMiddleware y los dos rate limiters en el orden correcto.

    En Starlette el ÚLTIMO `add_middleware` queda MÁS AFUERA y corre primero.
    Por eso los limitadores se registran ANTES que el JWT: así corren DESPUÉS
    de él y leen el `X-User-Id` que el JWT ya reescribió con el token validado.
    Así el cupo de cada usuario depende solo de su token: los headers X-* que
    manda el cliente no entran en la cuenta.

    Orden resultante, de afuera hacia adentro: JWT → por usuario → Redis.
    Las requests sin autenticar se cortan con 401 antes de contar.
    """
    # ── Rate limit (F4) ─────────────────────────────────────────────
    target.add_middleware(RateLimitMiddleware, redis_client=rate_limit_redis)

    # ── Rate limit por usuario (slowapi, in-memory) ─────────────────
    # Cap adicional contra runaway clients (ej. useEffect en loop). Por
    # `X-User-Id` del token; 100/min default; solo `/api/v1/*`.
    # Queda OFF cuando `rate_limit_enabled=False` (útil en tests).
    if user_rate_limit_enabled:
        target.state.limiter = user_rate_limiter
        target.add_exception_handler(RateLimitExceeded, user_rate_limit_exceeded_handler)
        target.add_middleware(UserRateLimitMiddleware)

    # ── JWT (F5): registrado último => corre primero ────────────────
    target.add_middleware(JWTMiddleware, **jwt_options)


_rate_limit_redis = redis.from_url(
    settings.rate_limit_redis_url,
    decode_responses=True,
    # Resiliencia (FIX-20): el rate limit no debe romperse por una conexión colgada.
    health_check_interval=30,
    retry_on_timeout=True,
    socket_keepalive=True,
)

instalar_auth_y_rate_limit(
    app,
    jwt_options={
        "validator": _jwt_validator,
        "dev_trust_headers": settings.dev_trust_headers,
        "demo_user_id": settings.demo_user_id,
        "demo_tenant_id": settings.demo_tenant_id,
        "demo_user_email": settings.demo_user_email,
        "demo_user_roles": settings.demo_user_roles,
        "demo_user_realm": settings.demo_user_realm,
        "gateway_shared_secret": settings.gateway_shared_secret,
    },
    rate_limit_redis=_rate_limit_redis,
    user_rate_limit_enabled=settings.rate_limit_enabled,
)

app.include_router(health.router)
app.include_router(health.api_router)
app.include_router(proxy.router)


@app.get("/")
async def root() -> dict[str, str]:
    return {
        "service": "api-gateway",
        "version": "0.1.0",
        "status": "operational",
    }
