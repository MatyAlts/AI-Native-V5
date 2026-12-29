"""Configuración del content-service."""

import os
from functools import lru_cache
from typing import Self

from platform_observability.arranque import exigir_configuracion
from platform_observability.identidad_servicios import AjustesIdentidadServicios
from platform_ops.storage import es_credencial_de_relleno
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(AjustesIdentidadServicios, BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_name: str = "content-service"
    service_port: int = 8009
    # Default `production`: si nadie declara el entorno se valida la configuracion
    # (ver `_configuracion_segura`). Desarrollo local lo declara explicito.
    environment: str = Field(default="production")
    log_level: str = "info"
    log_format: str = "json"

    # CORS — default vacio: solo el api-gateway llama server-to-server
    # (sin Origin header). Para exposicion publica, setear CORS_ORIGINS
    # explicito via env. Wildcard "*" prohibido por audit de seguridad.
    cors_origins: list[str] = Field(default_factory=list)
    otel_endpoint: str = "http://127.0.0.1:4317"
    sentry_dsn: str = ""

    keycloak_url: str = "http://127.0.0.1:8180"
    keycloak_realm: str = "demo_uni"

    # Defensa en profundidad cross-service (firma HMAC del gateway).
    # Cuando se exige, el gateway tiene que haber firmado los headers de
    # identidad (X-Gateway-Signature + X-Gateway-Ts) con gateway_shared_secret;
    # firma ausente o inválida => 401, salvo un token interno válido.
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
    gateway_signature_accept_legacy: bool = True
    gateway_shared_secret: str = ""
    # Token de service-account (`INTERNAL_SERVICE_TOKEN`, mismo valor en todos
    # los servicios). Con `require_gateway_signature` ON, las llamadas directas
    # de otros servicios (sin firma del gateway) se aceptan si lo traen; y este
    # servicio lo manda en las que hace. Vacío => ese camino queda apagado.
    internal_service_token: str = ""

    # academic-service: dice en qué comisiones es docente quien sube material
    # (`services/academic_client.py`). Sin ella no se puede subir: 503.
    academic_service_url: str = ""

    # Base dedicada: content_db (ADR-003). La tabla `materiales` + `chunks` viven acá,
    # NO en academic_main (el comentario anterior apuntaba a una decisión stale —
    # las migraciones de content-service efectivamente crean en content_db, verificable
    # con `docker exec platform-postgres psql -U postgres -d content_db -c "\dt"`).
    # El fallback default asume dev local con los users que crea setup-dev-permissions.sh.
    content_db_url: str = Field(
        default="postgresql+asyncpg://content_user:content_pass@127.0.0.1:5432/content_db"
    )
    db_echo: bool = False

    # Storage
    s3_endpoint: str = "http://127.0.0.1:9000"
    s3_access_key: str = "minioadmin"
    s3_secret_key: str = "minioadmin"
    s3_bucket_materials: str = "materials"

    # Topes de la ingesta (`services/topes.py`). Sin ellos un archivo decide
    # cuánta memoria usa el servicio y cuántos embeddings se pagan (uno por
    # chunk, con la clave institucional).
    # ZIP de código: cuántos archivos de código, cuánto ocupan descomprimidos en
    # total y cuánto cada uno.
    zip_max_archivos: int = Field(default=200, ge=1)
    zip_max_bytes_total: int = Field(default=20 * 1024 * 1024, ge=1)
    zip_max_bytes_por_archivo: int = Field(default=1024 * 1024, ge=1)
    # Chunks por material. Un chunk de prosa son unos 2000 caracteres.
    max_chunks_por_material: int = Field(default=2000, ge=1)
    # Subidas por usuario en 24 horas. La supervisión no tiene cuota.
    max_subidas_por_dia: int = Field(default=20, ge=1)

    @model_validator(mode="after")
    def _configuracion_segura(self) -> Self:
        """Fuera de desarrollo no arranca con valores faltantes o de desarrollo."""
        problemas: list[str] = []
        if self.content_db_url in ("", type(self).model_fields["content_db_url"].default):
            problemas.append("CONTENT_DB_URL: falta o es la de desarrollo")
        if not self.academic_service_url:
            problemas.append("ACADEMIC_SERVICE_URL: falta")
        # `build_storage` usa S3 salvo que STORAGE diga `mock`, tambien si falta.
        if os.environ.get("STORAGE", "").lower() != "mock":
            for nombre in ("s3_access_key", "s3_secret_key"):
                if es_credencial_de_relleno(getattr(self, nombre)):
                    problemas.append(
                        f"{nombre.upper()}: falta, es la de fabrica de MinIO o es de ejemplo"
                    )
        exigir_configuracion("content-service", self.environment, problemas)
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
