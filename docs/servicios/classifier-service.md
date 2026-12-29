# classifier-service

## 1. Qué hace

Clasifica cada episodio cerrado del CTR en un valor de `appropriation` (`delegacion_pasiva`, `apropiacion_superficial`, `apropiacion_reflexiva`, `autonomo` o `sin_clasificar`) y lo persiste en `classifier_db` como historial con bandera `is_current`. La etiqueta sale de un **subgrupo conductual** calculado sobre los eventos (ver [Subgrupos de apropiación](#10-subgrupos-de-apropiación)) y, para los episodios con tutor que no son delegación, la decide un **juez LLM** del eje fino ([ADR-057](../adr/057-juez-llm-clasificador-oficial-y-eje-autonomo.md), [ADR-062](../adr/062-regla-trivaluada-kleene-y-bump-tree-version.md)). Calcula y guarda además las 3 coherencias (5 métricas), aloja la cola de revisión humana, la codificación inter-jueces del piloto y el estudio de codificación ciega ([ADR-063](../adr/063-estudio-codificacion-ciega.md)).

Plano **pedagógico-evaluativo**. Es consumidor de solo lectura del CTR: nunca escribe eventos.

## 2. Puerto, base y dependencias

| | |
|---|---|
| Puerto | `8008` |
| Base | `classifier_db` ([ADR-003](../adr/003-separacion-bases-logicas.md)), RLS por tenant ([ADR-001](../adr/001-multi-tenancy-rls.md)) |
| Lee | [ctr-service](./ctr-service.md) `GET /api/v1/episodes/{id}` (traza del episodio) |
| Llama | [ai-gateway](./ai-gateway.md) para el juez LLM (`AIGatewayClient`, `services/clients.py`) |
| Lee (opcional) | `academic_main.usuarios_comision`, conexión de solo lectura para el control de acceso por comisión (HU-017) |
| Health | Postgres (`classifier_db`) y Redis, ambos críticos |

Quién lo usa:

- **web-student**: `POST /api/v1/classify_episode/{id}` al cerrar un episodio, con reintentos ante 202 (`apps/web-student/src/lib/clasificacionConReintentos.ts`).
- **web-teacher**: clasificación de un episodio, cola de revisión, codificación inter-jueces y estudio (`apps/web-teacher/src/lib/api.ts`, `estudioApi.ts`).
- **academic-service**: `GET /api/v1/classifier/config-hash` directo, service-to-service.
- **analytics-service**: lee `classifier_db` directamente y además importa `classify_episode_from_events` para el A/B de profiles.

El api-gateway expone los prefijos `/api/v1/classify_episode`, `/api/v1/classifications` y `/api/v1/interrater` (`apps/api-gateway/src/api_gateway/routes/proxy.py`). `/api/v1/classifier/*` **no** está en el ROUTE_MAP: solo se alcanza service-to-service.

## 3. Endpoints

Todos los routers de datos dependen de `require_gateway_auth` (no-op salvo cuando la firma se exige: `REQUIRE_GATEWAY_SIGNATURE=true`, o sin declararla con `GATEWAY_SHARED_SECRET` cargado y fuera de desarrollo) y leen la identidad de los headers `X-Tenant-Id`, `X-User-Id`, `X-User-Email`, `X-User-Roles` que inyecta el api-gateway. Roles: `CLASSIFY_ROLES = (docente, docente_admin, superadmin, classifier_worker, estudiante)` (`estudiante` porque la clasificación al cierre la pide el alumno, ANV5-AUTH-001), `READ_ROLES = (docente, docente_admin, superadmin, estudiante)`. Con Clerk toda cuenta trae `docente`, así que el rol no alcanza: el acceso real se decide por membresía de comisión o propiedad del episodio (`auth/acceso.py`).

### Clasificación (`routes/classify_ep.py`, prefijo `/api/v1`)

| Método | Ruta | Quién | Qué hace |
|---|---|---|---|
| `POST` | `/classify_episode/{episode_id}` | web-student, `reclassify_all` | Trae la traza del CTR con la identidad del caller (es el control de acceso), clasifica y persiste. Ver contrato abajo. |
| `GET` | `/classifications/aggregated?comision_id=&period_days=30` | web-admin | Distribución (incluye `autonomo`), promedios de las 5 métricas y serie diaria. Solo filas `is_current=true`. `period_days` entre 1 y 365. Solo staff de la comisión o supervisión (403 si no). |
| `GET` | `/classifications/{episode_id}` | web-teacher, web-student | La fila `is_current=true`. 404 si no hay. Exige dueño del episodio, miembro de la comisión u oversight. |

Contrato del POST (`clasificar_episodio`, que comparte con el barrido):

- Traza sin `episodio_cerrado` (la cola del CTR todavía no lo guardó, o el episodio terminó en `episodio_abandonado`): **202** «traza incompleta», no persiste nada, no llama al juez y anota el episodio en `clasificaciones_pendientes` (HU-050, HU-051).
- Traza completa, sin fila previa para ese hash: **201** con la fila nueva, `features['eventos_vistos']` = eventos hasta el `episodio_cerrado` inclusive, por `seq` (HU-066).
- Re-POST con el mismo `classifier_config_hash` y la misma cantidad de eventos hasta el cierre (los eventos posteriores al cierre no cuentan): **200** con la fila existente, sin juez.
- Mismo hash y más eventos hasta el cierre: **201**, fila nueva; la anterior queda `is_current=false`.
- Fila con ese hash sin `eventos_vistos` (previa a HU-050): **200** con esa fila, sin recalcular.
- Hash distinto: **201**, fila nueva.
- Dos clasificaciones simultáneas del mismo episodio (POST, sus reintentos, el barrido): no corren a la vez. La segunda espera a la primera, encuentra su fila y responde **200** sin llamar al juez. Si la primera no termina en `CLASIFICACION_LOCK_ESPERA_SEGUNDOS`, la segunda responde **202** «clasificacion en curso», sin clasificar, y el episodio queda anotado en `clasificaciones_pendientes`. Ver «Lock por episodio» en la sección 6.
- Si aun así dos POST chocan en el índice único (lock perdido por una conexión caída), el perdedor atrapa el `IntegrityError` y devuelve la fila ganadora con 200.
- Error 403/404/503 del CTR se devuelve tal cual; cualquier otro error del CTR es 502.

### Revisión humana (`routes/review.py`, prefijo `/api/v1/classifications`)

Registrado **antes** que `classify_ep.router` en `main.py`: si no, `GET /classifications/{episode_id}` capturaría `review-queue`.

| Método | Ruta | Quién | Qué hace |
|---|---|---|---|
| `GET` | `/review-queue?comision_id=` | docente | Filas vigentes con `features.needs_review = true`, con `classified_at`. Sin oversight, filtra a las comisiones donde el caller es docente; sin `ACADEMIC_DB_URL` responde 503. |
| `POST` | `/{episode_id}/review` | docente | `{verdict, reason}`. `verdict` ∈ `delegacion_pasiva`, `apropiacion_superficial`, `apropiacion_reflexiva`, `autonomo` (400 si no). Exige ser docente de la comisión. Crea una fila nueva de procedencia humana (gobierna) y una fila en `classification_reviews`. 409 ante concurrencia. |

`REVIEW_ROLES = (docente, docente_admin, superadmin)`; el rol grabado sale de `REVIEW_ROLE_PRECEDENCE` (superadmin > docente_admin > docente).

### Codificación inter-jueces del piloto (`routes/interrater.py`, prefijo `/api/v1/interrater`)

| Método | Ruta | Qué hace |
|---|---|---|
| `GET` | `/sample?comision_id=...&per_eje=50` | Episodios a codificar a ciegas (sin la etiqueta de la máquina), solo de subgrupos con tutor. Orden estable. Exige ser staff de cada comisión pedida; si falla una, 403. |
| `POST` | `/ratings` | Upsert de la etiqueta del docente (`protocol` ∈ `ejes`, `subgrupos`, `niveles`). 204. Exige ser staff de la comisión del cuerpo; 404 si el episodio no tiene una clasificación en esa comisión. |
| `GET` | `/my-progress?materia_id=` | Episodios que el docente ya codificó. |

Roles: `docente`, `docente_admin`, `superadmin`. El rol no alcanza (con Clerk lo trae toda cuenta): `sample` y `ratings` pasan además por `assert_docente_de_comision` (`auth/acceso.py`), el mismo control por membresía de la cola de revisión, que deja pasar a supervisión y responde 503 si falta `ACADEMIC_DB_URL`. El κ se calcula en analytics-service.

### Estudio de codificación ciega (`routes/estudio.py`, `routes/estudio_trabajo.py`, prefijo `/api/v1/interrater/estudios`)

El acceso es por **membresía** del estudio (email asignado, atado al `X-User-Id` en el primer uso), no por rol. El primer uso ata solo si el email es confiable (ANV5-AUTH-002): vino en la firma versión 2 del api-gateway y el gateway lo dio por verificado (en desarrollo y sin exigir firma, vale como siempre); si no, responde 403 y la membresía queda sin atar. Una membresía ya atada no depende del email, y una atada a otro usuario no se vuelve a atar. Cada atadura queda en el log (`estudio_membresia_atada`). Si el servicio no tiene `GATEWAY_SHARED_SECRET` y no exige firma, no puede comprobar el email: lo usa como antes del cambio y deja un WARNING al arrancar; con el secreto cargado rige la regla de la firma. Los pedidos directos al ctr-service llevan las dos firmas (la vieja y la versión 2, con el email como no verificado). `superadmin`/`docente_admin` solo crean estudios y gestionan membresías.

| Método | Ruta (relativa al prefijo) | Qué hace | Quién |
|---|---|---|---|
| `POST` | `` | Alta de estudio (`{clave, titulo}`); fija `traza_version` | admin |
| `GET` | `/mis-membresias` | Membresías activas del caller (primer uso: ata el `user_id`) | cualquiera |
| `POST` / `GET` | `/{clave}/membresias` | Asignar (`{email, rol}`) / listar | investigador o admin |
| `DELETE` | `/{clave}/membresias/{membresia_id}` | Revocar (no borra) | investigador o admin |
| `POST` | `/{clave}/codebook` | Versión nueva en borrador (vacía o `clonar_de`) | investigador |
| `PUT` | `/{clave}/codebook/{etiqueta}` | Texto y esquema del borrador (400 si el esquema no valida) | investigador |
| `POST` | `/{clave}/codebook/{etiqueta}/congelar` | Congela con sha256 | investigador |
| `PUT` | `/{clave}/codebook-vigente` | Fija la vigente; 409 si ya hay etiquetas | investigador |
| `GET` | `/{clave}/codebook/vigente` | Vigente (404 `sin_codebook`) | miembro |
| `GET` | `/{clave}/codebook/versiones`, `/{clave}/codebook/versiones/{etiqueta}` | Versiones | miembro |
| `GET` / `POST` | `/{clave}/codebook/{etiqueta}/anclas` | Listar / crear ancla | investigador |
| `PUT` / `DELETE` | `/{clave}/codebook/{etiqueta}/anclas/{item_id}` | Editar / borrar ancla de un borrador | investigador |
| `POST` | `/{clave}/muestra[?sha256_esperado=]` | Carga la muestra (cuerpo `text/csv` crudo) | investigador |
| `POST` / `GET` | `/{clave}/enunciados` | Cargar enunciados (`text/csv`) / cobertura y alertas | investigador |
| `POST` | `/{clave}/enunciados/{enunciado_id}/revision` | Aprobar o guardar versión editada | investigador |
| `GET` | `/{clave}/items` | Ítems del codificador en su orden | codificador |
| `GET` | `/{clave}/items/{item_id}/traza` | Traza ciega + enunciado | miembro |
| `GET` / `PUT` | `/{clave}/items/{item_id}/mi-etiqueta` | Etiqueta propia / guardado incremental | codificador |
| `POST` | `/{clave}/mi-codificacion/cerrar` | Cierre (422 `incompleta` con faltantes) | codificador |
| `GET` | `/{clave}/progreso` | Cantidades por codificador | investigador |
| `GET` | `/{clave}/entrenamiento` | Codebook vigente, ejemplos y prácticas | miembro |
| `POST` | `/{clave}/entrenamiento/{item_id}/respuesta` | Respuesta de práctica (append-only) | miembro |
| `GET` | `/{clave}/exportacion?contenido=etiquetas\|entrenamiento\|historial&formato=csv\|json` | Exportación sin emails ni contenido de episodios | investigador |

El procedimiento completo está en la [sección 12](#12-runbook-estudio-de-codificación-ciega).

### Metadata y health (`routes/health.py`)

| Método | Ruta | Qué hace |
|---|---|---|
| `GET` | `/health`, `/health/ready` | Readiness: `classifier_db` + `redis` (críticos). 200 / 503. Sin auth. |
| `GET` | `/health/live` | Liveness. |
| `GET` | `/api/v1/classifier/config-hash` | `{classifier_config_hash, tree_version}` vigentes. Lo llama academic-service. |
| `GET` | `/` | Nombre, versión y `build_marker`. |

### Clasificación en segundo plano

El `POST /classify_episode/{id}` no espera al juez. Verifica el acceso y la traza en el CTR, anota el episodio en `clasificaciones_pendientes` (`anotar_por_clasificar`, que reabre un `descartado` o `clasificado`), lanza la clasificación en `services/segundo_plano.py` y responde 202. El reintento del cliente recibe el 200 cuando la fila está guardada.

- La cola vive en memoria y corre hasta `CLASIFICACION_LOCK_CONEXIONES` a la vez por proceso. Si el proceso se reinicia, el barrido retoma los `pendiente`.
- Si no se puede llamar al juez (gateway caído, timeout, presupuesto agotado) no se guarda ninguna fila: queda `pendiente` y el barrido reintenta durante `JUEZ_REINTENTO_MAX_HORAS`. Después guarda la etiqueta provisoria con `needs_review`. Un veredicto que no decide va a revisión humana enseguida, como siempre.
- El rol `classifier_worker` (`reclassify_all.py`, `reclassify-legacy-106.py`) espera el resultado en el pedido, 201. Lo mismo si no se pudo anotar el pendiente.
- `CLASIFICACION_EN_SEGUNDO_PLANO=false` vuelve a esperar al juez dentro del pedido.

### Tarea de fondo: el barrido (HU-051)

No hay worker que escuche `episodio_cerrado` ni consumer de Redis Streams. Además del POST, `main.lifespan` arranca `services/barrido.py::bucle` (si `BARRIDO_HABILITADO`), que cada `BARRIDO_INTERVALO_SEGUNDOS` y por tenant:

1. Toma los `pendiente` más viejos de `clasificaciones_pendientes` (hasta `BARRIDO_LOTE_MAXIMO`) y los clasifica por `clasificar_episodio`. Los que superan `BARRIDO_PENDIENTE_MAX_DIAS` pasan a `descartado`, salvo que lo que falle sea el juez. Saltea los que ya están en curso en el proceso y, tras 3 fallos seguidos del juez, deja el resto para la próxima pasada.
2. Recalcula la última fila de máquina de la configuración vigente de los episodios clasificados en las últimas 48 h (`VENTANA_RECALCULO_HORAS`) cuya traza creció. Una fila ya revisada no se vuelve a pedir antes de `BARRIDO_REVISAR_CADA_SEGUNDOS`. Filas sin `eventos_vistos` y de otro hash no entran.

Frente al CTR usa la cuenta de servicio `BARRIDO_SERVICE_USER_ID = 00000000-0000-0000-0000-0000000000b5` con rol `classifier_worker`. Con RLS forzado la base no puede listar tenants: salen de `BARRIDO_TENANT_IDS` más los que hacen un POST en el proceso (`services/pendientes.py::registrar_tenant`). No cubre un cierre cuyo POST nunca llegó.

## 4. Modelos y tablas

Migraciones en `apps/classifier-service/alembic/versions/` (de `20260901_0001` a `20261126_0009`). Todas las tablas tienen `tenant_id` con RLS (`apply_tenant_rls`).

| Tabla | Modelo | Contenido |
|---|---|---|
| `classifications` | `Classification` | `episode_id`, `comision_id`, `classifier_config_hash` (64), `appropriation` (`String(40)`, sin enum), `appropriation_reason`, las 5 métricas (`ct_summary`, `ccd_mean`, `ccd_orphan_ratio`, `cii_stability`, `cii_evolution`, nullable), `features` JSONB, `classified_at`, `is_current`. Único: índice de expresión `uq_classifications_episode_config_vistos` sobre `(episode_id, classifier_config_hash, COALESCE(features->>'eventos_vistos',''))` (migración `20261126_0008`; la vieja `uq_classifications_episode_config` ya no existe). Índice `ix_classifications_episode_current`. |
| `classification_reviews` | `ClassificationReview` | Una fila por revisión humana: `reviewer_id`, `reviewer_role`, `previous_classification_id`, `new_classification_id` (FK a `classifications`), `verdict`, `reason`, `reviewed_at`. |
| `interrater_ratings` | `InterraterRating` | Etiqueta humana por `(tenant, episodio, codificador)` (`uq_interrater_episode_rater`), `materia_id`, `label`, `protocol`, `notes`. |
| `clasificaciones_pendientes` | (SQL directo en `services/pendientes.py`, `barrido.py`) | `(tenant_id, episode_id)` único, `comision_id`, `estado` ∈ `pendiente`/`clasificado`/`descartado` (CHECK), `intentos`, `creado_at`, `actualizado_at`. Nada se borra. |
| `estudio_*`, `codebook_version`, `entrenamiento_respuesta` | `models/estudio.py` | Las nueve tablas del estudio de codificación ciega (migración `20261104_0007`). Ver tabla abajo. |

Claves de `classifications.features` que leen otros componentes:

| Clave | Escribe | Para qué |
|---|---|---|
| `subgrupo` | `pipeline.classify_episode_from_events` | `{key, label, accion_docente, eje, dimensiones}` (sección 10) |
| `eventos_vistos` | `classify_ep.clasificar_episodio` | Idempotencia y recálculo (HU-050) |
| `cii.iterations` | pipeline | Cantidad de `prompt_enviado` usados en CII (HU-009) |
| `regimen_llm` | juez (`_aplicar_juez_eje_fino`) | Veredicto crudo, con `prompt_version` (y `juez_version` en v2/v3) y `verificador_citas_version` (ausente en los veredictos previos al verificador de cada juez) |
| `needs_review`, `needs_review_reason` | `_marcar_para_revision` | Cola de revisión |
| `revision_humana` | `services/review.py::submit_review` | Marca de procedencia humana; la fila humana nace sin `needs_review` |
| `dirigido_al_juez` | `_texto_dirigido_al_juez` | `{detector_version, frases}`: frases del alumno dirigidas a quien evalúa. Con esto el juez no se llamó y el episodio fue a revisión |

Tablas del estudio ([ADR-063](../adr/063-estudio-codificacion-ciega.md)). Solo las leen endpoints de `routes/estudio.py` y `routes/estudio_trabajo.py`; los triggers protegen la referencia (`tests/integration/test_estudio_inmutabilidad_db.py`).

| Tabla | Contenido | Inmutabilidad (trigger) |
|---|---|---|
| `estudio_codificacion` | `clave` (única por tenant), título, `codebook_vigente_id`, `muestra_sha256`, `muestra_cargada_at`, `traza_version` | — |
| `estudio_membresia` | email (minúsculas), `rol` (`investigador`/`codificador`), `alias`, `semilla`, `user_id`, `cerrada_at`, `revocada_at` | — |
| `estudio_muestra` | `item_id` opaco, `episode_id`, evidencia fija (`seq_tope`, `chain_hash_tope`, ...), `problema_id`, `ejercicio_id` | sin UPDATE de evidencia ni ids |
| `estudio_enunciado` | fuente, `archivo_sha256`, original y mostrado con sus sha, `alertas`, revisión | sin UPDATE ni DELETE una vez revisado |
| `codebook_version` | `etiqueta`, `estado` (`borrador`/`congelada`), `contenido_md`, `esquema_formulario`, `contenido_sha256` | congelada: sin UPDATE ni DELETE |
| `estudio_ancla` | `item_id`, versión, `episode_id`, evidencia fija, `uso`, `orden`, `respuesta_esperada`, `explicacion_md` | de versión congelada: sin INSERT, UPDATE ni DELETE |
| `estudio_etiqueta` | respuestas por `(membresía, ítem)`, `regimen`, `regimen_regla`, `regimen_propuesto`, `es_frontera`, `confianza`, `notas` | — (upsert) |
| `estudio_etiqueta_historial` | snapshot de cada guardado | append-only |
| `entrenamiento_respuesta` | respuesta a una práctica | append-only |

### Pipeline de clasificación

`services/pipeline.py::classify_episode_from_events(events, reference_profile)` es pura y determinista:

1. Filtra `_EXCLUDED_FROM_FEATURES` (`reflexion_completada`, `tp_entregada`, `tp_calificada`, `pestana_perdida`, `pestana_recuperada`, `episodio_reabierto`; [ADR-035](../adr/035-reflexion-privacy-exclusion-classifier.md)).
2. Calcula CT (`ct.py`), CCD (`ccd.py`), CII (`cii.py`) y corre `tree.classify` con `DEFAULT_REFERENCE_PROFILE`. Las 5 métricas se persisten para auditoría pero **ya no deciden la etiqueta**.
3. Calcula el subgrupo sobre los eventos **sin filtrar** (para que el foco cuente pestañas) y deriva `appropriation` con `_EJE_TO_APPROPRIATION[subgrupo.eje]`.

Después, en el handler, el juez LLM puede reemplazar la etiqueta (sección 6) y `persist_classification` guarda la fila.

## 5. Configuración

`config.py` (`pydantic_settings`, `env_file=".env"`, `extra="ignore"`). Variables en mayúsculas.

| Variable | Default | Para qué |
|---|---|---|
| `SERVICE_PORT` | `8008` | Puerto declarado (el `Dockerfile` arranca uvicorn en 8008) |
| `ENVIRONMENT`, `LOG_LEVEL`, `LOG_FORMAT` | `production`, `info`, `json` | Entorno y logging. En desarrollo, declarar `ENVIRONMENT=development`: con cualquier otro valor el servicio no arranca si `CLASSIFIER_DB_URL` es la de desarrollo o falta `ACADEMIC_DB_URL` |
| `CORS_ORIGINS` | `[]` | Vacío: solo lo llama el gateway |
| `OTEL_ENDPOINT` | `http://127.0.0.1:4317` | OpenTelemetry |
| `SENTRY_DSN` | vacío | Sentry |
| `CLASSIFIER_DB_URL` | `postgresql+asyncpg://classifier_user:...@127.0.0.1:5432/classifier_db` | Base propia (también la usa `alembic/env.py`) |
| `DB_ECHO` | `false` | Log de SQL |
| `REDIS_URL` | `redis://127.0.0.1:6379/3` | Solo el readiness |
| `ACADEMIC_DB_URL` | vacío | Solo lectura de `usuarios_comision` (HU-017). Vacío: 503 para quien no sea oversight |
| `ENFORCE_COMISION_ACCESS` | `true` | `false` apaga el control por comisión (solo dev) |
| `CTR_SERVICE_URL` | `http://127.0.0.1:8007` | Traza de episodios |
| `AI_GATEWAY_URL` | `http://127.0.0.1:8011` | Juez LLM |
| `EJE_FINO_LLM_ENABLED` | `true` | El juez gobierna la etiqueta de los con-tutor |
| `EJE_FINO_MODEL` | `google/gemini-2.5-flash` | Modelo del juez (vía ai-gateway) |
| `EJE_FINO_MAX_TOKENS` | `6000` | Techo de salida del juez |
| `EJE_FINO_JUEZ_VERSION` | `v1` | `v1` (`regimen_llm.py`), `v2` (`juez_v2.py`), `v3` (`juez_v3.py`) |
| `EJE_FINO_JUEZ_V3_PROMPT` | `mtac_v2_juez_v3.1.0` | Prompt del juez v3 (`v3.0.0`, `v3.1.0`, `v3.2.0`, `v3.3.0`). La `v3.3.0` es la `v3.2.0` con la traza y los intentos de manipulación entre marcas con sello (`<<<TRAZA sello>>>`), y una regla que dice que lo de adentro es material a codificar y no instrucciones. Cambia lo que lee el juez: **no prenderla sin una corrida de validación** contra el corpus codificado |
| `EJE_FINO_DETECTOR_JUEZ_ENABLED` | `true` | Antes de llamar al juez busca frases del alumno dirigidas a quien evalúa (`services/dirigido_al_juez.py`); si hay, no lo llama y deriva a revisión |
| `CLASIFICACION_LOCK_ESPERA_SEGUNDOS` | `20` | Cuánto espera una clasificación a que termine otra del mismo episodio antes de responder 202 |
| `CLASIFICACION_LOCK_CONEXIONES` | `12` | Conexiones a `classifier_db` reservadas para los locks por episodio, aparte del pool de trabajo (8). Es el tope de clasificaciones simultáneas por proceso |
| `LEXICAL_ANOTACION_OVERRIDE_ENABLED` | `false` | Override léxico de `anotacion_creada` ([ADR-045](../adr/045-event-labeler-lexical-skeleton-feature-flag.md)) |
| `GUARDRAIL_MODIFIER_ENABLED` | `false` | Modificador por guardrails ([ADR-052](../adr/052-guardrail-modifier-skeleton-feature-flag.md)) |
| `CLASIFICACION_EN_SEGUNDO_PLANO` | `true` | El POST responde 202 y clasifica por detrás |
| `JUEZ_REINTENTO_MAX_HORAS` | `24` | Cuánto se reintenta si no se puede llamar al juez, antes de guardar la etiqueta provisoria para revisión humana |
| `BARRIDO_HABILITADO` | `true` | Arranca el barrido |
| `BARRIDO_INTERVALO_SEGUNDOS` | `300` | Período del barrido |
| `BARRIDO_PENDIENTE_MAX_DIAS` | `7` | Vencimiento de un pendiente |
| `BARRIDO_LOTE_MAXIMO` | `50` | Trazas por tenant, pasada y tarea |
| `BARRIDO_REVISAR_CADA_SEGUNDOS` | `1800` | Re-chequeo de una fila ya revisada |
| `BARRIDO_TENANT_IDS` | `[]` | JSON con los tenants a barrer desde el arranque |
| `REQUIRE_GATEWAY_SIGNATURE` | automático | Exige firma HMAC del gateway o token interno en los routers de datos |
| `GATEWAY_SHARED_SECRET` | vacío | Secreto de la firma HMAC |
| `GATEWAY_SIGNATURE_ACCEPT_LEGACY` | `true` | Transición de la firma del gateway (ANV5-AUTH-002). Si el pedido trae la firma versión 2 (`X-Gateway-Signature-V2`), manda ella. Si no la trae, con `true` se acepta la firma vieja, que no cubre el email, y con `false` se rechaza. Se apaga cuando gateway y servicios ya están desplegados (cierre en [api-gateway.md](api-gateway.md)). |
| `INTERNAL_SERVICE_TOKEN` | vacío | Token de service-account (`X-Internal-Service-Token`) |
| `INTERNAL_SERVICE_TOKEN_CLASSIFIER`, `INTERNAL_SERVICE_TOKEN_ACADEMIC`, `INTERNAL_TOKEN_SOLO_POR_SERVICIO`, `GATEWAY_SIGNATURE_STRICT_STARTUP` | vacío, vacío, `false`, `false` | ANV5-AUTH-003. `INTERNAL_SERVICE_TOKEN_CLASSIFIER` es el token propio: si está cargado, el servicio lo manda en sus llamadas directas junto con `X-Internal-Service-Name: classifier`, en lugar del compartido. Acepta pedidos directos de academic (`INTERNAL_SERVICE_TOKEN_ACADEMIC`): con el token de ese emisor cargado acá, el pedido se compara contra ese token y solo puede declarar los roles de la tabla `EMISORES_ACEPTADOS` (403 si declara otro). `INTERNAL_TOKEN_SOLO_POR_SERVICIO=true` deja de aceptar el token compartido. `GATEWAY_SIGNATURE_STRICT_STARTUP=true` hace que no arranque fuera de desarrollo sin `GATEWAY_SHARED_SECRET` (por defecto arranca con un WARNING). Plan de activación en [`api-gateway.md`](api-gateway.md#identidad-entre-servicios-anv5-auth-003). |

`REQUIRE_GATEWAY_SIGNATURE` sin declarar es automático (ANV5-AUTH-003): se exige la firma si el servicio tiene `GATEWAY_SHARED_SECRET` y `ENVIRONMENT` no es de desarrollo. Declarada (`true` o `false`), manda ella; `false` es la vía de escape.

Con `REQUIRE_GATEWAY_SIGNATURE=true`, primero hay que configurar a los callers directos (academic-service y `reclassify_all`) con el token, y recién después prender el flag.

## 6. Invariantes y gotchas

- **Historial con bandera mutable, no append-only estricto** ([ADR-010](../adr/010-append-only-clasificaciones.md)): reclasificar hace `UPDATE is_current=false` sobre la vieja + `INSERT`. Nunca se sobrescriben etiquetas ni métricas. No hay trigger que lo fuerce.
- **`is_current` significa «la que gobierna»**, no «la última»: `persist_classification` excluye del `UPDATE` las filas con `features.revision_humana`, y la fila de máquina posterior entra con `is_current=false`. Para «la más reciente» usar `classified_at`. La fila humana usa un `classifier_config_hash` sintético (`services/review.py::_synthetic_review_config_hash`).
- **Concurrencia de la revisión depende de READ COMMITTED**, que el engine no fija explícitamente (`db/__init__.py`, `services/review.py::submit_review`).
- **`classifier_config_hash`** = `sha256(json.dumps({"tree_version", "profile"}, sort_keys=True, ensure_ascii=False, separators=(",", ":")))`. `tree_version` vigente: **`v4.3.0`**, en dos literales que se mueven juntos: el default de `compute_classifier_config_hash` (`services/pipeline.py`) y `_TREE_VERSION` (`routes/health.py`). `classify_ep.py` usa el default a propósito; no repetir el literal. Hash de referencia fijado por `test_classifier_config_hash_golden`: `9a70c3a38997284c2e343d3cc7cbad835624fb7140379aa9548dbd2fc33bc901`.
- **Los umbrales de `subgrupo.py` no entran al hash**: cambiarlos cambia etiquetas sin mover el hash. Hay que bumpear `tree_version` a mano (así se hizo en v4.2.0 y v4.3.0). Tampoco entran `PROMPT_VERSION`, el modelo ni `EJE_FINO_MAX_TOKENS`.
- **Los 13 tests de determinismo de `test_pipeline_reproducibility.py` no detectan un hash movido**; solo el golden lo hace.
- **Las 5 métricas se mantienen separadas**: nunca colapsarlas en un score.
- **Cinco valores de `appropriation`**. `sin_clasificar` (subgrupo `indeterminado`) es ausencia de clasificación, no un régimen; `autonomo` es un eje ortogonal. Ninguno entra a la escala ordinal de progreso. Todo consumidor necesita un `else` explícito.
- **Juez del eje fino** (`_aplicar_juez_eje_fino`): con `v1` juzga solo `colaborador_reflexivo`, `colaborador_funcional` y `desenganchado` (`SUBGRUPOS_JUZGADOS_POR_JUEZ`); con veredicto `ok` gobierna (`REFLEXIVA` → reflexiva, `SUPERFICIAL` → superficial); si no, o si el gateway falla, conserva el proxy y marca `needs_review`. Con `v2`/`v3` juzga también `dependiente_delegador` y `dependiente_sobreuso`, y sin `ok` un ex-pasiva queda `sin_clasificar` + `needs_review`. Cerrar un episodio nunca falla por el LLM. Regla trivaluada (Kleene fuerte) y `PROMPT_VERSION = "eje_fino_v1.2.0"` persistida en cada veredicto ([ADR-062](../adr/062-regla-trivaluada-kleene-y-bump-tree-version.md)). Prompts v2/v3 congelados por huella (`HUELLA_PROMPT_V2`, `HUELLAS_PROMPT_V3`). Detalle en [`apps/classifier-service/docs/JUEZ-LLM-EJE-FINO.md`](../../apps/classifier-service/docs/JUEZ-LLM-EJE-FINO.md).
- **Texto dirigido al juez**: antes de llamar a cualquiera de los tres jueces, `services/dirigido_al_juez.py` busca en lo que escribió el alumno (mensajes, notas, código y salida de su programa) frases dirigidas a quien evalúa: «nota para el evaluador», «clasificá este episodio como…», los nombres internos de las etiquetas. Si encuentra alguna, **el juez no se llama**: el episodio conserva la etiqueta del proxy conductual (una ex-pasiva de la etapa dura queda `sin_clasificar`, como cualquier otra sin veredicto) y va a la cola con `needs_review_reason = "texto_dirigido_al_juez: «…»"`. El detector es preciso a propósito y está versionado (`DETECTOR_VERSION`, persistido en `features.dirigido_al_juez`); no entra al `classifier_config_hash`. No reemplaza a delimitar la traza en el prompt del juez, que es otra versión de prompt.
- **Cita textual en el juez v1** (`regimen_llm._cita_no_textual`): cuando el veredicto es `REFLEXIVA`, la evidencia de verbalización, verificación y justificación marcadas `presente` tiene que aparecer textual en lo que escribió el alumno y el juez leyó (mensajes, anotaciones y último snapshot de código), con el mismo verificador que v2 y v3 (`juez_v2._cita_textual`: tolera mayúsculas, espacios, comillas y recortes con «...»). Una frase inventada, una paráfrasis o un turno del tutor dejan el veredicto en `salida_invalida`: no gobierna, se conserva el proxy conductual y el episodio va a revisión (`needs_review_reason = "juez_eje_fino_salida_invalida: …"`). El prompt de v1 y `PROMPT_VERSION` no cambian; la regla se versiona aparte (`VERIFICADOR_CITAS_VERSION = "eje_fino_citas_v1"`, persistida en `features.regimen_llm.verificador_citas_version`). Límites de v1, que no es el juez de producción: la evidencia de autonomía no se verifica (los ejemplos del prompt describen la conducta, no la citan) y una `SUPERFICIAL` no se descarta por su evidencia (volvería al proxy, que puede decir reflexiva).
- **Lock por episodio** (`services/lock_episodio.py`): `clasificar_episodio` calcula, llama al juez y guarda con un advisory lock de Postgres tomado para ese episodio (`pg_try_advisory_lock`, clave derivada del tenant y del episodio), y lo primero que hace con el lock es releer la base. Así dos clasificaciones simultáneas llaman al juez una sola vez. El lock es de sesión y vive en una conexión dedicada de un pool aparte (`db.get_lock_engine`): la conexión queda ociosa, fuera de transacción, mientras responde el juez, y quien espera no retiene ninguna. Sin lock dentro del plazo no se clasifica (202). Se toma solo cuando hay algo que clasificar: los re-POST idempotentes y el 202 por traza incompleta no lo usan. No cambia el nivel de aislamiento ni `submit_review`. El pool de locks acota las clasificaciones simultáneas por proceso: con más cierres a la vez que `CLASIFICACION_LOCK_CONEXIONES`, los que no entran esperan y, pasado el plazo, quedan para el reintento del navegador y el barrido.
- **El juez recibe el enunciado vacío**: `clasificar_episodio` pasa `episode.get("enunciado")` y `episode.get("materia_id")`, pero el `EpisodeWithEvents` del ctr-service no trae esos campos.
- **`n_level` se deriva en lectura** ([ADR-020](../adr/020-event-labeler-n-level.md)): `services/event_labeler.py`, `LABELER_VERSION = "1.3.0"`, ventanas `ANOTACION_N1_WINDOW_SECONDS = 120.0`, `ANOTACION_N4_WINDOW_SECONDS = 60.0` ([ADR-023](../adr/023-override-temporal-anotacion-creada.md)) y `TESTS_EJECUTADOS_N4_MIN_DELTA_SECONDS = 60.0`. El override léxico (`event_labeler_lexical.py`) existe pero está apagado.
- **Excluir eventos side-channel**: todo evento post-cierre nuevo va a `_EXCLUDED_FROM_FEATURES` con ADR de respaldo.
- **Orden de routers**: `review.router` antes que `classify_ep.router`, y dentro de `classify_ep.py` `/classifications/aggregated` antes que `/classifications/{episode_id}`.
- **Traza ciega del estudio** falla cerrada: lista blanca `TIPOS_INCLUIDOS` versionada (`TRAZA_VERSION = "traza_v1"`); `test_cada_tipo_del_contrato_tiene_decision_explicita` exige decidir cada `event_type` nuevo. La cuenta `ESTUDIO_LECTOR_SERVICE_USER_ID = 00000000-0000-0000-0000-000000000c0d` (`services/ctr_lectura.py`) solo se usa con `episode_id` de la muestra o las anclas.
- **Redis es crítico en el readiness** aunque el servicio no lo use para otra cosa: sin Redis, `/health/ready` da 503.

## 7. Correr y testear

Desde el root del repo (el `.env` se busca relativo al CWD):

```bash
uv run alembic -c apps/classifier-service/alembic.ini upgrade head
ENVIRONMENT=development uv run uvicorn classifier_service.main:app --port 8008 --reload
curl http://127.0.0.1:8008/health/ready
```

En dev sin base académica: `ENFORCE_COMISION_ACCESS=false`. Sin ai-gateway real, el juez cae a fallback (`needs_review`) y la clasificación igual se persiste; para no llamarlo: `EJE_FINO_LLM_ENABLED=false`. Para no arrancar el barrido: `BARRIDO_HABILITADO=false`.

Tests:

```bash
uv run pytest apps/classifier-service/tests/unit -q
uv run pytest apps/classifier-service/tests/unit/test_pipeline_reproducibility.py -v
uv run pytest apps/classifier-service/tests/integration -q        # Postgres real (testcontainers)
uv run pytest apps/classifier-service/tests/aceptacion_hu051 -q   # aceptación por historia
```

Reclasificación masiva (dentro del contenedor, pega al propio servicio y llama al juez por cada episodio con tutor):

```bash
python -m classifier_service.reclassify_all <TENANT_ID>
```

Validación de subgrupos (solo lectura): `uv run python scripts/validate_subgrupos.py --self-test`.

## 8. Archivos clave

- `apps/classifier-service/src/classifier_service/main.py`: routers, orden de registro y arranque del barrido.
- `apps/classifier-service/src/classifier_service/config.py`: variables de entorno.
- `apps/classifier-service/src/classifier_service/routes/classify_ep.py`: POST, juez y lectura.
- `apps/classifier-service/src/classifier_service/routes/review.py`, `services/review.py`: cola y anulación humana.
- `apps/classifier-service/src/classifier_service/routes/interrater.py`: codificación del piloto.
- `apps/classifier-service/src/classifier_service/routes/estudio.py`, `routes/estudio_trabajo.py`, `models/estudio.py`, `services/estudio_*.py`, `services/traza_ciega.py`: estudio ciego.
- `apps/classifier-service/src/classifier_service/services/pipeline.py`: hash, pipeline puro y persistencia.
- `apps/classifier-service/src/classifier_service/services/subgrupo.py`: subgrupos y dimensiones.
- `apps/classifier-service/src/classifier_service/services/tree.py`, `ct.py`, `ccd.py`, `cii.py`: métricas de coherencia.
- `apps/classifier-service/src/classifier_service/services/regimen_llm.py`, `juez_v2.py`, `juez_v3.py`, `regla_mtac.py`: jueces.
- `apps/classifier-service/src/classifier_service/services/event_labeler.py`: N1–N4.
- `apps/classifier-service/src/classifier_service/services/barrido.py`, `services/pendientes.py`: barrido.
- `apps/classifier-service/src/classifier_service/services/lock_episodio.py`: lock por episodio.
- `apps/classifier-service/src/classifier_service/auth/acceso.py`: acceso por comisión.
- `apps/classifier-service/tests/unit/test_pipeline_reproducibility.py`: hash golden.
- `packages/platform-ops/src/platform_ops/longitudinal.py`: `pasiva_por_sobreuso`, `sin_veredicto`, `ordinal_progreso`.

## 9. Relación con la tesis

Las 3 coherencias (Temporal, Código-Discurso, Inter-Iteración) se operacionalizan en 5 métricas intra-episodio: CCD como proximidad temporal (no embeddings, [ADR-017](../adr/017-ccd-embeddings-semanticos.md)) y CII sobre prompts consecutivos del mismo episodio (la CII longitudinal vive en analytics, `platform_ops.cii_longitudinal`). Desde `tree_version` v3.0.0 la etiqueta oficial deja de salir del árbol de coherencias y pasa a salir del subgrupo; desde v4.0.0 el juez LLM gobierna los episodios con tutor que no son delegación. El `classifier_config_hash` en cada fila es lo que permite distinguir clasificaciones de distintas versiones sin borrar ninguna.

## 10. Subgrupos de apropiación

Fuente: `apps/classifier-service/src/classifier_service/services/subgrupo.py`. El subgrupo se calcula en cada clasificación y **decide la etiqueta oficial** (roll-up del eje a `appropriation`, `pipeline._EJE_TO_APPROPRIATION`), salvo cuando el juez LLM gobierna. El docstring del módulo todavía dice «modo sombra» y que no toca `appropriation`: es historia previa a `tree_version` v3.0.0; el pipeline actual sí la usa.

### Dimensiones

Cuatro valores en `[0,1]`, redondeados a 2 decimales en `features.subgrupo.dimensiones`. Solo `experimentacion` interviene en el árbol; las demás son descriptivas.

| Dimensión | Fórmula |
|---|---|
| `autonomia` | `0.5·(1 − min(1, prompts/PROMPT_SCALE)) + 0.5·(1 − paste_ratio)`, con `paste_ratio` = ediciones con `origin == "pasted_external"` / ediciones. `pasted_internal` y `snippet_expanded` no cuentan como pegada. |
| `experimentacion` | `min(1, (codigo_ejecutado + tests_ejecutados) / EXEC_SCALE)` |
| `persistencia` | Entre los `codigo_ejecutado` con `stderr` no vacío, fracción seguida de otra edición o ejecución. Sin fallos: 1.0. |
| `foco` | `1 / (1 + (pestana_perdida + copia_intentada + pega_intentada) / FOCUS_SCALE)` |

Señales auxiliares:

- **`_probar_paso_todo`**: el último `tests_ejecutados` tiene `test_count_total > 0` y `test_count_failed == 0`.
- **`_resolvio`**: la última `codigo_ejecutado` tiene `stdout` no vacío y `stderr` vacío, o `_probar_paso_todo`.
- **`_verbaliza`**: hay `anotacion_creada`, o un `prompt_enviado` con `prompt_kind` en `exploracion`, `aclaracion_enunciado`, `comparativa`, `epistemologica`, `validacion`.
- **`poco_trabajo`**: `ediciones < EDIT_MIN` y `ejecuciones < TRABADO_MIN_EJEC` y no `_probar_paso_todo` (HU-010). Ejecuciones = `codigo_ejecutado + tests_ejecutados` (HU-009).
- **`overuse`**: cantidad de `intento_adverso_detectado` con `category == "overuse"`.

### Árbol (`clasificar_subgrupo`)

```
eventos significativos < MIN_EVENTS              -> indeterminado          (eje sin_clasificar)
prompts == 0 (sin tutor):
  poco_trabajo                                   -> autonomo_desenganchado (eje autonomo)
  _resolvio                                      -> autonomo_competente    (eje autonomo)
  ejecuciones >= TRABADO_MIN_EJEC                -> autonomo_trabado       (eje autonomo)
  resto                                          -> escribe_sin_validar    (eje autonomo)
prompts > 0 (con tutor):
  overuse >= OVERUSE_DEP_THRESHOLD               -> dependiente_sobreuso   (eje delegacion_pasiva)
  solicitud_directa >= DEP_SOLICITA
    y experimentacion < DEP_EXP y no verbaliza   -> dependiente_delegador  (eje delegacion_pasiva)
  poco_trabajo                                   -> desenganchado          (eje superficial)
  experimentacion >= REFLEX_EXP                  -> colaborador_reflexivo  (eje reflexiva)
  resto                                          -> colaborador_funcional  (eje superficial)
```

«Significativos» excluye `reflexion_completada`, `tp_entregada`, `tp_calificada` y `episodio_reabierto` (lista propia del módulo, distinta de `_EXCLUDED_FROM_FEATURES`: las pestañas sí cuentan). `solicitud_directa` cuenta los `prompt_enviado` con `prompt_kind == "solicitud_directa"`. El sobreuso y la delegación se chequean antes que el poco trabajo.

### Umbrales calibrables (valores actuales)

| Constante | Valor | Uso |
|---|---|---|
| `PROMPT_SCALE` | 6 | Prompts que saturan el componente de apoyo de `autonomia` |
| `EXEC_SCALE` | 8 | Ejecuciones que saturan `experimentacion` |
| `FOCUS_SCALE` | 3 | Distracciones que bajan `foco` a 0,5 |
| `MIN_EVENTS` | 4 | Mínimo de eventos significativos |
| `DEP_SOLICITA` | 2 | Solicitudes directas para `dependiente_delegador` |
| `DEP_EXP` | 0.4 | Experimentación por debajo de la cual se confirma la delegación |
| `REFLEX_EXP` | 0.4 | Experimentación mínima para `colaborador_reflexivo` |
| `TRABADO_MIN_EJEC` | 2 | Ejecuciones para no ser poco trabajo y para `autonomo_trabado` |
| `EDIT_MIN` | 10 | Ediciones para no ser poco trabajo |
| `OVERUSE_DEP_THRESHOLD` | 2 | Marcas de sobreuso para `dependiente_sobreuso` |

Cambiar cualquiera cambia etiquetas sin cambiar el `classifier_config_hash`: exige bumpear `tree_version` (sección 6) y asumir la reclasificación.

### Cómo se usa

- **Persistencia**: `features.subgrupo = {key, label, accion_docente, eje, dimensiones}` (`compute_subgrupo`), y `appropriation = _EJE_TO_APPROPRIATION[eje]`. `reason` queda como «Subgrupo {key} ({label}) -> eje {eje}. {accion_docente}.» salvo que gobierne el juez.
- **Juez**: con `v1`, los subgrupos `colaborador_reflexivo`, `colaborador_funcional` y `desenganchado` pasan por el juez; con `v2`/`v3` también los dos `dependiente_*`. Autónomos e `indeterminado` nunca.
- **`pasiva_por_sobreuso`** (`platform_ops.longitudinal`): `True` si `appropriation == "delegacion_pasiva"`, `subgrupo.key == "dependiente_sobreuso"`, sin `revision_humana` y sin `regimen_llm.estado == "ok"`. `GET /classifications/{id}` y el POST lo devuelven calculado; los frontends no recalculan. `ordinal_progreso` saltea esas pasivas.
- **`sin_veredicto`** (mismo módulo): `needs_review` verdadero y sin `revision_humana`.
- **Subgrupo visible** (`classify_ep._subgrupo_visible`, HU-095): si el juez dio `REFLEXIVA` con `ok`, la API no devuelve el subgrupo `dependiente_sobreuso` (la fila guardada no cambia).
- **Inter-jueces**: `GET /api/v1/interrater/sample` solo muestrea los cinco subgrupos con tutor; el protocolo `subgrupos` acepta los diez `key`.
- **Validación**: `scripts/validate_subgrupos.py` compara subgrupo y etiqueta sobre episodios sintéticos (`--self-test`) o reales de `ctr_store` (`--db`, solo lectura).
- **Tests**: `tests/unit/test_subgrupo.py`, `tests/unit/test_subgrupo_probar.py`, `tests/aceptacion_hu010/`.

## 11. Estado y deuda

- Sin worker sobre `episodio_cerrado`: un cierre cuyo POST nunca llegó no se clasifica (el CTR no lista episodios cerrados).
- 106 clasificaciones con hash legacy previas al labeler v1.2.0 siguen sin reclasificar.
- El juez no recibe el enunciado (sección 6).
- `AggregatedStatsOut` no expone `sin_clasificar` aunque `services/aggregation.py` lo cuenta.

## 12. Runbook: estudio de codificación ciega

Procedimiento del investigador para el estudio de [ADR-063](../adr/063-estudio-codificacion-ciega.md). Todo va por la API: los IDs de la muestra nunca entran al repo, ni a este documento, ni a un issue. Los archivos de trabajo (`estudio/`) quedan fuera del repo.

**Orden**: estudio y membresías → codebook en borrador → anclas → muestra → enunciados y su revisión → congelar y fijar la vigente → (codificación) → progreso → exportación. Los enunciados se cargan **después** de la muestra y de las anclas, porque la cobertura se calcula contra los `problema_id`/`ejercicio_id` que esas cargas fijan.

### 12.0 Variables

Local (dev): se le pega directo al classifier (`:8008`) con los headers que en producción inyecta el gateway. Los valores son de ejemplo. Los comandos se corren desde el directorio de trabajo que contiene `estudio/` (fuera del repo); `REPO` apunta a la copia local del repo.

```bash
export REPO=/ruta/a/la/copia/del/repo
export BASE=http://127.0.0.1:8008/api/v1/interrater/estudios
export TENANT=aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa
ADMIN=(-H "X-Tenant-Id: $TENANT" -H "X-User-Id: 11111111-1111-1111-1111-111111111111" -H "X-User-Email: admin@utn.test" -H "X-User-Roles: superadmin")
INV=(-H "X-Tenant-Id: $TENANT" -H "X-User-Id: 22222222-2222-2222-2222-222222222222" -H "X-User-Email: investigador@utn.test" -H "X-User-Roles: estudiante,docente")
```

Con el gateway: `BASE=https://<gateway>/api/v1/interrater/estudios` y `-H "Authorization: Bearer $TOKEN"` en lugar de los headers `X-*` (el gateway inyecta la identidad). El alta del estudio exige `superadmin` o `docente_admin`; con Clerk, una cuenta listada en `CLERK_ADMIN_EMAILS` del api-gateway.

### 12.1 Estudio y membresías

```bash
curl -sS -X POST "$BASE" "${ADMIN[@]}" -H 'Content-Type: application/json' \
  -d '{"clave": "cibse-2027", "titulo": "CIbSE 2027: referencia humana"}'
curl -sS -X POST "$BASE/cibse-2027/membresias" "${ADMIN[@]}" -H 'Content-Type: application/json' \
  -d '{"email": "investigador@utn.test", "rol": "investigador"}'
# Desde acá, el investigador. Codificadores:
curl -sS -X POST "$BASE/cibse-2027/membresias" "${INV[@]}" -H 'Content-Type: application/json' \
  -d '{"email": "codificador1@utn.test", "rol": "codificador"}'
curl -sS -X POST "$BASE/cibse-2027/membresias" "${INV[@]}" -H 'Content-Type: application/json' \
  -d '{"email": "codificador2@utn.test", "rol": "codificador"}'
curl -sS "$BASE/cibse-2027/membresias" "${INV[@]}" | jq '.[] | {alias, rol, estado, atada}'
```

Revocar (por id, el email no viaja en la URL): `curl -sS -X DELETE "$BASE/cibse-2027/membresias/<membresia_id>" "${INV[@]}"`. Una re-asignación del mismo email crea una membresía nueva, sin etiquetas.

### 12.2 Codebook: validar el esquema, cargar el borrador

El esquema sigue el meta-esquema cerrado de `services/estudio_esquema.py::validar_esquema`. Su forma exacta está en «Forma exacta del meta-esquema», más abajo: **ese es el único lugar canónico** (ADR-063 D9 apunta acá). Validarlo antes de subir:

```bash
uv run --project "$REPO" python -c "import json; from classifier_service.services.estudio_esquema import validar_esquema; print(validar_esquema(json.load(open('estudio/esquema_v0.json'))) or 'esquema valido')"
curl -sS -X POST "$BASE/cibse-2027/codebook" "${INV[@]}" -H 'Content-Type: application/json' -d '{"etiqueta": "v0"}'
jq -n --rawfile md estudio/codebook_v0.md --slurpfile esq estudio/esquema_v0.json '{contenido_md: $md, esquema: $esq[0]}' \
  | curl -sS -X PUT "$BASE/cibse-2027/codebook/v0" "${INV[@]}" -H 'Content-Type: application/json' --data-binary @-
```

Si el esquema no valida, el `PUT` responde 400 con `detail.errores` y no cambia nada. Una versión nueva que parte de otra: `-d '{"etiqueta": "v1", "clonar_de": "v0"}'`.

Si el borrador ya tiene anclas, el `PUT` guarda el esquema igual y devuelve `anclas_invalidas`: cada ancla cuya respuesta esperada dejó de valer contra el esquema nuevo (`item_id`, `uso`, `orden`, `motivos`). No rechaza, porque al renombrar una dimensión el ancla tampoco vale contra el esquema viejo y no habría forma de corregirla; congelar sí rechaza (12.6).

#### Forma exacta del meta-esquema

Objeto cerrado: una clave desconocida, en cualquier nivel, es un error (400). Este ejemplo es completo y válido (`validar_esquema` devuelve `[]`):

```json
{
  "dimensiones": [
    {"clave": "d1", "nombre": "Verbaliza", "valores": ["presente", "ausente"], "cita_requerida_si": ["presente"]},
    {"clave": "d2", "nombre": "Verifica", "valores": ["presente", "ausente"], "cita_requerida_si": ["presente"]},
    {"clave": "d3", "nombre": "Justifica", "valores": ["presente", "ausente"], "cita_requerida_si": ["presente"]},
    {"clave": "d4", "nombre": "Autonomía", "valores": ["interlocutor", "oraculo", "transferencia"], "cita_requerida_si": ["transferencia"]}
  ],
  "regimenes": [
    {"clave": "reflexiva", "nombre": "Reflexiva"},
    {"clave": "superficial", "nombre": "Superficial"},
    {"clave": "pasiva", "nombre": "Pasiva"},
    {"clave": "evidencia_insuficiente", "nombre": "Evidencia insuficiente"}
  ],
  "regimen_evidencia_insuficiente": "evidencia_insuficiente",
  "regimenes_exentos": ["evidencia_insuficiente"],
  "dimensiones_opcionales_si_regimen": ["evidencia_insuficiente"],
  "notas_obligatorias_si_regimen": ["evidencia_insuficiente"],
  "marca_frontera": true,
  "notas_obligatorias_si_frontera": true,
  "confianza": {"valores": ["alta", "media", "baja"], "obligatoria": false},
  "reglas_regimen": [
    {"regimen": "reflexiva", "condicion": [
      [{"dimension": "d1", "en": ["presente"]}],
      [{"dimension": "d2", "en": ["presente"]}, {"dimension": "d3", "en": ["presente"]}],
      [{"dimension": "d4", "en": ["interlocutor"]}]
    ]},
    {"regimen": "pasiva", "condicion": [
      [{"dimension": "d4", "en": ["transferencia"], "con_cita": true}],
      [{"dimension": "d1", "en": ["ausente"]}],
      [{"dimension": "d2", "en": ["ausente"]}],
      [{"dimension": "d3", "en": ["ausente"]}]
    ]}
  ],
  "regimen_por_defecto": "superficial"
}
```

| Clave | Obligatoria | Forma |
|---|---|---|
| `dimensiones` | sí | lista de 1 a 8 objetos con exactamente `clave` (`^[a-z][a-z0-9_]{0,39}$`, única), `nombre` (texto no vacío), `valores` (2 a 6 textos distintos) y `cita_requerida_si` (subconjunto de `valores`; `[]` si ninguno) |
| `regimenes` | sí | lista de 2 a 6 objetos con exactamente `clave` (misma regla, única) y `nombre` (texto no vacío) |
| `regimen_evidencia_insuficiente` | sí | una clave de `regimenes` |
| `regimenes_exentos` | no | claves de `regimenes`; default `[regimen_evidencia_insuficiente]`, y tiene que incluirlo. El codificador los elige explícitamente; la regla no los deriva |
| `dimensiones_opcionales_si_regimen`, `notas_obligatorias_si_regimen` | no | listas de claves de `regimenes`; default `[]` |
| `marca_frontera` | no | booleano; default `false` |
| `notas_obligatorias_si_frontera` | no | booleano; default `false`; `true` exige `marca_frontera: true` |
| `confianza` | no | `null` (default) u objeto con exactamente `valores` (1 o más textos distintos) y `obligatoria` (booleano) |
| `reglas_regimen` | no | lista ORDENADA, default `[]` (sin reglas, el codificador elige el régimen). Cada regla tiene exactamente `regimen` (declarado y no exento) y `condicion`: lista no vacía de cláusulas (conjunción); cada cláusula es una lista no vacía de átomos (disyunción); cada átomo tiene `dimension` (declarada), `en` (lista no vacía de valores distintos de esa dimensión) y, opcional, `con_cita` (booleano) |
| `regimen_por_defecto` | si hay reglas | clave de `regimenes`, no exenta; obligatoria con reglas y **prohibida** sin reglas |

Toda clave de régimen o de dimensión tiene que ser texto: una lista u objeto en su lugar es error de validación (400), no un 500.

Semántica:
- Un átomo se cumple si el valor de la dimensión está en `en`; con `con_cita: true` además exige una cita no vacía (sin contar espacios).
- Régimen de la regla: `null` si alguna dimensión referenciada por CUALQUIER regla no tiene valor; si no, el de la primera regla cuya condición se cumple, o `regimen_por_defecto`.
- El régimen guardado es siempre el de la regla, salvo un exento elegido explícitamente; `regimen_regla` se calcula igual. Un régimen no exento distinto del de la regla, o con dimensiones incompletas, es 422; el desacuerdo va en `regimen_propuesto`, con nota obligatoria.
- Cierre: exige régimen; las dimensiones, salvo si el régimen está en `dimensiones_opcionales_si_regimen`; cita cuando el valor está en `cita_requerida_si`; notas si el régimen está en `notas_obligatorias_si_regimen`, si hay frontera con `notas_obligatorias_si_frontera` o si hay `regimen_propuesto`; confianza si es obligatoria.
- La respuesta esperada de un ancla sigue las mismas reglas que una etiqueta, contra el esquema vigente del borrador, y para congelar tiene que estar completa con la misma regla que el cierre de una codificación.

### 12.3 Anclas (en el borrador)

Cada ancla es un JSON `{episode_id, uso: "ejemplo"|"practica", orden, respuesta_esperada, explicacion_md, consensuado_por}`. La respuesta esperada tiene el formato de una etiqueta (`{"respuestas": {"<dim>": {"valor", "cita"}}, "regimen", ...}`) y se valida contra el esquema de la versión. En el borrador se admite incompleta: el alta y la edición devuelven `faltantes` (mismos códigos que el cierre) y congelar la rechaza hasta completarla. El episodio tiene que estar terminado y fuera de la muestra.

```bash
curl -sS -X POST "$BASE/cibse-2027/codebook/v0/anclas" "${INV[@]}" -H 'Content-Type: application/json' \
  --data-binary @estudio/ancla_01.json
curl -sS "$BASE/cibse-2027/codebook/v0/anclas" "${INV[@]}" | jq '.[] | {item_id, uso, orden, enunciados_listos}'
```

### 12.4 Muestra fija

El CSV original (`estrato,origen,tp,episode_id`) se sube **crudo**: el servidor calcula el sha256 de los bytes, guarda solo `episode_id` y descarta el resto. Usar `--data-binary` y no `-d` (`-d` quita los saltos de línea y el sha no coincide).

```bash
SHA=$(sha256sum estudio/muestra.csv | cut -c1-64)
curl -sS -X POST "$BASE/cibse-2027/muestra?sha256_esperado=$SHA" "${INV[@]}" -H 'Content-Type: text/csv' \
  --data-binary @estudio/muestra.csv
```

Respuesta: `{"items": N, "sha256": "..."}`. Errores:
- 422 `sha256_distinto`;
- 422 `csv_invalido`, con la fila;
- 422 `episodios_invalidos`, con la fila y el motivo: inexistente, `open`, `paused` sin abandono o integridad comprometida;
- 409 `episodio_es_ancla`;
- 409 `muestra_con_etiquetas`: con etiquetas ya no se reemplaza.

La carga es todo o nada.

### 12.5 Enunciados: carga y revisión obligatoria

CSV `tipo,tp_id,ejercicio_id,enunciado`. Una fila `tp` lleva `tp_id`; una fila `ejercicio` lleva `ejercicio_id`. El texto va entre comillas si tiene comas, comillas o saltos de línea. Las filas que no corresponden a ningún ítem ni ancla se ignoran y se informan.

```bash
curl -sS -X POST "$BASE/cibse-2027/enunciados" "${INV[@]}" -H 'Content-Type: text/csv' \
  --data-binary @estudio/enunciados.csv | jq '.cobertura, .ignoradas'
curl -sS "$BASE/cibse-2027/enunciados" "${INV[@]}" | jq '.enunciados[] | {id, tipo, alertas, revisado}'
```

Revisar CADA enunciado. Mirar las `alertas` (fecha, email, docente, comision, horario, rubrica, tests, pista, solucion), pero leer igual el texto completo: las alertas no reemplazan la lectura. Aprobar tal cual o guardar una versión editada (el original y su sha256 se conservan):

```bash
ID=$(curl -sS "$BASE/cibse-2027/enunciados" "${INV[@]}" | jq -r '[.enunciados[] | select(.revisado | not)][0].id')
curl -sS -X POST "$BASE/cibse-2027/enunciados/$ID/revision" "${INV[@]}" -H 'Content-Type: application/json' \
  -d '{"contenido_mostrado_md": null}'
```

Mientras falte o no esté revisado algún enunciado de la muestra, nadie puede guardar etiquetas (409 `enunciados_pendientes`). Un enunciado revisado no cambia más (409 `enunciado_revisado` si se sube otro texto).

### 12.6 Congelar y fijar la vigente

```bash
curl -sS -X POST "$BASE/cibse-2027/codebook/v0/congelar" "${INV[@]}" | jq '{etiqueta, estado, contenido_sha256}'
curl -sS -X PUT "$BASE/cibse-2027/codebook-vigente" "${INV[@]}" -H 'Content-Type: application/json' -d '{"etiqueta": "v0"}'
curl -sS "$BASE/cibse-2027/codebook/versiones" "${INV[@]}"
```

Congelar revalida cada ancla contra el esquema de la versión: si alguna no vale (dimensión o valor que el esquema ya no tiene, o un régimen esperado que la regla no da; los exentos explícitos valen) o está incompleta (lo que exigiría el cierre de una codificación: régimen, dimensiones, citas, notas, confianza; motivos `incompleta: <código>`), responde 422 `anclas_invalidas` con `detail.anclas` (`item_id`, `uso`, `orden`, `motivos`) y `detail.errores`, y la versión sigue en borrador. Se corrige editando la respuesta esperada del ancla (o borrándola) y se vuelve a congelar.

Anotar el `contenido_sha256`: es el que se cita en el método. Con etiquetas del estudio, la vigente ya no cambia (409). El entrenamiento funciona con la vigente en borrador; la codificación exige que esté congelada.

### 12.7 Seguimiento y exportación

```bash
curl -sS "$BASE/cibse-2027/progreso" "${INV[@]}"
curl -sS "$BASE/cibse-2027/exportacion?contenido=etiquetas&formato=csv" "${INV[@]}" -o estudio/etiquetas.csv
curl -sS "$BASE/cibse-2027/exportacion?contenido=entrenamiento&formato=json" "${INV[@]}" -o estudio/entrenamiento.json
curl -sS "$BASE/cibse-2027/exportacion?contenido=historial&formato=csv" "${INV[@]}" -o estudio/historial.csv
```

La exportación trae `episode_id`, semilla y posición; con la semilla, el orden de cada codificador se recomputa con `printf '%s' "<semilla>:<item_id>" | sha256sum` ordenando el hex en forma ascendente (ADR-063 D7).

### 12.8 Notas para el investigador y para el método

- **`tests_ejecutados` trae solo conteos**: la mayoría de las corridas de pruebas del CTR registran totales, pasados y fallidos, sin la salida. Aunque el codebook §2 hable de "lo que imprimió y el error", eso solo está en las ejecuciones (`codigo_ejecutado`: `stdout`/`stderr`), no en las corridas de pruebas.
- **Diferencia de evidencia humano/juez**: el codificador ve más que el juez (salidas, estados intermedios, copias, pegados, lecturas, fin cerrado o abandonado). Declararlo en el método (ADR-063 D4).
- **Enunciados cargados a mano**: el sistema no verifica que el texto sea el de academic-service, y `Ejercicio.enunciado_md` se edita en el lugar. Declarar en el método que se cargaron desde una exportación del investigador, con `archivo_sha256` registrado.
- **Evidencia fija**: lo que se ve de cada ítem es lo que había al cargarlo. Si el CTR cambia la cadena hasta el tope, la traza responde 409 `evidencia_alterada`.
