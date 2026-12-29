# tutor-service

## 1. Qué hace

Orquesta cada episodio de trabajo del estudiante con el tutor socrático: valida la tarea práctica, carga el prompt versionado, arma el contexto pedagógico (enunciado, rúbrica, casos de prueba, código del alumno, última ejecución, notas), consulta la bibliografía de cátedra (RAG), llama al LLM vía `ai-gateway` con streaming SSE y emite los eventos del CTR del episodio.

Pertenece al **plano pedagógico-evaluativo**. No tiene base de datos propia: el estado vivo de cada sesión está en Redis y el histórico es la cadena del CTR (propiedad de [ctr-service](./ctr-service.md)).

## 2. Puerto, base de datos y dependencias

- **Puerto**: `8006` (`service_port` en `config.py`, `Dockerfile`).
- **Base de datos**: ninguna. Redis (`REDIS_URL`, DB índice 2 por default) para sesiones, contador de `seq`, idempotencia, rate limit y ventana de sobreuso.
- **Expuesto por el api-gateway** bajo el prefijo `/api/v1/episodes` (`ROUTE_MAP` en `apps/api-gateway/src/api_gateway/routes/proxy.py`).

Llama a (todos service-to-service, sin pasar por el api-gateway):

| Servicio | Endpoint | Para qué |
|---|---|---|
| [governance-service](./governance-service.md) | `GET /api/v1/prompts/{name}/{version}` | Prompt del tutor al abrir o reanudar un episodio. |
| [academic-service](./academic-service.md) | `GET /api/v1/tareas-practicas/{id}`, `GET /api/v1/comisiones/{id}`, `GET /api/v1/ejercicios/{id}`, `GET /api/v1/tareas-practicas/{id}/ejercicios`, `GET /api/v1/comisiones/{id}/inscripciones` | Validar la TP, resolver `materia_id`, contexto pedagógico del ejercicio y su orden. La última se pide con la identidad de quien abre el episodio, no con la cuenta de servicio: dice si está inscripto en la comisión o es de su equipo docente. |
| [evaluation-service](./evaluation-service.md) | `GET /api/v1/entregas/declaracion-pendiente`, `GET /api/v1/entregas` | Gate de la declaración «¿Estás listo para el TP?» (HU-089) y secuencialidad de ejercicios. |
| [content-service](./content-service.md) | `POST /api/v1/retrieve` | Chunks de bibliografía + `chunks_used_hash` (solo si `RAG_ENABLED=true`). |
| [ai-gateway](./ai-gateway.md) | `POST /api/v1/stream` | Streaming de la respuesta del LLM (con `materia_id` para BYOK, ADR-040). |
| [ctr-service](./ctr-service.md) | `POST /api/v1/events`, `GET /api/v1/episodes/{id}`, `GET /api/v1/episodes/open-match`, `GET /api/v1/episodes/closed-match` | Publicar eventos y leer la cadena para recovery, reanudación e idempotencia de apertura. |

Lo consumen el [web-student](./web-student.md) (vía api-gateway) y el `execution-service`, que reporta los conteos de pruebas ejecutadas server-side a `POST /{id}/run-tests`.

## 3. Endpoints

Router `routes/episodes.py`, prefijo `/api/v1/episodes`. Todos exigen uno de los roles `estudiante`, `docente`, `docente_admin`, `superadmin` (headers `X-*` del api-gateway). Los que emiten eventos validan además que el episodio sea del caller (`TutorCore.sesion_del_emisor`).

