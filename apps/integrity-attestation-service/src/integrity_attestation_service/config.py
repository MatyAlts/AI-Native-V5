"""Config del integrity-attestation-service.

ADR-021 — registro externo auditable. La separacion dev/produccion es central:
- Dev: clave Ed25519 de juguete commiteada al repo en `dev-keys/`. Permite que
  `make test` y el dev loop funcionen sin claves reales ni red.
- Produccion (piloto UTN): clave generada por director de informatica UTN,
  vive en infraestructura institucional separada del cluster del piloto. Si la
  pubkey activa coincide con la dev key y `environment` no es `development` ni
  `test`, el servicio rechaza arrancar (failsafe contra deploy accidental con clave de juguete).
"""

from functools import lru_cache
from pathlib import Path

from platform_observability.identidad_servicios import AjustesIdentidadServicios
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(AjustesIdentidadServicios, BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_name: str = "integrity-attestation-service"
    service_port: int = 8012
    # Sin `ENVIRONMENT` se asume produccion: desarrollo se declara a proposito
    # (`ENVIRONMENT=development`).
    environment: str = "production"
    log_level: str = "info"
    log_format: str = "json"

    # CORS — default vacio: solo el api-gateway llama server-to-server
    # (sin Origin header). Para exposicion publica, setear CORS_ORIGINS
    # explicito via env. Wildcard "*" prohibido por audit de seguridad.
    cors_origins: list[str] = Field(default_factory=list)
    otel_endpoint: str = "http://127.0.0.1:4317"
    sentry_dsn: str = ""

    # Bus (consumer del stream `attestation.requests`, PR 3 de G5).
    # IMPORTANTE: debe apuntar a la MISMA DB que el ctr-service (default 0)
    # para compartir el stream. En piloto, es la misma instancia Redis.
    redis_url: str = "redis://127.0.0.1:6379/0"

    # Clave Ed25519 (paths). En dev, defaults a las dev-keys del repo.
    # En piloto, override por env var ATTESTATION_PRIVATE_KEY_PATH apuntando al
    # PEM del VPS institucional.
    attestation_private_key_path: Path = Field(
        default=Path(__file__).resolve().parent.parent.parent / "dev-keys" / "dev-private.pem"
    )
    attestation_public_key_path: Path = Field(
        default=Path(__file__).resolve().parent.parent.parent / "dev-keys" / "dev-public.pem"
    )

    # Directorio donde se appendean los JSONL `attestations-YYYY-MM-DD.jsonl`.
    # Dev: ./attestations/ (gitignored). Piloto: filesystem del VPS o mount a
    # bucket institucional MinIO.
    attestation_log_dir: Path = Path("./attestations")

    # ── Auth cross-service (A0.1) ────────────────────────────────────────────
    # integrity-attestation-service es infra institucional interna (NO está en
    # el ROUTE_MAP del api-gateway), pero expone endpoints HTTP. Sin verificar
    # la *procedencia* de los headers de identidad, cualquiera con acceso de red
    # puede forjar `X-User-Roles`/`X-Tenant-Id` y — vía el POST — hacer que la
    # clave Ed25519 institucional firme y appendee al journal attestations
    # arbitrarias (episodios fabricados con firma legítima de la institución).
    #
    # require_gateway_signature=False (default) => comportamiento actual: no se
    # exige nada. El flag es un no-op total: el runtime es idéntico al de hoy.
    #
    # Con el flag ON, el POST /api/v1/attestations debe probar procedencia por
    # UNO de dos caminos:
    #   (a) firma HMAC del gateway (X-Gateway-Signature + X-Gateway-Ts sobre los
    #       headers X-User-*), verificada con gateway_shared_secret; o
    #   (b) token de service-account (X-Internal-Service-Token) que coincide con
    #       internal_service_token — para callers internos directos que no pasan
    #       por el gateway. Ausencia de ambos => 401.
    #
    # Los GET (/pubkey, /{date}) quedan ABIERTOS incluso con el flag ON: son
    # públicos por diseño (ADR-021) — la pubkey y los JSONL de hashes+firmas
    # deben ser verificables por auditores externos SIN credenciales del
    # gateway. Gatearlos rompería la verificación de terceros. El /health
    # también queda abierto (probes).
    #
    # ORDEN DE ACTIVACIÓN (prod): primero setear el secreto/token compartido y
    # configurar a los callers legítimos del POST (gateway firmando, o el caller
    # interno mandando el token) y RECIÉN DESPUÉS prender este flag.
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

    # ── MAC de los pedidos del stream (ANV5-CTR-002) ─────────────────────────
    # El stream `attestation.requests` lo puede escribir cualquier proceso con
    # acceso al Redis compartido. El ctr-service autentica cada pedido con un
    # HMAC-SHA256 (`services/request_mac.py`) y el consumer lo verifica antes de
    # firmar. La clave es la misma en los dos servicios.
    #
    # attestation_request_hmac_key vacia (default) => comportamiento anterior:
    # el consumer firma sin verificar y avisa con un WARNING al arrancar y por
    # pedido. Existe solo para poder desplegar un lado antes que el otro.
    #
    # Con la clave cargada, un pedido sin MAC o con MAC invalido va a
    # `attestation.dead` sin firmarse.
    #
    # attestation_require_request_mac=true => el consumer no arranca sin la
    # clave. Es el cierre de la transicion: pasarlo a true cuando los dos lados
    # ya tienen la clave, para que quitar la variable no devuelva el servicio
    # al modo sin autenticar.
    #
    # ORDEN DE ACTIVACION: (1) cargar la clave en el ctr-service y sus workers,
    # (2) cargarla aca y reiniciar el consumer, (3) poner
    # ATTESTATION_REQUIRE_REQUEST_MAC=true. Al reves, los pedidos del
    # ctr-service llegan sin MAC y van a la DLQ.
    attestation_request_hmac_key: str = Field(default="")
    attestation_require_request_mac: bool = Field(default=False)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
