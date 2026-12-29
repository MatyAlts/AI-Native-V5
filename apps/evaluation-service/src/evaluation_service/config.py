"""Configuración del servicio evaluation-service."""

from functools import lru_cache

from platform_observability.identidad_servicios import AjustesIdentidadServicios
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(AjustesIdentidadServicios, BaseSettings):
    """Settings leídas de env + .env con validación."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Service
    service_name: str = "evaluation-service"
    service_port: int = 8004
    # Sin `ENVIRONMENT` se asume produccion: desarrollo se declara a proposito
    # (`ENVIRONMENT=development`).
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
    gateway_signature_accept_legacy: bool = Field(default=True)
    gateway_shared_secret: str = Field(default="")
    # Token de service-account (`INTERNAL_SERVICE_TOKEN`, mismo valor en todos
    # los servicios). Con `require_gateway_signature` ON, las llamadas directas
    # de otros servicios (sin firma del gateway) se aceptan si lo traen; y este
    # servicio lo manda en las que hace. Vacío => ese camino queda apagado.
    internal_service_token: str = Field(default="")

    # Database
    academic_db_url: str = Field(
        default="postgresql+asyncpg://academic_user:academic_pass@127.0.0.1:5432/academic_main"
    )

    # Servicios internos
    ctr_service_url: str = Field(default="http://127.0.0.1:8007")

    # ── Corrección con IA: qué motor la resuelve ────────────────────────────
    #
    # `activeia` es lo de siempre y es el DEFAULT: prender un motor nuevo por
    # omisión cambiaría notas de alumnos sin que nadie lo decida.
    #
    # `nativa` —con A, es el valor EXACTO que compara el código— corrige
    # contra `Ejercicio.rubrica` —la que el docente escribió—
    # pasando por el ai-gateway. Ver `correccion_nativa.py` para el porqué.
    correccion_motor: str = Field(default="activeia")
    ai_gateway_url: str = Field(default="http://127.0.0.1:8011")
    # Namespaced a proposito: la regla del gateway es que un modelo con "/" se
    # rutea por OpenRouter. Sin namespace se va al proveedor nativo.
    correccion_model: str = Field(default="google/gemini-2.5-flash-lite")
    # El prompt de correccion NO vive como string en el codigo: se pide
    # versionado, con su hash, igual que los del tutor.
    governance_service_url: str = Field(default="http://127.0.0.1:8010")
    execution_service_url: str = Field(default="http://127.0.0.1:8013")
    academic_service_url: str = Field(default="http://127.0.0.1:8002")

    # ── Verificación en el servidor de la entrega (ADR-066) ───────────────
    #
    # Al entregar, el servidor corre el código de cada ejercicio contra todos
    # sus casos y guarda el resultado junto al conteo que declaró el navegador.
    # Es best-effort: apagado, o con el sandbox caído, la entrega sale igual y
    # el ejercicio queda `sin_verificar`. `false` es el procedimiento de
    # apagado si la carga extra sobre el sandbox molesta.
    verificacion_servidor_enabled: bool = Field(default=True)
    # Entregas que se verifican a la vez en este proceso (cada una corre sus
    # ejercicios de a uno).
    verificacion_servidor_concurrencia: int = Field(default=2, gt=0)

    # ── Active-IA (correccion asistida) ───────────────────────────────────
    #
    # FALLA CERRADO (default `false`), mismo criterio que `execution_enabled`
    # del execution-service: prendido, esto manda codigo de alumnos a un
    # servicio externo y gasta cuota. Un default `true` encenderia eso para el
    # piloto entero en el primer deploy que no tocara el flag. Un doc no frena
    # un deploy; un default si. Es tambien el procedimiento de apagado.
    activeia_enabled: bool = Field(default=False)

    activeia_url: str = Field(default="https://api.active-ia.com/api/v1")

    # 90s y no 30: medido contra la API en vivo, `GET /pendientes/moodle` tardo
    # 25, 40 y 24 segundos en tres corridas. Con 30 fallaba una de cada tres.
    activeia_timeout_seconds: float = Field(default=90.0)

    # Master key PROPIA, no `BYOK_MASTER_KEY`: cifra passwords de cuentas de
    # terceros y no queremos ampliar el blast radius de la key de BYOK a un
    # segundo pod (design D5). 32 bytes en base64 — `openssl rand -base64 32`.
    # Vacia = las credenciales no se pueden guardar ni leer, y el endpoint lo
    # dice explicitamente en vez de fallar con un error de cifrado.
    activeia_master_key: str = Field(default="")

    # Correcciones por docente y por dia. La cuota FALLA CERRADA (503 si no se
    # puede leer el contador): cada corrida cuesta computo y dinero.
    activeia_cuota_diaria_por_docente: int = Field(default=100)

    # El sincronizador de rubricas depende de endpoints de escritura que
    # Active-IA todavia NO expone (`POST/PUT /rubricas/`), y de poder leerlas
    # de vuelta para comparar el hash — hoy `GET /rubricas/{id}` devuelve 403
    # con rol tutor.
    activeia_sync_rubricas_enabled: bool = Field(default=False)

    # Simula SOLO la escritura de rubricas, para poder construir y probar el
    # circuito entero antes de que el endpoint exista. Lo que devuelve va
    # marcado (`simulado: true`, `rubrica_id` con prefijo `MOCK-`) y cada
    # llamada se loguea en WARNING: un mock silencioso en produccion es
    # indistinguible de una integracion que anda.
    #
    # Default `false` y ademas la app se NIEGA a arrancar si esto esta
    # prendido con `environment=production` (ver `main.py`). Un flag de
    # simulacion que se puede dejar prendido en prod termina con una rubrica
    # inexistente corrigiendo entregas reales.
    activeia_mock_escritura: bool = Field(default=False)

    # Cada cuánto reconcilia correcciones huérfanas, además de la pasada del
    # arranque. Existe porque sólo con la del arranque, un deploy que reinicie
    # en menos de 6 minutos (el umbral de "huérfana") deja colgadas todas las
    # correcciones de esa ventana, sin nadie que las levante nunca.
    # 300s: la mitad del umbral, para que ninguna espere más de un ciclo largo.
    activeia_reconciliador_intervalo_s: float = Field(default=300.0)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