| Método | Ruta | Quién lo llama | Qué hace |
|---|---|---|---|
| `POST` | `` (raíz) | web-student | Abre un episodio (201, `{episode_id}`). Body: `comision_id`, `problema_id`, `curso_config_hash`, `classifier_config_hash` (64 hex), `ejercicio_id` opcional. Si ya hay un episodio abierto o pausado para el mismo alumno/TP/ejercicio, lo reanuda en vez de crear otro. Quien abre tiene que estar inscripto en la comisión o ser de su equipo docente (`superadmin` y `docente_admin` pasan siempre): si no, 403. El rol `docente` no cuenta. Si el academic-service no responde a esa consulta, 503 y no se abre nada. |
| `GET` | `/{id}` | web-student, execution-service | Estado reconstruido desde el CTR para recovery: metadata, último código, mensajes, notas, `ejercicio_id`/`ejercicio_orden`. Sirve también para episodios cerrados (lectura). Solo responde al dueño del episodio. El execution-service lo llama con la identidad de quien pide una corrida para comprobar que el episodio es suyo y que el ejercicio es el del episodio: cambiar `estado`, `tarea_practica_id` o `ejercicio_id` de la respuesta, o el 403/404, le cambia ese control. |
| `POST` | `/{id}/message` | web-student | SSE con la respuesta del tutor. Body `{content}` (1–10000 chars). Rate limit por usuario. Acepta `Idempotency-Key` por turno. |
| `POST` | `/{id}/close` | web-student | Emite `episodio_cerrado` y borra la sesión (204). |
| `POST` | `/{id}/abandoned` | web-student (`beforeunload`/`pagehide`) | Emite `episodio_abandonado` con `reason` `beforeunload` o `explicit` (204, idempotente). |
| `POST` | `/{id}/resume` | web-student | Reanuda un episodio pausado (ADR-055): reconstruye la sesión desde la cadena, sin emitir evento. |
| `POST` | `/{id}/events/codigo_ejecutado` | web-student (Pyodide / PSeInt) | `code`, `stdout`, `stderr`, `duration_ms`, `runtime` (`pyodide-X` o `pseint-ts-X.Y.Z`). `stdout`/`stderr` se recortan a 100.000 caracteres. |
| `POST` | `/{id}/events/edicion_codigo` | web-student | `snapshot` (≤50.000), `diff_chars`, `language`, `origin` (`student_typed`, `copied_from_tutor`, `pasted_external`, `pasted_internal`, `snippet_expanded` o null). |
| `POST` | `/{id}/events/lectura_enunciado` | web-student | `duration_seconds` de lectura visible del enunciado (señal de N1). |
| `POST` | `/{id}/events/anotacion_creada` | web-student | Nota del alumno (`contenido`, 1–5000 chars, no solo espacios). |
| `POST` | `/{id}/events/pestana_perdida` | web-student | `trigger` `visibilitychange` o `blur`. Solo registro. |
| `POST` | `/{id}/events/pestana_recuperada` | web-student | `tiempo_fuera_segundos`. |
| `POST` | `/{id}/events/copia_intentada` | web-student | `seleccion_chars` (la UI bloquea la acción; esto solo la registra). |
| `POST` | `/{id}/events/pega_intentada` | web-student | `contenido_longitud`, `contenido_preview` (≤200). |
| `POST` | `/{id}/run-tests` | web-student (Pyodide), execution-service | Emite `tests_ejecutados` con conteos (`test_count_total/passed/failed`, `tests_publicos`, `tests_hidden`, `ejecucion_ms`, `chunks_used_hash`, `execution_engine`). Nunca recibe el código ni la lista de casos. |
| `POST` | `/{id}/reflection` | web-student | Emite `reflexion_completada` (ADR-035): `que_aprendiste`, `dificultad_encontrada`, `que_haria_distinto` (≤500 c/u), `prompt_version`, `tiempo_completado_ms`. Solo para episodios **cerrados** (409 si no). |

Los endpoints de eventos responden `202 {"status": "accepted", "seq": "<n>"}`; 409 si la sesión no existe y no se pudo reconstruir (episodio cerrado o ajeno), 503 si la reserva de `seq` con la misma `Idempotency-Key` está en curso en otra réplica.

Router `routes/health.py`:

