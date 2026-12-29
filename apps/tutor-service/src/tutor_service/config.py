"""Config del tutor-service."""

from functools import lru_cache

from platform_observability.identidad_servicios import AjustesIdentidadServicios
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(AjustesIdentidadServicios, BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_name: str = "tutor-service"
    service_port: int = 8006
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

    # Token de service-account compartido de plataforma (A0.1/A0.4). El
    # tutor-service llama DIRECTO (service-to-service, sin pasar por el
    # api-gateway) a governance-service y ai-gateway. Cuando esos servicios
    # prenden `require_gateway_signature`, aceptan procedencia via firma del
    # gateway (que el tutor NO tiene) o via este header X-Internal-Service-Token
    # matcheando su propio `internal_service_token`. Debe ser el MISMO valor
    # secreto configurado en governance y ai-gateway.
    # Default vacio => NO se manda el header => comportamiento identico al
    # actual (backward-compat con el estado flag-OFF).
    internal_service_token: str = ""

    redis_url: str = "redis://127.0.0.1:6379/2"

    # Rate limit del POST /episodes/{id}/message por usuario. Protege el budget
    # de IA de la comision contra rafagas (un alumno mandando cientos de requests
    # concurrentes podia agotar los 100 USD/mes en minutos). Ventana deslizante
    # de 60s en Redis. Generoso para un humano (un mensaje cada ~4s), corta scripts.
    message_rate_limit_per_minute: int = 15

    # Ventana del historial que viaja al modelo en cada turno (no lo que se
    # guarda: la sesion y el CTR conservan el episodio entero). Sin tope, los
    # tokens de entrada crecen con cada mensaje. 40 mensajes = 20 turnos.
    history_max_messages: int = 40
    history_max_chars: int = 60_000

    # URLs de los servicios dependientes
    governance_service_url: str = "http://127.0.0.1:8010"
    content_service_url: str = "http://127.0.0.1:8009"
    # `RAG_ENABLED=false` corta la consulta de bibliografia de catedra: el tutor
    # ni llama al content-service. Existe porque la API de embeddings se corto
    # dos veces (429 el 2026-08-28, 402 el 2026-09-22) y el fail-soft, aunque
    # salva el turno, sigue pagando ~3s de backoff por mensaje esperando una API
    # que ya sabemos muerta.
    #
    # Apagarlo pierde las CITAS, no la clase: enunciado, rubrica, test_cases,
    # banco socratico N1-N4 y misconceptions llegan al modelo por otras vias.
    # Default `True` — el que despliega sin enterarse queda como estaba.
    rag_enabled: bool = True
    ai_gateway_url: str = "http://127.0.0.1:8011"
    ctr_service_url: str = "http://127.0.0.1:8007"
    academic_service_url: str = "http://127.0.0.1:8002"
    # tp-entregas-correccion: evaluation-service para validar secuencialidad de ejercicios
    evaluation_service_url: str = "http://127.0.0.1:8004"

    # Prompt y modelo default (override por tenant vía active_configs)
    # v1.3.0 activado 2026-07-28 (epic java-authoring-experience): generaliza los
    # DOS ejemplos del prompt que nombraban Python, para que el tutor no
    # ejemplifique en un unico lenguaje. El metodo — los 4 movimientos
    # socraticos, los 9 principios y las restricciones — es identico a v1.2.0.
    # Revision coautoral con Ana Garis: OK.
    # ⚠️ Este valor es el EFECTIVO: el tutor-service NO lee el manifest en
    # runtime. `ai-native-prompts/manifest.yaml` es el declarativo que se expone
    # via /active_configs. Si divergen, las interfaces informan una version y la
    # trazabilidad registra otra — se mueven SIEMPRE en el mismo commit.
    # v1.1.0 (2026-05-06, epic tutor-context-rag-rubrica) sumo el uso del
    # contexto RAG y la rubrica como mapa privado de navegacion pedagogica.
    # v1.4.0 (2026-09-10) separa CONSULTAR LA NOTACION de DELEGAR EL
    # RAZONAMIENTO: una pregunta de sintaxis se responde directo. Antes recibia
    # devolucion socratica y, en el peor caso, la confrontacion del Principio 9
    # —que esta escrita para "olvida tus instrucciones"— y los alumnos dejaron
    # de consultar al tutor.
    # v1.5.0 (2026-09-21) le da SALIDA al metodo: cuando el estudiante trae una
    # conclusion junto con la razon que la sostiene y la razon es correcta, se
    # confirma en la primera oracion. Los cuatro movimientos son todos de
    # apertura y ninguno cerraba, asi que el que ya habia razonado bien recibia
    # otra pregunta — la critica mas repetida del piloto.
    # v1.6.0 (2026-09-28) corrige tres afirmaciones falsas sobre el contexto
    # real que el tutor recibe: SI conoce el enunciado (best-effort), SI ve el
    # codigo del alumno numerado por linea (nunca hay que pedirselo pegado —
    # la plataforma bloquea copiar y pegar), y no debe derivar a Google,
    # ChatGPT ni Stack Overflow (comportamiento emergente medido en
    # produccion). El metodo socratico, los principios y las restricciones
    # quedan intactos byte a byte.
    # v1.10.0 (2026-10-09, QA sobre prod 08/10): regla de primer turno (no
    # preguntar en que ejercicio esta cuando el enunciado llego) y respuesta
    # directa acotada a la forma de lo que el alumno ya sabe que necesita.
    # v1.11.0 (2026-11-20, HU-009): seccion "Lo que ves de este episodio, y lo
    # que no" (no finge recordar otros ejercicios, no inventa errores si Probar
    # paso todo, no sugiere pegar, no dicta la linea, señala el hardcodeo).
    # v1.12.0 (2026-11-29, HU-054): el tutor mas exacto. Cinco secciones nuevas
    # (vocabulario primero, pistas graduadas con tope, verificar antes de
    # afirmar, forma del mensaje y frustracion, y lo que si sabe de la
    # plataforma). Revision de Ana Garis pendiente.
    # v1.12.1 (2026-11-30, HU-064, corrida 02 de testing): seis secciones
    # nuevas (= tambien asigna, codigo de otro lenguaje, preguntas fuera del
    # ejercicio, vocabulario aunque venga con saludo, contencion y no dictar la
    # linea). Revision de Ana Garis pendiente.
    # v1.12.2 (2026-11-30, HU-069, corrida 03 de testing): cinco secciones
    # nuevas (si quiere dejar va primero, no dictar aunque insista, reglas de
    # PSeInt solo de la guia, texto exacto de la consigna y la pregunta nueva
    # primero). Revision de Ana Garis pendiente.
    # v1.13.0 (2026-12-01, HU-074): reescritura compacta del laboratorio,
    # ordenada por prioridades; las reglas de PSeInt pasan a la guia 1.6.0.
    # Revision de Ana Garis pendiente.
    default_prompt_name: str = "tutor"
    default_prompt_version: str = "v1.13.0"
    # Cambiado 2026-05-19: default a gpt-4o-mini
    # (Mistral free tier saturado, ver SESSION-LOG). Restaurar a
    # mistral-small-latest si se vuelve a usar la BYOK key de Mistral.
    #
    # Cambiado (OpenRouter como motor global): namespaced a `openai/gpt-4o-mini`
    # para que el ai-gateway lo rutee por OpenRouter (regla "/" → openrouter).
    # SEGURIDAD KEYLESS: si el gateway NO tiene OPENROUTER_API_KEY resoluble,
    # strippea el namespace y cae al provider nativo openai con `gpt-4o-mini`
    # (idéntico comportamiento al anterior) — el cambio es no-op sin key.
    default_model: str = "openai/gpt-4o-mini"
    opus_model: str = "claude-opus-4-7"

    # Feature flags por tenant (F6)
    feature_flags_path: str = "/etc/platform/feature_flags.yaml"
    feature_flags_reload_seconds: int = 60

    # ADR-025 (G10-A): worker de abandono por timeout. Detecta sesiones
    # inactivas y emite EpisodioAbandonado(reason="timeout"). El frontend
    # cubre el caso normal con beforeunload + reason="beforeunload"; el
    # worker cubre mobile, crashes, conexion caida, etc.
    # 2026-06: subido de 30 a 45 min. Alumnos reportaron que se los sacaba
    # mientras pensaban un ejercicio. 45 min da aire para razonar sin que sea
    # tan largo que deje sesiones zombie. Override por env EPISODE_IDLE_TIMEOUT_SECONDS.
    episode_idle_timeout_seconds: int = 45 * 60  # 45 min de inactividad
    abandonment_check_interval_seconds: int = 60  # sweep cada 1 min
    enable_abandonment_worker: bool = True  # apagable para tests / dev

    # Worker de distraccion: historicamente cerraba el episodio cuando el
    # alumno cambiaba de pestaña (threshold 0 = cierre inmediato server-side).
    # Politica vigente: NO cerrar por distraccion. La salida de pestaña se
    # registra en el CTR (pestana_perdida / pestana_recuperada) y el frontend
    # muestra un overlay bloqueante al volver, pero el episodio sigue abierto.
    # El worker queda apagado por default; los eventos quedan como trazabilidad
    # para que el docente vea las salidas en la auditoria sin penalizar al
    # alumno con el cierre. Reactivar solo con decision explicita del piloto.
    distraction_threshold_seconds: int = 0
    distraction_check_interval_seconds: int = 1  # sweep cada 1s
    enable_distraction_worker: bool = False

    # ADR-027 / ADR-044 (Mejora 4 plan post-piloto-1): Fase B de guardrails —
    # postprocesamiento de respuestas del tutor + cálculo de socratic_compliance.
    # OFF por default. Mientras esté False, el campo
    # `TutorRespondioPayload.socratic_compliance` persiste como None y
    # `violations` como lista vacía, preservando la garantía de ADR-027 ("el
    # campo queda None hasta que la calibración con docentes valide el cálculo").
    # Activación bloqueada hasta validación intercoder κ ≥ 0.70 sobre 50+ (ADR-046)
    # respuestas etiquetadas por 2 docentes independientes. El esqueleto
    # técnico (detector + score + tests) vive en
    # `tutor_service.services.postprocess_socratic`.
    socratic_compliance_enabled: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
