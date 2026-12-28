"""Config del ai-gateway."""

from functools import lru_cache
from typing import Self

from platform_observability.arranque import exigir_configuracion
from platform_observability.identidad_servicios import (
    AjustesIdentidadServicios,
    tiene_token_interno,
)
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(AjustesIdentidadServicios, BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_name: str = "ai-gateway"
    service_port: int = 8011
    # Sin `ENVIRONMENT` se asume produccion: desarrollo se declara a proposito
    # (`platform_observability/arranque.py`).
    environment: str = "production"
    log_level: str = "info"
    log_format: str = "json"

    # Default vacio: este servicio solo se llama server-to-server desde el
    # api-gateway (sin Origin header). Si se necesita exposicion publica,
    # setear CORS_ORIGINS explicito por env. Wildcard "*" prohibido por audit.
    cors_origins: list[str] = Field(default_factory=list)
    otel_endpoint: str = "http://127.0.0.1:4317"
    sentry_dsn: str = ""

    redis_url: str = "redis://127.0.0.1:6379/1"  # DB 1 separada del CTR

    # Provider de LLM activo. CLAUDE.md exige `mock` como default dev para que el
    # test suite y los smoke locales no requieran API keys reales. Override via
    # env var `LLM_PROVIDER=anthropic` (o el provider real que corresponda) cuando
    # haya keys configuradas.
    #
    # NOTA OpenRouter (motor global): NO cambiamos el default a `openrouter` a
    # proposito. El ruteo global por OpenRouter se logra por el MODELO namespaced
    # (`openai/gpt-4o-mini` → OpenRouter) + seguridad keyless en routes/complete.py,
    # no por flipear este default. Flipearlo (a) rompe el test suite que asume
    # `mock` y (b) seria inseguro: sin OPENROUTER_API_KEY, get_provider() devolveria
    # un OpenRouterProvider sin key que falla al primer call. Setear
    # `LLM_PROVIDER=openrouter` explicitamente sigue funcionando (rama en el factory).
    llm_provider: str = "mock"

    # Resiliencia del streaming del tutor. El modelo (ej. Gemini) puede tirar
    # 503 "model overloaded" en picos AUNQUE sea tier pago. Reintentamos la
    # llamada entera (buffereada) ante errores transitorios; si se configura un
    # `llm_fallback_model`, se prueba ese modelo después de agotar los reintentos.
    llm_stream_max_attempts: int = 3
    llm_fallback_model: str = ""  # ej. "gemini-2.0-flash" — vacío = sin fallback

    # Budgets default por tenant/feature/mes (USD)
    default_monthly_budget_usd: float = 100.0

    # Secrets (no commitear al repo; setear por env var o secret manager)
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    gemini_api_key: str = ""
    mistral_api_key: str = ""
    # OpenRouter (motor principal global, API OpenAI-compatible). Si esta vacia,
    # el ruteo namespaced cae de forma segura al provider nativo (seguridad
    # keyless, ver routes/complete.py::_resolve_provider_and_model). Los headers
    # referer/title son la atribucion que OpenRouter recomienda enviar.
    openrouter_api_key: str = ""
    openrouter_referer: str = "https://active-ia.com"
    openrouter_title: str = "AI-Native"
    # Preferencias de proveedor de OpenRouter por modelo (HU-077). JSON objeto
    # `{modelo_namespaced: {preferencias "provider" de OpenRouter}}`, por ejemplo
    # `{"deepseek/deepseek-v4.1-flash-1017": {"order": ["deepinfra"], "allow_fallbacks": false}}`.
    # Las preferencias (order, only, allow_fallbacks, quantizations, data_collection,
    # etc.) se pasan tal cual en `extra_body["provider"]`. Se lee en cada pedido:
    # vacia, modelo ausente o JSON invalido = el pedido sale sin preferencias (y
    # un JSON invalido deja un log de error, no tira el pedido).
    openrouter_provider_prefs: str = ""

    # ── BYOK (Sec 5+7 epic ai-native-completion / ADR-038-039) ──────────
    # Master key (32 bytes base64) para encriptacion AES-GCM at-rest de las
    # API keys de tenants. Generar con: `openssl rand -base64 32`. Rotacion
    # via runbook (5 steps, downtime ~30s). NO commitear al repo.
    byok_master_key: str = ""
    # Feature flag: si False, el resolver salta directo a env fallback
    # (modo dev legacy o degradado). Si True y no hay key configurada para
    # el scope, el resolver intenta env tambien.
    byok_enabled: bool = True
    # DB de academic_main donde viven byok_keys + byok_keys_usage. El
    # resolver necesita session SQLA con tenant RLS aplicado.
    academic_db_url: str = (
        "postgresql+asyncpg://academic_user:academic_pass@127.0.0.1:5432/academic_main"
    )

    # ── Auth cross-service (A0.1) ────────────────────────────────────────────
    # El ai-gateway es interno: expone SOLO `/api/v1/byok/*` via el api-gateway
    # (ADR-038/039); el LLM proxy (`/api/v1/complete`, `/stream`, `/budget`)
    # es service-to-service. Sin verificacion de procedencia, cualquiera con
    # acceso de red puede forjar los headers `X-User-Roles`/`X-Tenant-Id` y
    # (a) gestionar BYOK keys de cualquier tenant o (b) quemar budget de LLM.
    #
    # require_gateway_signature=False (default) => comportamiento actual: no se
    # exige nada. Necesario porque el tutor-service llama al LLM proxy DIRECTO
    # (`POST /api/v1/stream`, sin pasar por el gateway y sin firmar) en CADA
    # mensaje del alumno — encender enforcement por default rompe el chat.
    #
    # Con el flag ON, cada request a los endpoints protegidos debe probar
    # procedencia por UNO de dos caminos:
    #   (a) firma HMAC del gateway (X-Gateway-Signature + X-Gateway-Ts sobre los
    #       headers X-User-*), verificada con gateway_shared_secret; o
    #   (b) token de service-account (X-Internal-Service-Token) que coincide con
    #       internal_service_token — el camino del tutor-service y demas callers
    #       internos directos. Ausencia de ambos => 401.
    #
    # ORDEN DE ACTIVACIÓN (prod): primero setear el secreto/token compartido y
    # configurar a los callers legitimos (gateway firmando + tutor mandando el
    # token) y RECIÉN DESPUÉS prender este flag, o se cae el chat del tutor.
    # ANV5-AUTH-003: `require_gateway_signature` se hereda de
    # `AjustesIdentidadServicios` y sin declarar es automatico: se exige la
    # firma si hay `gateway_shared_secret` y el entorno no es de desarrollo.
    # De ahi vienen tambien los tokens por servicio emisor
    # (`internal_service_token_<emisor>`), `internal_token_solo_por_servicio`
    # y `gateway_signature_strict_startup`.
    # Transición de la firma del gateway (ANV5-AUTH-002). El gateway firma con la
    # versión 2, que cubre también el email. Con True (default) se sigue
    # aceptando la firma vieja, para desplegar los servicios antes que el
    # gateway; con firma vieja el email no se considera confiable. Pasar a
    # False cuando el gateway ya emite la versión 2.
    gateway_signature_accept_legacy: bool = Field(default=True)
    gateway_shared_secret: str = Field(default="")
    #
    # Desde ANV5-AI-002 lo de arriba vale para BYOK. El proxy de LLM exige
    # siempre `internal_service_token` (`auth.require_service_token`), con el
    # flag prendido o apagado.
    internal_service_token: str = Field(default="")

    @model_validator(mode="after")
    def _configuracion_segura(self) -> Self:
        """Fuera de desarrollo no arranca sin el token de servicio.

        El proxy de LLM (`/complete`, `/stream`, `/budget`) solo acepta ese
        token. Sin el, en desarrollo se abre a cualquiera; en produccion eso
        seria gastar la clave institucional sin saber quien pide.
        """
        problemas: list[str] = []
        if not tiene_token_interno(self):
            problemas.append(
                "INTERNAL_SERVICE_TOKEN: falta, y tampoco hay tokens por servicio "
                "(el proxy de LLM quedaria abierto a cualquiera)"
            )
        exigir_configuracion("ai-gateway", self.environment, problemas)
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