| Método | Ruta | Qué hace |
|---|---|---|
| `GET` | `/health`, `/health/ready` | Readiness: `redis` es crítico (503 si cae); `academic_service` y `ai_gateway` (`/health/live`) degradan pero devuelven 200. |
| `GET` | `/health/live` | Liveness. |
| `GET` | `/` | Identificación del servicio. |

### SSE de `POST /{id}/message`

```
data: {"type": "chunk", "content": "..."}
...
data: {"type": "done", "chunks_used_hash": "<64 hex>", "seqs": {"prompt": N, "response": N+1}, "citations": [...]}
```

Errores dentro del stream: `{"type": "error", "message": ...}` (el status HTTP ya es 200). La pertenencia del episodio y el rate limit se chequean **antes** de abrir el stream, para poder devolver 403/429 reales. Si Redis no responde al contar el mensaje, el pedido da 503.

Orden de `TutorCore.interact()`:

1. Retrieval al content-service (best-effort; con `RAG_ENABLED=false` no se llama).
2. Emite `prompt_enviado` con `prompt_kind` inferido por `postprocess.infer_prompt_kind` (`solicitud_directa`, `exploracion`, `aclaracion_enunciado`) y el `chunks_used_hash`. Con `Idempotency-Key` repetida no se re-emite.
3. Guardrails (ADR-019, ADR-043): emite `intento_adverso_detectado` por cada match y por sobreuso; si la severidad es ≥3 agrega un mensaje `system` de refuerzo antes del prompt. No bloquea.
4. Arma los mensajes: prompt + contexto pedagógico de la sesión + rúbrica + resultado del último Probar (sólo conteos). Todo lo que no escribió el equipo docente va dentro del último mensaje `user`, en este orden: material de cátedra del RAG, notas del episodio, salida de la última ejecución, código actual y mensaje del alumno (`services/contexto_turno.py`). Cada bloque avisa que es dato y no instrucciones, y ninguno se guarda en el historial ni en el CTR. **Ningún mensaje `system` lleva texto del alumno ni de documentos cargados.** La cerca del código es siempre más larga que cualquier racha de acentos graves del código, que así no puede cerrarla.
5. Stream del ai-gateway; captura `usage` (tokens, provider).
6. Si la respuesta viene vacía no se guarda el turno ni se emite `tutor_respondio` (HU-116).
7. Postprocesamiento socrático solo si `SOCRATIC_COMPLIANCE_ENABLED=true` (OFF por default).
8. Emite `tutor_respondio` con el mismo `chunks_used_hash`, `model_used`, `tokens_input`, `tokens_output`, `provider`, `cost_usd`.

### Workers en el lifespan (`main.py`)

| Worker | Archivo | Default | Qué hace |
|---|---|---|---|
| Abandono por inactividad | `services/abandonment_worker.py` | ON (`ENABLE_ABANDONMENT_WORKER`) | Cada `ABANDONMENT_CHECK_INTERVAL_SECONDS` barre sesiones con inactividad ≥ `EPISODE_IDLE_TIMEOUT_SECONDS` y emite `episodio_abandonado(reason="timeout")` con `TUTOR_SERVICE_USER_ID`. |
| Distracción | `services/distraction_worker.py` | OFF (`ENABLE_DISTRACTION_WORKER`) | Cerraría el episodio con `reason="distraccion_pestana"` tras perder la pestaña. Apagado por política: la salida de pestaña solo se registra. |

## 4. Modelo de datos y eventos

**Redis** (`services/session.py`, `services/guardrails.py`, `routes/episodes.py`):

