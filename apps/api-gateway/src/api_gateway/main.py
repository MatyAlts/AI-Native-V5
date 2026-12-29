"""api-gateway: entrada única con JWT validation, rate limit y proxy."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi.errors import RateLimitExceeded

from api_gateway.config import settings
from api_gateway.middleware import (
    IPRateLimitMiddleware,
    JWTMiddleware,
    RateLimitMiddleware,
    UserRateLimitMiddleware,
    user_rate_limit_exceeded_handler,
    user_rate_limiter,
)
from api_gateway.observability import setup_observability
from api_gateway.routes import avisos_csp, health, proxy
from api_gateway.services import JWTValidator, JWTValidatorConfig
from api_gateway.services.avisos_csp import ReenvioAvisosCsp
from api_gateway.services.jwt_validator import ClerkJWTValidator
from api_gateway.services.membresia_docente import MembresiaDocente, MembresiaDocenteConfig
from api_gateway.services.rate_limit import RateLimiter
from api_gateway.services.redis_con_pausa import RedisConPausa, crear_redis_rate_limit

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
        if _membresia_docente is not None:
            await _membresia_docente.aclose()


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
# ANV5-AUTH-001: solo existe con `DOCENTE_POR_MEMBRESIA` prendida y Clerk.
_membresia_docente: MembresiaDocente | None = None
if settings.jwt_issuer:
    _validator_config = JWTValidatorConfig(
        issuer=settings.jwt_issuer,
        audience=settings.jwt_audience,
        jwks_uri=settings.jwt_jwks_uri,
        jwks_cache_ttl_seconds=settings.jwt_jwks_cache_ttl,
        jwks_min_refresh_interval_seconds=settings.jwt_jwks_min_refresh_interval,
        jwks_unknown_kid_ttl_seconds=settings.jwt_jwks_unknown_kid_ttl,
        jwks_unknown_kid_max_entries=settings.jwt_jwks_unknown_kid_max,
        email_verified_claim=settings.jwt_email_verified_claim,
        email_verified_required=settings.email_verified_required,
    )
    if not settings.email_verified_required:
        logger.warning(
            "EMAIL_VERIFIED_REQUIRED apagado: un token sin el claim '%s' se toma como "
            "email verificado. Agregar el claim en el proveedor de identidad y prenderlo.",
            settings.jwt_email_verified_claim,
        )
    if settings.docente_por_membresia and settings.auth_provider != "clerk":
        logger.warning(
            "DOCENTE_POR_MEMBRESIA prendida sin AUTH_PROVIDER=clerk: no tiene efecto, "
            "los roles salen del token."
        )
    if settings.auth_provider == "clerk":
        if settings.docente_por_membresia:
            _membresia_docente = MembresiaDocente(
                MembresiaDocenteConfig(
                    academic_service_url=settings.academic_service_url,
                    internal_service_token=settings.internal_service_token,
                    ttl_seconds=settings.docente_membresia_cache_ttl,
                    stale_seconds=settings.docente_membresia_stale,
                    max_entries=settings.docente_membresia_cache_max,
                    timeout_seconds=settings.docente_membresia_timeout,
                    pausa_tras_fallo_seconds=settings.docente_membresia_pausa_tras_fallo,
                )
            )
            logger.info("DOCENTE_POR_MEMBRESIA prendida: el rol docente sale de la membresia")
        _jwt_validator = ClerkJWTValidator(
            config=_validator_config,
            fixed_tenant_id=settings.demo_tenant_id,
            base_roles=frozenset(
                r.strip() for r in settings.clerk_base_roles.split(",") if r.strip()
            ),
            admin_emails=frozenset(
                e.strip().lower() for e in settings.clerk_admin_emails.split(",") if e.strip()
            ),
            membresia_docente=_membresia_docente,
        )
    else:
        _jwt_validator = JWTValidator(config=_validator_config)


def instalar_auth_y_rate_limit(
    target: FastAPI,
    *,
    jwt_options: dict[str, Any],
    rate_limit_redis: Any,
    user_rate_limit_enabled: bool,
    ip_rate_limit_per_minute: int = 0,
    trusted_proxy_count: int = 0,
    user_rate_limit_shared: bool = False,
) -> None:
    """Registra el JWTMiddleware y los rate limiters en el orden correcto.

    En Starlette el ÚLTIMO `add_middleware` queda MÁS AFUERA y corre primero.
    Por eso los limitadores se registran ANTES que el JWT: así corren DESPUÉS
    de él y leen el `X-User-Id` que el JWT ya reescribió con el token validado.
    Así el cupo de cada usuario depende solo de su token: los headers X-* que
    manda el cliente no entran en la cuenta.

    Orden resultante, de afuera hacia adentro: por IP → JWT → por usuario →
    Redis. Las requests sin autenticar se cortan con 401 antes de contar en
    los dos limitadores por usuario; el límite por IP es el único que corre
    antes del JWT y cuenta también esos pedidos (ANV5-GW-002).
    """
    # ── Rate limit (F4) ─────────────────────────────────────────────
    target.add_middleware(RateLimitMiddleware, redis_client=rate_limit_redis)

    # ── Rate limit por usuario (slowapi) ────────────────────────────
    # Cap adicional contra runaway clients (ej. useEffect en loop). Por
    # `X-User-Id` del token; 100/min default; solo `/api/v1/*`.
    # Queda OFF cuando `rate_limit_enabled=False` (útil en tests).
    if user_rate_limit_enabled:
        target.state.limiter = user_rate_limiter
        target.add_exception_handler(RateLimitExceeded, user_rate_limit_exceeded_handler)
        # Con varios procesos el contador en memoria no alcanza: va a Redis.
        shared_limiter = (
            RateLimiter(rate_limit_redis, key_prefix="ratelimit-user")
            if user_rate_limit_shared
            else None
        )
        target.add_middleware(UserRateLimitMiddleware, shared_limiter=shared_limiter)

    # ── JWT (F5): registrado último => corre primero ────────────────
    target.add_middleware(JWTMiddleware, **jwt_options)

    # ── Límite por IP: registrado después del JWT => corre antes ────
    # Mismo contador en Redis y misma política ante su caída que el límite
    # por path. Con 0 no se instala.
    if ip_rate_limit_per_minute > 0:
        target.add_middleware(
            IPRateLimitMiddleware,
            redis_client=rate_limit_redis,
            max_per_minute=ip_rate_limit_per_minute,
            trusted_proxy_count=trusted_proxy_count,
        )


# Resiliencia (FIX-20): un Redis que no responde no debe frenar los pedidos.
_rate_limit_redis = RedisConPausa(
    crear_redis_rate_limit(
        settings.rate_limit_redis_url, settings.rate_limit_redis_timeout_seconds
    ),
    pausa_segundos=settings.rate_limit_redis_pausa_tras_fallo_seconds,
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
        "emit_legacy_signature": settings.gateway_emit_legacy_signature,
    },
    rate_limit_redis=_rate_limit_redis,
    user_rate_limit_enabled=settings.rate_limit_enabled,
    ip_rate_limit_per_minute=settings.rate_limit_ip_per_minute,
    trusted_proxy_count=settings.trusted_proxy_count,
    user_rate_limit_shared=settings.web_concurrency > 1,
)

app.state.avisos_csp = ReenvioAvisosCsp(
    dsn=settings.csp_avisos_sentry_dsn,
    redis=_rate_limit_redis,
    max_por_minuto=settings.csp_avisos_max_por_minuto,
)

app.include_router(health.router)
app.include_router(health.api_router)
app.include_router(avisos_csp.router)  # antes del proxy, que atrapa todo /api/
app.include_router(proxy.router)


@app.get("/")
async def root() -> dict[str, str]:
    return {
        "service": "api-gateway",
        "version": "0.1.0",
        "status": "operational",
    }
