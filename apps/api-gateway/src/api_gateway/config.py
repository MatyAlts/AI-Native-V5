"""Configuración del api-gateway."""

from functools import cached_property, lru_cache
from typing import Self

from platform_observability.arranque import exigir_configuracion
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEFAULT_CORS_ORIGINS_CSV = "http://localhost:5173,http://localhost:5174,http://localhost:5175"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_name: str = "api-gateway"
    service_port: int = 8000
    # Default `production`: si nadie declara el entorno se valida la configuracion
    # (ver `_configuracion_segura`). Desarrollo local lo declara explicito.
    environment: str = "production"
    log_level: str = "info"
    log_format: str = "json"

    # CORS — STRING (CSV), no list. Razon: pydantic-settings hace json.loads()
    # automatico sobre fields con tipo list/dict/tuple. Con env var vacia o
    # mal-formada (caso real en prod EasyPanel), eso explota con:
    #   SettingsError: error parsing value for field "cors_origins"
    #   json.decoder.JSONDecodeError: Expecting value: line 1 column 1 (char 0)
    # Workarounds via NoDecode/field_validator dependen de la version de
    # pydantic-settings y son fragiles. Solucion robusta: dejar el field como
    # str y parsearlo a list en runtime via `cors_origins_list`.
    cors_origins: str = _DEFAULT_CORS_ORIGINS_CSV

    @cached_property
    def cors_origins_list(self) -> list[str]:
        """Parse cors_origins (CSV o JSON array) a list[str]."""
        raw = (self.cors_origins or "").strip()
        if not raw:
            return [o.strip() for o in _DEFAULT_CORS_ORIGINS_CSV.split(",")]
        # Tolerar JSON array si alguien lo pone asi
        if raw.startswith("["):
            import json

            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    return [str(o) for o in parsed]
            except json.JSONDecodeError:
                pass
        # CSV (formato default y recomendado)
        return [o.strip() for o in raw.split(",") if o.strip()]

    otel_endpoint: str = "http://127.0.0.1:4317"
    sentry_dsn: str = ""

    keycloak_url: str = "http://127.0.0.1:8180"
    keycloak_realm: str = "demo_uni"

    # Service discovery (URLs de servicios downstream).
    # identity-service (ADR-041) y enrollment-service (ADR-030) deprecated y borrados.
    academic_service_url: str = "http://127.0.0.1:8002"
    evaluation_service_url: str = "http://127.0.0.1:8004"
    analytics_service_url: str = "http://127.0.0.1:8005"
    tutor_service_url: str = "http://127.0.0.1:8006"
    ctr_service_url: str = "http://127.0.0.1:8007"
    classifier_service_url: str = "http://127.0.0.1:8008"
    content_service_url: str = "http://127.0.0.1:8009"
    governance_service_url: str = "http://127.0.0.1:8010"
    ai_gateway_url: str = "http://127.0.0.1:8011"
    # 8012 = integrity-attestation-service (ADR-021), fuera del ROUTE_MAP:
    # vive en infra institucional separada y no se expone a frontends.
    execution_service_url: str = "http://127.0.0.1:8013"

    # HTTP client compartido del proxy (P-3). Un solo `httpx.AsyncClient` de
    # larga vida (creado en el lifespan) reusa la connection pool entre TODAS
    # las requests en vez de abrir una pool nueva por request (costoso: TCP +
    # TLS handshake cada vez). Los `limits` acotan cuántas conexiones mantiene
    # vivas (keepalive) y el techo total concurrente contra los servicios
    # downstream — dimensionado para el gateway fronting ~10 servicios a escala.
    proxy_client_timeout_seconds: float = 120.0
    proxy_max_keepalive_connections: int = 100
    proxy_max_connections: int = 200

    # Override para rutas legitimamente largas (ver LONG_RUNNING_ROUTES en
    # routes/proxy.py). El default de 120s cubre todo endpoint normal y no se
    # sube global a proposito: un servicio colgado retendria una conexion del
    # pool durante todo ese tiempo. El wizard IA de ejercicios genera un
    # borrador completo con UNA llamada al LLM y puede tardar minutos.
    # Tiene que quedar POR ENCIMA del timeout del backend contra el ai-gateway
    # (240s) y POR DEBAJO del timeout del cliente (300s).
    proxy_long_running_timeout_seconds: float = 270.0

    # Rate limiting (Redis-backed, por principal+path — middleware preexistente)
    rate_limit_redis_url: str = "redis://127.0.0.1:6379/4"
    # Espera por intento contra ese Redis y, tras un fallo, cuanto se deja de
    # consultarlo (ver services/redis_con_pausa.py).
    rate_limit_redis_timeout_seconds: float = Field(default=1.0, gt=0)
    rate_limit_redis_pausa_tras_fallo_seconds: float = Field(default=5.0, ge=0)

    # User-bucket rate limit (slowapi, in-memory) — protege contra runaway
    # clients (ej. useEffect en loop). Por `X-User-Id`, fallback IP. Aplica
    # solo a `/api/v1/*`. Desactivar (`rate_limit_enabled=False`) en tests.
    rate_limit_default: str = "100/minute"
    rate_limit_enabled: bool = True

    # Procesos de uvicorn (la misma variable que lee uvicorn). Con mas de uno,
    # el cupo por usuario se cuenta en Redis para que sea uno solo.
    web_concurrency: int = 1

    # Limite por IP, ANTES de validar el token (ANV5-GW-002). Cuenta todo
    # pedido, tambien el que termina en 401, con el mismo contador en Redis y
    # la misma politica que el limite por path (si Redis falla, deja pasar).
    # Es alto a proposito: un aula entera sale por la misma IP de la facultad.
    # 0 lo apaga.
    rate_limit_ip_per_minute: int = Field(default=3000, ge=0)
    # Cuantos proxies propios hay delante del gateway. La IP del cliente es la
    # que anoto el mas externo de ellos en `X-Forwarded-For`; lo que venga mas
    # a la izquierda lo escribe el cliente y no se usa. Default 2: el proxy de
    # borde y el nginx de `frontends` (despliegue con `VITE_API_URL` vacia).
    # Con el gateway publicado directo detras del proxy de borde va 1; sin
    # ningun proxy, 0 (se usa la IP de la conexion).
    trusted_proxy_count: int = Field(default=2, ge=0)

    # Tope del cuerpo de un pedido que pasa por el proxy (ANV5-GW-002). El
    # mayor cuerpo legitimo es la subida de un material (50 MiB en el
    # content-service, mas el envoltorio multipart); bulk import son 5 MiB.
    # Pasado el tope: 413, venga o no `Content-Length`.
    proxy_max_body_bytes: int = Field(default=64 * 1024 * 1024, ge=1)

    # Avisos de la politica de contenido (CSP) de los frontends: destino, el
    # mismo valor que VITE_SENTRY_DSN (no el SENTRY_DSN de este servicio), y
    # cuantos se reenvian por minuto entre todos. Vacio: no se reenvian.
    csp_avisos_sentry_dsn: str = ""
    csp_avisos_max_por_minuto: int = Field(default=60, ge=1)

    # JWT validation (F5). Si jwt_issuer está vacío, el gateway cae en
    # modo dev y acepta headers X-* tal cual vienen (solo para local).
    jwt_issuer: str = ""  # ej "http://keycloak:8080/realms/demo_uni"
    jwt_audience: str = "platform-backend"
    jwt_jwks_uri: str = (
        ""  # ej "http://keycloak:8080/realms/demo_uni/protocol/openid-connect/certs"
    )
    jwt_jwks_cache_ttl: int = 300
    # ANV5-GW-002: el JWKS se pide al proveedor como mucho una vez cada tantos
    # segundos, aunque lleguen tokens con `kid` que no esta en memoria. Un
    # `kid` que el JWKS confirmo ausente se recuerda `jwt_jwks_unknown_kid_ttl`
    # segundos (hasta `jwt_jwks_unknown_kid_max` entradas) y no dispara pedidos.
    jwt_jwks_min_refresh_interval: float = Field(default=30.0, ge=0)
    jwt_jwks_unknown_kid_ttl: float = Field(default=60.0, ge=0)
    jwt_jwks_unknown_kid_max: int = Field(default=1024, ge=0)
    # Proveedor de auth: "" o "keycloak" => validator Keycloak; "clerk" =>
    # ClerkJWTValidator (deriva user_id=uuid5(sub), email del token, tenant fijo).
    # Para activar Clerk en prod: AUTH_PROVIDER=clerk + JWT_ISSUER/JWT_JWKS_URI de
    # Clerk + (idealmente) DEV_TRUST_HEADERS=false.
    auth_provider: str = ""
    # Roles base que recibe todo usuario logueado con Clerk. La distincion real
    # docente/alumno la da usuarios_comision/inscripciones por identidad, no el token.
    clerk_base_roles: str = "estudiante,docente"
    # Emails (CSV) a los que el gateway concede rol admin (superadmin +
    # docente_admin) además del base — para entrar al panel /admin/. Se setea por
    # env CLERK_ADMIN_EMAILS. Vacío = ningún admin (comportamiento actual).
    clerk_admin_emails: str = ""
    # ANV5-AUTH-001: con True, `docente` deja de ser rol base. El gateway emite
    # los roles de `CLERK_BASE_ROLES` sin `docente` y lo agrega solo a quien
    # tiene una asignación vigente en `usuarios_comision`, que le pregunta al
    # academic-service (`services/membresia_docente.py`). Default False: los
    # roles salen igual que antes. Solo aplica con AUTH_PROVIDER=clerk. Antes
    # de prenderlo, seguir el plan de `docs/servicios/api-gateway.md`.
    docente_por_membresia: bool = False
    # Token de plataforma para las llamadas directas a otros servicios. El
    # gateway solo lo usa para preguntar la membresía docente; tiene que ser el
    # mismo `INTERNAL_SERVICE_TOKEN` del academic-service.
    internal_service_token: str = ""
    # Caché de esa respuesta, por usuario: cuánto vale, cuánto más se puede
    # usar vencida si el academic-service no contesta, y cuántas entradas.
    docente_membresia_cache_ttl: float = Field(default=60.0, ge=0)
    docente_membresia_stale: float = Field(default=120.0, ge=0)
    docente_membresia_cache_max: int = Field(default=20000, ge=0)
    # Timeout del pedido y pausa antes de reintentar después de un fallo.
    docente_membresia_timeout: float = Field(default=2.0, gt=0)
    docente_membresia_pausa_tras_fallo: float = Field(default=5.0, ge=0)
    # ANV5-AUTH-002: el email del token se usa para vincular asignaciones
    # docentes y membresías, y para el allowlist de admins. Solo sirve si está
    # verificado. `JWT_EMAIL_VERIFIED_CLAIM` es el nombre del claim (booleano)
    # que lo dice. Con el claim presente manda su valor. Con el claim AUSENTE
    # decide `EMAIL_VERIFIED_REQUIRED`: False (default) se comporta como antes
    # (el email vale) y deja un WARNING; True lo trata como no verificado.
    # Orden: agregar el claim al session token de Clerk y recién después
    # prender EMAIL_VERIFIED_REQUIRED.
    jwt_email_verified_claim: str = "email_verified"
    email_verified_required: bool = False
    # SAFETY: default False — auth via JWT obligatorio. Para dev local sin
    # Keycloak setear DEV_TRUST_HEADERS=true explicito en .env (los frontends
    # mandan X-User-Id / X-Tenant-Id / X-User-Roles via Vite proxy). En piloto-2
    # PROD esto NUNCA debe ir a True — habilitaria impersonacion sin credenciales.
    dev_trust_headers: bool = False
    # SAFETY: default False — /docs, /redoc y /openapi.json exponen la superficie
    # interna del gateway (esquemas, rutas). En prod NUNCA debe ir a True; activar
    # solo en dev local seteando ENABLE_DOCS=true explicito en .env.
    enable_docs: bool = False
    # Defensa en profundidad cross-service: secreto compartido con los
    # servicios internos para firmar (HMAC-SHA256) los headers X-* de
    # identidad que el gateway inyecta. Prueba la PROCEDENCIA de los headers
    # (vienen del gateway, no de un cliente forjando contra un servicio interno
    # expuesto) sin re-verificar el JWT aguas abajo. El gateway SIEMPRE firma
    # si este secreto está seteado; los servicios solo EXIGEN la firma cuando
    # su flag REQUIRE_GATEWAY_SIGNATURE=true. Orden de activación seguro:
    # deployar el gateway con el secreto ANTES de prender el flag en servicios.
    gateway_shared_secret: str = ""
    # Transición de la firma (ANV5-AUTH-002). La versión 2, que cubre el email,
    # viaja en `X-Gateway-Signature-V2`. Con True (default) el gateway manda
    # además la firma vieja en `X-Gateway-Signature`, igual que antes, para que
    # un servicio con el verificador viejo siga aceptando los pedidos. Pasar a
    # False al final: cuando todos los servicios están desplegados y ya tienen
    # GATEWAY_SIGNATURE_ACCEPT_LEGACY=false.
    gateway_emit_legacy_signature: bool = True
    # Fallback demo cuando dev_trust_headers=True y no llegan X-* desde proxy.
    # Deben matchear el seed oficial (`tests/e2e/smoke/_helpers.py`).
    demo_user_id: str = "b1b1b1b1-0001-0001-0001-000000000001"
    demo_tenant_id: str = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
    demo_user_email: str = "alumno@demo-uni.edu"
    demo_user_roles: str = "estudiante"
    demo_user_realm: str = "demo_uni"

    @model_validator(mode="after")
    def _configuracion_segura(self) -> Self:
        """Fuera de desarrollo no arranca aceptando identidad sin credenciales.

        El gateway es el único punto de autenticación: los servicios internos
        confían en los headers `X-*` que inyecta. Estas tres condiciones son las
        que, mal puestas, dejan que quien llama elija quién es.
        """
        problemas: list[str] = []
        if self.dev_trust_headers:
            problemas.append("DEV_TRUST_HEADERS: prendida (acepta identidad sin credenciales)")
        if not self.jwt_issuer:
            problemas.append("JWT_ISSUER: falta (sin emisor no se valida ningun token)")
        if not self.gateway_shared_secret:
            problemas.append(
                "GATEWAY_SHARED_SECRET: falta (los headers de identidad van sin firma)"
            )
        if self.docente_por_membresia and not self.internal_service_token:
            problemas.append(
                "INTERNAL_SERVICE_TOKEN: falta y DOCENTE_POR_MEMBRESIA esta prendida "
                "(sin token no se puede preguntar la membresia: nadie recibiria el rol docente)"
            )
        exigir_configuracion("api-gateway", self.environment, problemas)
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
