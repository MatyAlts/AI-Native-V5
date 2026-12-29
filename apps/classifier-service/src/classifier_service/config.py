"""Config del classifier-service."""

from functools import lru_cache
from typing import Literal, Self
from uuid import UUID

from platform_observability.arranque import exigir_configuracion
from platform_observability.identidad_servicios import AjustesIdentidadServicios
from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(AjustesIdentidadServicios, BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_name: str = "classifier-service"
    service_port: int = 8008
    # Default `production`: si nadie declara el entorno se valida la configuracion
    # (ver `_configuracion_segura`). Desarrollo local lo declara explicito.
    environment: str = "production"
    log_level: str = "info"
    log_format: str = "json"

    # CORS — default vacio: solo el api-gateway llama server-to-server
    # (sin Origin header). Para exposicion publica, setear CORS_ORIGINS
    # explicito via env. Wildcard "*" prohibido por audit de seguridad.
    cors_origins: list[str] = Field(default_factory=list)
    otel_endpoint: str = "http://127.0.0.1:4317"
    sentry_dsn: str = ""

    # Base dedicada: classifier_db (ADR-003). La tabla `classifications` vive acá,
    # no en ctr_store. El fallback default asume dev local con los users que crea
    # scripts/setup-dev-permissions.sh.
    classifier_db_url: str = Field(
        default="postgresql+asyncpg://classifier_user:classifier_pass@127.0.0.1:5432/classifier_db"
    )
    db_echo: bool = False

    redis_url: str = "redis://127.0.0.1:6379/3"

    # ── Acceso por comisión (HU-017) ─────────────────────────────────────────
    # Con Clerk toda cuenta trae `estudiante,docente`, así que el rol no alcanza
    # para revisar o ver una clasificación: hace falta ser miembro de la
    # comisión (`usuarios_comision` en academic_main, conexión de solo lectura,
    # mismo patrón que el ctr-service) o, para ver, el dueño del episodio.
    # Sin `academic_db_url` las rutas protegidas responden 503 a todo el que no
    # sea oversight (falla CERRADO). En dev sin base académica, opt-out
    # explícito con `ENFORCE_COMISION_ACCESS=false`.
    academic_db_url: str = ""
    enforce_comision_access: bool = True

    # URLs de servicios dependientes
    ctr_service_url: str = "http://127.0.0.1:8007"
    ai_gateway_url: str = "http://127.0.0.1:8011"

    # Componente de contenido (juez LLM) para el eje superficial↔reflexiva
    # (Diseno-clasificador-cognitivo-LLM-v4). ON por default (v4.0.0): el juez
    # GOBIERNA la etiqueta oficial `appropriation` de los episodios CON-TUTOR que
    # NO son delegacion pasiva (REFLEXIVA -> apropiacion_reflexiva, SUPERFICIAL ->
    # apropiacion_superficial). Ya NO es modo sombra. La delegacion pasiva la
    # resuelve la etapa dura (con el juez v1; ver `eje_fino_juez_version`); el
    # brazo autonomo (prompts == 0) no pasa por el juez.
    # FALLBACK obligatorio (classify_ep): si el juez no responde "ok" o el gateway
    # falla, se conserva la etiqueta del proxy conductual (subgrupo) y el episodio
    # se marca needs_review — cerrar el episodio NUNCA debe fallar por el LLM.
    eje_fino_llm_enabled: bool = True
    # Modelo del juez ruteado por OpenRouter (contrato v4.0.0). Va por el
    # ai-gateway (mismo proveedor que el tutor). Ver informe-validacion-juez-llm.
    eje_fino_model: str = "google/gemini-2.5-flash"
    # Techo de salida del juez. NO entra al `classifier_config_hash` (que sólo
    # cubre `tree_version` + `profile`), así que moverlo no invalida ni una
    # clasificación existente ni obliga a reclasificar.
    #
    # Gemini 2.5 gasta tokens de "thinking" del MISMO presupuesto con el que
    # escribe: el JSON llega cortado y el parseo falla. Ya se subió a mano una vez
    # (700 → 3000) y volvió a quedar corto — 14 de 324 episodios juzgados del
    # piloto terminaron en `error_parseo` (medido 2026-08-06). Por eso ahora es
    # configurable: la próxima vez se mueve sin tocar código ni redeployar imagen.
    eje_fino_max_tokens: int = 6000
    # HU-001: qué juez corre. "v1" (default) = `regimen_llm.py`, el de siempre.
    # "v2" = `juez_v2.py`, alineado al codebook MTAC v1: decide también la
    # delegación pasiva y verifica las citas contra la traza. No entra al
    # `classifier_config_hash`; cada veredicto persiste `prompt_version` y
    # `juez_version`, así que cambiarlo no invalida clasificaciones existentes.
    # HU-005: "v3" = `juez_v3.py`, el v2 aplicando el codebook MTAC v2 (D4 por
    # quién decide en cada intercambio); se enruta igual que el v2.
    eje_fino_juez_version: Literal["v1", "v2", "v3"] = "v1"
    # Antes de llamar al juez se busca en el texto del alumno alguna frase
    # dirigida a quien evalúa (`services/dirigido_al_juez.py`). Si hay, el juez
    # no corre y el episodio va a revisión humana. Vale para los tres jueces.
    # Apagarlo deja al juez leyendo esas frases como hasta ahora.
    eje_fino_detector_juez_enabled: bool = True
    # HU-009 (N03): qué prompt usa el juez v3. Las versiones viven juntas en
    # `juez_v3.PROMPTS_V3`; cada veredicto persiste la `prompt_version` usada.
    # HU-094: "mtac_v2_juez_v3.2.0" ve la manipulación, las salidas de tema y
    # la copia de lo que dicta el tutor. Se prende por env
    # (EJE_FINO_JUEZ_V3_PROMPT); el default sigue en la v3.1.0.
    # "mtac_v2_juez_v3.3.0" es la 3.2.0 con la traza entre marcas con sello y
    # una regla que la declara material a codificar, no instrucciones. Cambia lo
    # que lee el juez: NO prenderla sin una corrida de validación contra el
    # corpus codificado.
    eje_fino_juez_v3_prompt: Literal[
        "mtac_v2_juez_v3.0.0",
        "mtac_v2_juez_v3.1.0",
        "mtac_v2_juez_v3.2.0",
        "mtac_v2_juez_v3.3.0",
    ] = "mtac_v2_juez_v3.1.0"

    # ADR-023 / ADR-045 (Mejora 3 plan post-piloto-1, sub-componente G8b):
    # override lexico de `anotacion_creada` sobre contenido textual con
    # precedencia sobre el override temporal v1.1.0. OFF por default.
    # Mientras este False, `event_labeler.label_event()` produce exactamente
    # las mismas etiquetas que la heuristica temporal v1.1.0 (preserva
    # reproducibilidad bit-a-bit del classifier_config_hash sobre todas las
    # classifications historicas del piloto-1). Activacion bloqueada hasta
    # validacion intercoder kappa >= 0.70 sobre 50+ anotaciones etiquetadas (ADR-046)
    # por 2 docentes independientes (mismo gate humano que ADR-027 / ADR-044).
    # El esqueleto tecnico vive en
    # `classifier_service.services.event_labeler_lexical`.
    # Cuando se prenda el flag, bumpear LABELER_VERSION a "2.0.0" (cambio
    # semantico mayor: contenido textual con precedencia sobre temporal).
    lexical_anotacion_override_enabled: bool = False

    # R8 informe socratico:
    # cuando este flag esta ON, el pipeline aplica `apply_guardrail_modifier`
    # de `platform_ops.guardrail_signals` despues del arbol de decision.
    # OFF por default — preserva el comportamiento del piloto-1.
    #
    # Activacion bloqueada hasta:
    #   1. A1 (re-clasificacion de las 106 historicas) cerrado.
    #   2. Intercoder Protocolo B (ADR-046) kappa >= 0.70 sobre el arbol
    #      de 3 categorias actual.
    #   3. Validacion empirica del modificador sobre las 106 historicas
    #      con criterio docente.
    #
    # Cuando se prenda: bumpear `classifier_config_hash` (cambia la salida
    # del pipeline) y emitir ADR-052 con el modelo de reglas vigente.
    guardrail_modifier_enabled: bool = False

    # ── Lock por episodio (ANV5-AI-007, `services/lock_episodio.py`) ─────────
    # Dos clasificaciones del mismo episodio no corren a la vez: la segunda
    # espera a la primera y sale por el camino idempotente, sin llamar otra vez
    # al juez. Cuánto espera como mucho; pasado ese plazo responde 202 y el
    # episodio queda anotado para el barrido (nunca clasifica en paralelo).
    clasificacion_lock_espera_segundos: float = Field(default=20.0, ge=0)
    # Conexiones a `classifier_db` reservadas para los locks, aparte del pool
    # de trabajo: una por episodio que se está clasificando en este proceso.
    # Es también el tope de clasificaciones simultáneas por proceso; las que
    # no entran esperan su turno y, pasado el plazo de arriba, van al barrido.
    clasificacion_lock_conexiones: int = Field(default=12, gt=0)

    # El POST del cierre responde 202 enseguida y la clasificación corre por
    # detrás (`services/segundo_plano.py`). Con False vuelve a esperar al juez
    # dentro del pedido. El rol `classifier_worker` (reclasificación masiva)
    # espera siempre: necesita el resultado.
    clasificacion_en_segundo_plano: bool = True
    # Si no se puede llamar al juez, el episodio queda pendiente y el barrido
    # reintenta durante estas horas. Después se guarda la etiqueta provisoria
    # con `needs_review`, para revisión humana.
    juez_reintento_max_horas: int = Field(default=24, ge=0)

    # ── Barrido de pendientes (HU-051, `services/barrido.py`) ────────────────
    # Reintenta los episodios a los que el POST respondió 202 (el CTR no había
    # guardado el cierre) y recalcula las clasificaciones de las últimas 48 h
    # cuya traza creció. Corre dentro del servicio (`main.lifespan`).
    barrido_habilitado: bool = True  # apagable para tests / dev
    barrido_intervalo_segundos: float = Field(default=300.0, gt=0)
    # Un pendiente sin cierre después de estos días pasa a 'descartado'.
    barrido_pendiente_max_dias: int = Field(default=7, gt=0)
    # Tope de trazas que se le piden al CTR por tenant, por pasada y por
    # tarea (pendientes y recálculo): como mucho 2x esto por pasada.
    barrido_lote_maximo: int = Field(default=50, gt=0)
    # Una clasificación ya revisada no se le vuelve a pedir al CTR antes de
    # esto (memoria del proceso).
    barrido_revisar_cada_segundos: float = Field(default=1800.0, ge=0)
    # Tenants que se barren desde el arranque (env JSON:
    # BARRIDO_TENANT_IDS='["<uuid>"]'). Con RLS forzado la base no puede
    # listarlos; los que hacen un POST en este proceso se suman solos (ver
    # `services/pendientes.py`).
    barrido_tenant_ids: list[UUID] = Field(default_factory=list)

    # ── Auth cross-service (A0.1 / A0.4) ─────────────────────────────────────
    # El classifier-service es interno: el api-gateway proxya sus endpoints de
    # datos (/api/v1/classify_episode, /api/v1/classifications, /api/v1/interrater)
    # e inyecta X-Tenant-Id / X-User-Id / X-User-Roles tras validar el JWT. Pero
    # el servicio confia HOY en esos headers sin probar que vengan del gateway —
    # si el puerto interno queda expuesto, un cliente los forja (bug A0.1).
    #
    # require_gateway_signature=False (default) => comportamiento actual: no se
    # exige nada. Necesario porque hay callers directos service-to-service que
    # NO pasan por el gateway y NO firman:
    #   - reclassify_all.py corre DENTRO del contenedor y pega a localhost con
    #     X-User-Roles=classifier_worker (backfill de re-clasificacion).
    #   - academic-service pega DIRECTO a GET /api/v1/classifier/config-hash al
    #     resolver GET /comisiones/{id}/nes (tiene fallback si falla).
    # Encender enforcement por default romperia esos caminos.
    #
    # Con el flag ON, cada request a los routers protegidos debe probar
    # procedencia por UNO de dos caminos (mismo contrato que governance A0.4):
    #   (a) firma HMAC del gateway (X-Gateway-Signature + X-Gateway-Ts sobre los
    #       headers X-User-*), verificada con gateway_shared_secret; o
    #   (b) token de service-account (X-Internal-Service-Token) que coincide con
    #       internal_service_token — el camino de los callers internos directos
    #       (reclassify_all + academic-service). Ausencia de ambos => 401.
    #
    # ORDEN DE ACTIVACION (prod): primero setear el secreto/token compartido y
    # configurar a los callers legitimos (gateway firmando + reclassify/academic
    # mandando el token) y RECIEN DESPUES prender este flag.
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
        if self.classifier_db_url in ("", type(self).model_fields["classifier_db_url"].default):
            problemas.append("CLASSIFIER_DB_URL: falta o es la de desarrollo")
        if not self.academic_db_url:
            problemas.append("ACADEMIC_DB_URL: falta")
        exigir_configuracion("classifier-service", self.environment, problemas)
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
