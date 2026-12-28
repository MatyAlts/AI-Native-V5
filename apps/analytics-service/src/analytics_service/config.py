"""Configuración del servicio analytics-service."""

from functools import lru_cache
from typing import Self

from platform_observability.arranque import exigir_configuracion
from platform_observability.identidad_servicios import AjustesIdentidadServicios
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SALT_DE_DESARROLLO = "default_dev_salt_change_in_production_please"
# Valores de ejemplo del repositorio: solo para desarrollo (el segundo es el de
# `.env.example`).
SALTS_PUBLICAS = frozenset({SALT_DE_DESARROLLO, "dev_salt_change_in_production_min_16_chars"})
LARGO_MINIMO_SALT = 16


class Settings(AjustesIdentidadServicios, BaseSettings):
    """Settings leídas de env + .env con validación."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Service
    service_name: str = "analytics-service"
    service_port: int = 8005
    # Default `production`: si nadie declara el entorno se valida la configuracion
    # (ver `_configuracion_segura`). Desarrollo local lo declara explicito.
    environment: str = Field(default="production")
    log_level: str = Field(default="info")
    log_format: str = Field(default="json")

    # CORS — default vacio: solo el api-gateway llama server-to-server
    # (sin Origin header). Para exposicion publica, setear CORS_ORIGINS
    # explicito via env. Wildcard "*" prohibido por audit de seguridad.
    cors_origins: list[str] = Field(default_factory=list)

    # Observability
    otel_endpoint: str = Field(default="http://127.0.0.1:4317")
    sentry_dsn: str = Field(default="")

    # Keycloak (la mayoría de servicios valida JWT)
    keycloak_url: str = Field(default="http://127.0.0.1:8180")
    keycloak_realm: str = Field(default="demo_uni")

    # DBs externas que analytics-service LEE (no es dueño).
    # Vacío → factory cae a _StubDataSource (dev sin DBs reales).
    # Populado → usa adaptadores reales con RLS por tenant.
    ctr_store_url: str = Field(default="")
    classifier_db_url: str = Field(default="")
    # ADR-018: requerido para resolver Episode.problema_id → TareaPractica.template_id
    # en /student/{id}/cii-evolution-longitudinal. Modo dev (vacío) salta la query.
    academic_db_url: str = Field(default="")

    # Aislamiento por comisión del análisis: si True (default prod), todo
    # endpoint scopeado por comisión exige que el caller sea docente de esa
    # comisión (usuarios_comision). Los tests unit lo ponen en False (vía
    # conftest) para no simular gateway ni sembrar membresía en la DB.
    enforce_comision_access: bool = Field(default=True)

    # Salt con la que el worker anonimiza los exports academicos.
    export_worker_salt: str = Field(default=SALT_DE_DESARROLLO)

    # ── Auth cross-service (A0.1) ────────────────────────────────────────────
    # analytics-service YA exige presencia de X-Tenant-Id / X-User-Id (sin ellos
    # 401/403), pero NO valida la FIRMA del gateway: los headers son forjables
    # por cualquiera que pegue directo al servicio interno expuesto. Este flag
    # agrega verificación de procedencia (defensa en profundidad), en línea con
    # el mismo enfoque conservador del governance-service (A0.4).
    #
    # require_gateway_signature=False (default) => NO-OP total: el runtime es
    # idéntico al actual y la validación de headers existente sigue corriendo
    # sin cambios. Necesario porque los comandos make (kappa/progression/
    # export-academic) pegan por curl directo con TOKEN=dev-token SIN firma —
    # con el flag apagado siguen andando.
    #
    # Con el flag ON, cada request a los routers analíticos debe probar
    # procedencia por UNO de dos caminos (ADEMÁS de la validación de headers):
    #   (a) firma HMAC del gateway (X-Gateway-Signature + X-Gateway-Ts sobre los
    #       headers X-User-*), verificada con gateway_shared_secret; o
    #   (b) token de service-account (X-Internal-Service-Token) que coincide con
    #       internal_service_token — allowlist para callers internos directos
    #       (ej. los comandos make en prod). Ausencia de ambos => 401.
    #
    # ORDEN DE ACTIVACIÓN (prod): primero setear el secreto/token compartido y
    # configurar a los callers legítimos (gateway firmando + curls con el token)
    # y RECIÉN DESPUÉS prender este flag, o los comandos make y dashboards se
    # caen con 401.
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
    internal_service_token: str = Field(default="")

    @model_validator(mode="after")
    def _configuracion_segura(self) -> Self:
        """Fuera de desarrollo no arranca con valores faltantes o de desarrollo."""
        problemas: list[str] = []
        for nombre in ("academic_db_url", "ctr_store_url", "classifier_db_url"):
            if not getattr(self, nombre):
                problemas.append(f"{nombre.upper()}: falta")
        if not self.enforce_comision_access:
            problemas.append("ENFORCE_COMISION_ACCESS: apagada")
        if len(self.export_worker_salt) < LARGO_MINIMO_SALT:
            problemas.append(
                f"EXPORT_WORKER_SALT: falta o tiene menos de {LARGO_MINIMO_SALT} caracteres"
            )
        elif self.export_worker_salt in SALTS_PUBLICAS:
            problemas.append("EXPORT_WORKER_SALT: falta o es un valor de ejemplo del repositorio")
        exigir_configuracion("analytics-service", self.environment, problemas)
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