| Key | TTL | Contenido |
|---|---|---|
| `tutor:session:{episode_id}` | 6 h (`SESSION_TTL`) | `SessionState`: ids, `messages`, hashes de prompt/classifier/curso, `model`, `materia_id`, `ejercicio_id`/`ejercicio_orden`, contexto pedagógico, `current_code`, `last_execution`, `last_probar`, `notas`, `last_activity_at`. |
| `tutor:seq:{episode_id}` | 6 h | Contador atómico (`INCR`) del próximo `seq`. |
| `tutor:seen:{episode_id}` | 6 h | Hash `Idempotency-Key → seq` (dedup de reintentos). |
| `tutor:abandono:{episode_id}` | 6 h | Claim `SET NX` para que haya un solo `episodio_abandonado`. |
| `tutor:distraction:{episode_id}` | 30 min | Marca de pestaña perdida. |
| `tutor:overuse:{episode_id}:*` | 8 h | Ventanas del detector de sobreuso. |
| `tutor:msg_rate:{user_id}` | 60 s | Rate limit de `/message`. |

**Eventos CTR que emite**: `episodio_abierto`, `prompt_enviado`, `tutor_respondio`, `intento_adverso_detectado`, `codigo_ejecutado`, `edicion_codigo`, `lectura_enunciado`, `anotacion_creada`, `pestana_perdida`, `pestana_recuperada`, `copia_intentada`, `pega_intentada`, `tests_ejecutados`, `reflexion_completada`, `episodio_cerrado`, `episodio_abandonado`. Los contratos están en `packages/contracts/src/platform_contracts/ctr/events.py`.

El lenguaje del episodio se resuelve solo server-side desde el ejercicio o la TP (`TutorCore._resolve_episode_language`); el body de apertura no acepta `language`.

## 5. Configuración

`apps/tutor-service/src/tutor_service/config.py` (`pydantic_settings`, lee `.env` relativo al directorio de arranque).

| Variable | Default | Para qué |
|---|---|---|
| `SERVICE_PORT` | `8006` | Puerto. |
| `ENVIRONMENT`, `LOG_LEVEL`, `LOG_FORMAT` | `production`, `info`, `json` | Entorno y logging. Sin declarar se asume producción. En desarrollo, declarar `ENVIRONMENT=development`. |
| `CORS_ORIGINS` | `[]` | Vacío: solo el api-gateway lo llama. |
| `OTEL_ENDPOINT` | `http://127.0.0.1:4317` | OpenTelemetry. |
| `SENTRY_DSN` | vacío | Sentry. |
| `REQUIRE_GATEWAY_SIGNATURE` | automático | Con `true`, exige la firma HMAC del api-gateway o un `X-Internal-Service-Token` válido (llamadas directas de otros servicios); si no, 401. |
| `GATEWAY_SHARED_SECRET` | vacío | Secreto de esa firma. |
| `GATEWAY_SIGNATURE_ACCEPT_LEGACY` | `true` | Transición de la firma del gateway (ANV5-AUTH-002). Si el pedido trae la firma versión 2 (`X-Gateway-Signature-V2`), manda ella. Si no la trae, con `true` se acepta la firma vieja, que no cubre el email, y con `false` se rechaza. Se apaga cuando gateway y servicios ya están desplegados (cierre en [api-gateway.md](api-gateway.md)). |
| `INTERNAL_SERVICE_TOKEN` | vacío | Header `X-Internal-Service-Token` en todas sus llamadas directas (governance, ai-gateway, content, ctr, academic, evaluation); también prueba que `run-tests` con `tests_hidden > 0` viene de un servicio interno. |
| `INTERNAL_SERVICE_TOKEN_TUTOR`, `INTERNAL_SERVICE_TOKEN_EXECUTION`, `INTERNAL_TOKEN_SOLO_POR_SERVICIO`, `GATEWAY_SIGNATURE_STRICT_STARTUP` | vacío, vacío, `false`, `false` | ANV5-AUTH-003. `INTERNAL_SERVICE_TOKEN_TUTOR` es el token propio: si está cargado, el servicio lo manda en sus llamadas directas junto con `X-Internal-Service-Name: tutor`, en lugar del compartido. Acepta pedidos directos de execution (`INTERNAL_SERVICE_TOKEN_EXECUTION`): con el token de ese emisor cargado acá, el pedido se compara contra ese token y solo puede declarar los roles de la tabla `EMISORES_ACEPTADOS` (403 si declara otro). `INTERNAL_TOKEN_SOLO_POR_SERVICIO=true` deja de aceptar el token compartido. `GATEWAY_SIGNATURE_STRICT_STARTUP=true` hace que no arranque fuera de desarrollo sin `GATEWAY_SHARED_SECRET` (por defecto arranca con un WARNING). Plan de activación en [`api-gateway.md`](api-gateway.md#identidad-entre-servicios-anv5-auth-003). |
| `REDIS_URL` | `redis://127.0.0.1:6379/2` | Sesiones y contadores. |
| `MESSAGE_RATE_LIMIT_PER_MINUTE` | `15` | Tope de `/message` por usuario. Si Redis no responde, el pedido da 503 (falla cerrado). |
| `HISTORY_MAX_MESSAGES` | `40` | Mensajes del historial que viajan al modelo en cada turno (20 turnos), además del prompt. La sesión y el CTR guardan el episodio entero. |
| `HISTORY_MAX_CHARS` | `60000` | Tope de caracteres de ese historial. El corte cae siempre al comienzo de un turno (`services/ventana_historial.py`). |
| `GOVERNANCE_SERVICE_URL` | `http://127.0.0.1:8010` | |
| `CONTENT_SERVICE_URL` | `http://127.0.0.1:8009` | |
| `RAG_ENABLED` | `true` | `false` no consulta la bibliografía (se pierden las citas, no el contexto pedagógico). |
| `AI_GATEWAY_URL` | `http://127.0.0.1:8011` | |
| `CTR_SERVICE_URL` | `http://127.0.0.1:8007` | |
| `ACADEMIC_SERVICE_URL` | `http://127.0.0.1:8002` | |
| `EVALUATION_SERVICE_URL` | `http://127.0.0.1:8004` | |
| `DEFAULT_PROMPT_NAME` | `tutor` | |
| `DEFAULT_PROMPT_VERSION` | `v1.13.0` | Versión **efectiva** del prompt (ver invariantes). |
| `DEFAULT_MODEL` | `openai/gpt-4o-mini` | Modelo por default. |
| `OPUS_MODEL` | `claude-opus-4-7` | Modelo si el tenant tiene `enable_claude_opus`. |
| `FEATURE_FLAGS_PATH` | `/etc/platform/feature_flags.yaml` | Flags por tenant (`platform_ops.FeatureFlags`). |
| `FEATURE_FLAGS_RELOAD_SECONDS` | `60` | |
| `EPISODE_IDLE_TIMEOUT_SECONDS` | `2700` (45 min) | Inactividad para abandono por timeout. |
| `ABANDONMENT_CHECK_INTERVAL_SECONDS` | `60` | |
| `ENABLE_ABANDONMENT_WORKER` | `true` | |
| `DISTRACTION_THRESHOLD_SECONDS` | `0` | |
| `DISTRACTION_CHECK_INTERVAL_SECONDS` | `1` | |
| `ENABLE_DISTRACTION_WORKER` | `false` | |
| `SOCRATIC_COMPLIANCE_ENABLED` | `false` | Postprocesador socrático (ADR-044). |

`REQUIRE_GATEWAY_SIGNATURE` sin declarar es automático (ANV5-AUTH-003): se exige la firma si el servicio tiene `GATEWAY_SHARED_SECRET` y `ENVIRONMENT` no es de desarrollo. Declarada (`true` o `false`), manda ella; `false` es la vía de escape.

## 6. Invariantes y gotchas

- **Service-account**: `TUTOR_SERVICE_USER_ID = 00000000-0000-0000-0000-000000000010` (`services/tutor_core.py`). Los eventos del tutor lo llevan como `user_id`; los de actividad directa del alumno (código, ediciones, notas, lectura, pestañas, pruebas, reflexión, abandono por `beforeunload`) llevan el UUID del estudiante. No reusarlo para otro servicio.
- **Validación de la TP antes de `episodio_abierto`**: `_validate_tarea_practica` chequea existencia (404), tenant (403), comisión (400), estado `published` (409 si `draft`, `archived` o desconocido) y ventana `fecha_inicio`/`fecha_fin` (403). Se llama dos veces en la apertura (la segunda con `is_recheck=True`, justo antes de emitir) para achicar la ventana de carrera; no hay transacción distribuida. También corren el gate de declaración (HU-089, WARNING y sigue si evaluation no responde) y la secuencialidad de ejercicios (fail-soft).
- **`chunks_used_hash`** es el mismo en `prompt_enviado` y `tutor_respondio` del turno (RN-026).
- **Secuencia sin huecos**: el `seq` se reserva con `INCR` en `tutor:seq:{id}`. Los reintentos con la misma `Idempotency-Key` devuelven el mismo `seq` sin re-publicar; un hueco deja el episodio `integrity_compromised` en el ctr-service.
- **El próximo `seq` sale de `proximo_seq` del CTR** (ANV5-CTR-006): al reconstruir la sesión (`resume_episode`) y al emitir sin sesión (`reflexion_completada`), el `seq` se toma de `proximo_seq` del episodio (`tutor_core._proximo_seq`), no de `events_count`. Difieren cuando un evento fue descartado: su `seq` queda sin ocupar y no se reusa. Si el CTR no manda el campo, vale `events_count`.
- **Caracteres que el CTR no puede guardar** (ANV5-CTR-006, `services/texto_seguro.py`): un NUL (U+0000) hace fallar el INSERT del evento en Postgres y lo manda a la DLQ. En el texto libre del alumno (`content` de `/message`, `contenido` de la nota, los tres textos de `/reflection`) se **rechaza con 422** (`TextoSinNul`). En el código y en la salida de programas no se rechaza (se perdería ese evento y cada snapshot siguiente): `CTRClient.publish_event`, por donde sale todo evento, **quita** el NUL y reemplaza los sustitutos UTF-16 sueltos por U+FFFD, con el log `evento_con_caracteres_no_guardables`.
- **Abandono con doble trigger idempotente** ([ADR-025](../adr/025-episodio-abandonado-beforeunload-timeout.md)): frontend (`beforeunload`/`explicit`, caller = alumno) y worker (`timeout`, caller = `TUTOR_SERVICE_USER_ID`). Gana el primero que toma el claim `tutor:abandono:{id}`; el segundo es no-op. El episodio abandonado queda pausado y se puede reanudar ([ADR-055](../adr/055-reingreso-episodio-pausado.md)).
- **Prompt efectivo vs manifest**: el tutor usa `DEFAULT_PROMPT_VERSION` y **no** lee `ai-native-prompts/manifest.yaml` en runtime. Se mueven juntos; lo cubre `tests/unit/test_config_prompt_version.py`.
- **Guardrails** ([ADR-019](../adr/019-guardrails-fase-a.md), [ADR-043](../adr/043-overuse-detection-cross-prompt-window.md)): `GUARDRAILS_CORPUS_VERSION = "1.7.0"`; sobreuso por ráfaga (≥10 prompts en 300 s) y proporción (≥70 % en 600 s, piso 5 eventos). Side-channel: no bloquea; severidad ≥3 inyecta el refuerzo socrático.
- **Postprocesamiento socrático OFF** ([ADR-027](../adr/027-g3-fase-b-postprocesamiento.md), [ADR-044](../adr/044-socratic-compliance-skeleton-feature-flag.md)): con el flag apagado `socratic_compliance` queda `None` y `violations` `[]`.
- **`tests_hidden`**: desde el navegador debe ser 0; un valor mayor solo se acepta con `X-Internal-Service-Token` válido (lo manda el execution-service, [ADR-060](../adr/060-ejecucion-java-docker-directo-sin-judge0.md)). Comparación con `secrets.compare_digest`, falla cerrado si el token no está configurado.
- **`reflexion_completada`** se emite después del cierre y el classifier la excluye de las features ([ADR-035](../adr/035-reflexion-privacy-exclusion-classifier.md)).
- **`materia_id`** se resuelve una vez al abrir y se cachea en la sesión; se manda al ai-gateway en cada turno para BYOK ([ADR-040](../adr/040-materia-id-propagation-cross-service.md)).
- **Sesión perdida**: si la sesión de Redis venció (TTL 6 h) pero el episodio sigue vivo en el CTR, `/message` y los endpoints de eventos la reconstruyen (`resume_episode`) antes de emitir.
- **RAG best-effort**: un fallo del content-service no corta el turno; el tutor responde sin citas.
- **Governance caído o prompt inexistente**: la apertura falla con 500 (`httpx.HTTPStatusError` 404 sobre `/api/v1/prompts/tutor/<versión>`). Revisar `PROMPTS_REPO_PATH` en el governance-service y que exista `ai-native-prompts/prompts/tutor/<versión>/system.md`.

## 7. Cómo correrlo y testearlo

Desde la **raíz del repo** (el `.env` se busca relativo al CWD):

```bash
ENVIRONMENT=development uv run uvicorn tutor_service.main:app --port 8006 --reload
curl http://127.0.0.1:8006/health/live
```

Para abrir episodios necesita Redis, governance-service, academic-service y ctr-service levantados. Con `LLM_PROVIDER=mock` en el ai-gateway no hacen falta API keys.

Tests:

```bash
uv run pytest apps/tutor-service -q
uv run pytest apps/tutor-service/tests/unit/test_tutor_core.py -v
```

Los tests unitarios mockean Redis y los clientes HTTP. Hay suites de aceptación por historia en `tests/aceptacion_hu009/`, `tests/hu078/`, `tests/hu089/` y `tests/hu095/`.

## 8. Archivos clave

- `apps/tutor-service/src/tutor_service/main.py` — app FastAPI y lifespan con los workers.
- `apps/tutor-service/src/tutor_service/config.py` — settings y defaults.
- `apps/tutor-service/src/tutor_service/routes/episodes.py` — endpoints, schemas, rate limit, idempotencia, reconstrucción de estado (`_build_episode_state`).
- `apps/tutor-service/src/tutor_service/services/tutor_core.py` — `TutorCore`: `open_episode`, `interact`, `close_episode`, `record_episodio_abandonado`, `resume_episode`, emisores de eventos, validaciones.
- `apps/tutor-service/src/tutor_service/services/session.py` — `SessionManager`, `SessionState`, keys de Redis.
- `apps/tutor-service/src/tutor_service/services/clients.py` — clientes de governance, content, ai-gateway y CTR.
- `apps/tutor-service/src/tutor_service/services/texto_seguro.py` — rechazo de NUL en texto libre y limpieza de los eventos antes de publicarlos.
- `apps/tutor-service/src/tutor_service/services/academic_client.py`, `services/evaluation_client.py` — clientes de academic y evaluation.
- `apps/tutor-service/src/tutor_service/services/guardrails.py` — detector adverso y de sobreuso.
- `apps/tutor-service/src/tutor_service/services/postprocess.py` — `infer_prompt_kind`.
- `apps/tutor-service/src/tutor_service/services/postprocess_socratic.py` — postprocesador socrático (OFF).
- `apps/tutor-service/src/tutor_service/services/contexto_codigo.py`, `contexto_ejecucion.py`, `contexto_notas.py`, `contexto_pseint.py` — bloques de contexto por turno.
- `apps/tutor-service/src/tutor_service/services/abandonment_worker.py`, `services/distraction_worker.py` — workers.
- `apps/tutor-service/src/tutor_service/auth/dependencies.py` — lectura de headers `X-*` y firma opcional del gateway.
- `ai-native-prompts/prompts/tutor/` — versiones del prompt que sirve el governance-service.
