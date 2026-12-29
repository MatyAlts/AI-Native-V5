# ctr-service

## 1. Qué hace

Persiste el CTR (Cuaderno de Trabajo Reflexivo) de cada episodio como una cadena criptográfica SHA-256 **append-only**. Recibe eventos por HTTP, los publica en un bus Redis Streams particionado por episodio, y un worker por partición los valida (orden de `seq`), calcula `self_hash`/`chain_hash` y los guarda en Postgres. También sirve la lectura y la verificación de la cadena, y al cerrarse un episodio pide la attestation externa (ADR-021).

Pertenece al **plano pedagógico-evaluativo**. Es la fuente de verdad inmutable que consumen el classifier-service, el analytics-service y el export académico.

## 2. Puerto, base y dependencias

| Ítem | Valor |
|---|---|
| Puerto HTTP | `8007` |
| Base | `ctr_store` (Postgres, usuario `ctr_user`), tablas con RLS forzado por `tenant_id` |
| Bus | Redis Streams `ctr.p0` … `ctr.p7`, DLQ `ctr.dead`, attestation `attestation.requests` |
| Lectura auxiliar | conexión de solo lectura a `academic_main` (`ACADEMIC_DB_URL`) para resolver la membresía docente↔comisión |
| Paquetes del workspace | `platform-contracts`, `platform-observability`, `platform-ops` (`set_tenant_rls`) |

Productores: el tutor-service (único rol de publicación junto a `superadmin`). Lectores: tutor-service, classifier-service (`classifier_worker`), docentes y web-admin vía los alias `/api/v1/audit/*` del api-gateway.

## 3. Endpoints

Todos reciben la identidad por los headers `X-Tenant-Id`, `X-User-Id`, `X-User-Roles` que inyecta el api-gateway (`auth/dependencies.py`). Roles: `PUBLISH_ROLES = ("tutor_service", "superadmin")`, `READ_ROLES = ("docente", "docente_admin", "superadmin", "tutor_service", "classifier_worker", "estudiante")`. `estudiante` está para que el dueño lea su episodio cuando no trae `docente` (ANV5-AUTH-001); el rol no abre nada solo, cada ruta comprueba después el objeto.

| Método | Ruta | Quién lo llama | Qué hace |
|---|---|---|---|
| POST | `/api/v1/events` | tutor-service | Publica el evento en `ctr.p{shard}` y responde **202** con `message_id` y `partition`. 403 si el `tenant_id` del evento no es el de la identidad del pedido, sin excepción por rol: `superadmin` es de su tenant (ADR-067). La persistencia es asíncrona. |
| GET | `/api/v1/episodes/open-match` | tutor-service | Busca un episodio `open`/`paused` del mismo `(alumno, problema, ejercicio)` para reanudarlo en vez de abrir otro. Query: `student_pseudonym`, `problema_id`, `ejercicio_id` opcional. Devuelve `null` si no hay. Solo cuentas de servicio, supervisión o el propio alumno (403 al resto). |
| GET | `/api/v1/episodes/closed-match` | tutor-service | Igual pero sobre el episodio `closed` más reciente (por `closed_at`, nulos al final). Solo lectura; se usa para heredar el último código al reabrir. Mismo control de acceso. |
| GET | `/api/v1/episodes/{id}` | servicios internos | Episodio con todos sus eventos ordenados por `seq`. Incluye `seq_perdidos` y `proximo_seq` (`events_count + seq_perdidos`): quien emite al CTR toma el próximo `seq` de `proximo_seq`, no de `events_count`. |
| POST | `/api/v1/episodes/{id}/verify` | servicios internos | Recalcula la cadena y devuelve `valid`, `events_count`, `failing_seq`, `integrity_compromised`, los cuatro chequeos (`hashes_validos`, `seq_contiguo`, `conteo_coincide`, `ancla_coincide`) y, si faltan `seq`, el detalle del hueco (ver "Verify con huecos"). |
| GET | `/api/v1/audit/episodes/{id}` | web-admin vía api-gateway | Alias del `GET /episodes/{id}` (ADR-031). |
| POST | `/api/v1/audit/episodes/{id}/verify` | web-admin vía api-gateway | Alias del verify (ADR-031). |
| GET | `/health`, `/health/ready` | probes | 200 si DB, Redis y los heartbeats de las 8 particiones están OK; si no, 503 con `status: degraded`. |
| GET | `/health/live` | probes | 200 si el proceso corre. |
| GET | `/` | — | Identificación del servicio. |

**Gate de lectura** (`assert_puede_leer_episodio`, HU-017): los roles de oversight y las cuentas de servicio pasan; el dueño del episodio lee el suyo; el resto tiene que ser miembro de la comisión en `usuarios_comision` (403 si no). Sin `ACADEMIC_DB_URL` el gate **falla cerrado** con 503. En dev sin base académica se apaga con `ENFORCE_COMISION_ACCESS=false`.

Del api-gateway solo está expuesto el prefijo `/api/v1/audit` (`apps/api-gateway/src/api_gateway/routes/proxy.py`). `/api/v1/events` y `/api/v1/episodes/*` del CTR son internos: en el gateway `/api/v1/episodes` va al tutor-service.

### Workers y streams

| Proceso | Comando | Qué hace |
|---|---|---|
| Partition worker | `python -m ctr_service.workers.partition_worker --partition N` | Consumer group `ctr_workers`, lee `ctr.pN` de a 32 mensajes (`block_ms=2000`). Lockea el episodio (`SELECT … FOR UPDATE`), valida `seq == events_count + seq_perdidos`, calcula hashes, inserta con `ON CONFLICT DO NOTHING` sobre `(tenant_id, event_uuid)` y actualiza el episodio en la misma transacción. Renueva `ctr:worker:heartbeat:N` (TTL 60 s). Reclama pendientes viejos con `XAUTOCLAIM` (idle ≥ 60 s). |
| Integrity checker | `python -m ctr_service.workers.integrity_checker [--limit N] [--since-hours H]` | Job batch: recalcula la cadena de episodios cerrados (default últimas 24 h), marca `integrity_compromised` los que fallen y sale con código 1 si encontró corruptos nuevos. |
| wait_redis | `python -m ctr_service.workers.wait_redis --timeout 120 --interval 2` | Espera un `PING` real a Redis antes de arrancar (lo usa el entrypoint). |

Detalles del worker que importan:

- **Errores transitorios** (Redis/DB caídos) se reintentan sin tope y **no** cuentan para la DLQ. Solo un fallo de procesamiento repetido `MAX_ATTEMPTS = 3` veces va a `ctr.dead` y a la tabla `dead_letters`, y marca el episodio `integrity_compromised=true` (es un hueco de ingesta, no una adulteración del alumno).
- **Un evento que llega antes que su anterior se reintenta enseguida.** Dos eventos del mismo episodio publicados casi a la vez pueden llegar al stream en orden inverso (típico: `episodio_cerrado` delante del `tutor_respondio` del último turno). El worker guarda en memoria el que llegó adelantado (`SeqAdelantadoError`) y lo vuelve a intentar al terminar cada lote, en orden de `seq`; entra en cuanto su anterior se guardó, sin esperar el minuto del reclamo (`claim_min_idle_ms`). No cuenta intentos, no manda nada a la DLQ y no registra huecos: si el anterior no llega en `ADELANTADO_ESPERA_MAX_SEGUNDOS` (10 s), o el worker se reinicia, vale el camino de siempre (reclamo, tres intentos, DLQ y hueco).
- **Un evento descartado deja un hueco visible** (ANV5-CTR-006). Si el evento que va a la DLQ había consumido un `seq` (su `seq` es el esperado o uno posterior), ese rango queda sin ocupar: en la misma transacción se guarda en `dead_letters.hueco_desde`/`hueco_hasta` y `episodes.seq_perdidos` avanza. Los eventos siguientes se persisten con su propio `seq` y su `prev_chain_hash` es el `chain_hash` del último evento persistido, así que la cadena de lo guardado se verifica con las fórmulas de siempre. Un evento adelantado (`seq` mayor al esperado) registra también los `seq` anteriores que nunca llegaron. Un evento con un `seq` ya ocupado (contador del tutor atrasado) no deja hueco: queda solo la fila de `dead_letters`. Un salto mayor que `MAX_SEQ_SALTEADOS` (1000) no se registra como hueco. Antes el worker reponía el contador del tutor a `events_count` y un evento posterior ocupaba el `seq` del perdido: la cadena quedaba contigua y la pérdida no se veía.
- Tras mandar un evento a la DLQ el worker **comprueba el contador `tutor:seq:{episode_id}`** del tutor-service: si quedó por debajo del próximo `seq` de la cadena lo sube (compare-and-set, TTL 6 h); **nunca lo baja**, salvo en el salto que supera `MAX_SEQ_SALTEADOS`. Si no puede, borra `tutor:session:{episode_id}` para que el tutor lo reconstruya. Es la única key de otro servicio que el CTR toca.
- Transiciones de `Episode.estado`: `episodio_abandonado` → `paused` (ADR-055); `episodio_cerrado` → `closed` + `closed_at`; cualquier evento posterior sobre `paused` o `integrity_compromised` → `open` (la bandera `integrity_compromised` no se borra). La rama `episodio_reabierto` existe pero ya no la emite nadie.
- Post-commit de un `episodio_cerrado` publica en `attestation.requests` (`services/attestation_producer.py`) `{episode_id, tenant_id, final_chain_hash, total_events, ts_episode_closed}` con el `ts` normalizado a sufijo `Z`. Es **fail-soft**: si Redis falla, el cierre ya quedó commiteado y se sigue.
- **El pedido de attestation sale de lo persistido** (ANV5-CTR-002): `_pedido_de_attestation` toma el episodio y su tenant de la fila del episodio, y el hash final y el total de la cola de la cadena releída de la base en la misma transacción. Si la cola no es el cierre recién insertado, el episodio se cierra igual y no se pide attestation (log `attestation_no_pedida`).
- **Un episodio con `seq_perdidos > 0` se cierra sin pedir attestation** (ANV5-CTR-006, log `attestation_no_pedida motivo=seq_perdidos`). El buffer firmado (`final_chain_hash` + `total_events`) no tiene dónde decir que faltan eventos, y firmarlo sería atestiguar como completa una traza que no lo es. El buffer no cambia. `scripts/reconciliar-attestations.py` lista estos episodios aparte.
- **MAC del pedido** (ANV5-CTR-002): con `ATTESTATION_REQUEST_HMAC_KEY` cargada, el mensaje lleva además `mac` (HMAC-SHA256 en hex) y `mac_version` (`v1`). El MAC cubre `json.dumps(["attestation-request","v1",episode_id,tenant_id,final_chain_hash,total_events,ts_episode_closed], separators=(",",":"))`; es un control aparte del buffer que firma Ed25519, que no cambia. El mismo cálculo está en el attestation-service y los tests de los dos lados fijan el mismo vector. Sin la clave el pedido sale sin MAC y el worker lo avisa al arrancar.
- **El tenant del mensaje se coteja** (ANV5-CTR-002): si el episodio ya existe y su tenant no es el del mensaje, el mensaje va directo a `ctr.dead` con `causa=tenant_no_coincide` y log `ctr_mensaje_rechazado`, sin reintentos y sin tocar la base (ni `dead_letters`, ni la bandera del episodio, ni el contador de seq). Con el rol de servicio y RLS ese episodio ni se ve y el mensaje cae en "episodio inexistente"; el chequeo cubre una conexión que saltea RLS. En el primer evento (`episodio_abierto`) no hay nada persistido contra qué cotejar: el tenant del mensaje funda el episodio.

## 4. Modelos y tablas (`ctr_store`)

| Tabla | Contenido |
|---|---|
| `episodes` | `id`, `tenant_id`, `comision_id`, `student_pseudonym`, `problema_id` (la `TareaPractica` instancia, ADR-016), hashes de configuración de apertura (`prompt_system_hash`, `prompt_system_version`, `classifier_config_hash`, `curso_config_hash`), `estado`, `opened_at`, `closed_at`, `events_count` (eventos persistidos), `seq_perdidos` (`seq` sin ocupar por eventos descartados), `last_chain_hash`, `integrity_compromised`, `meta` (JSONB, guarda `ejercicio_id`). |
| `events` | Append-only. `event_uuid`, `episode_id`, `seq`, `event_type`, `ts` (del emisor), `payload` (JSONB, schema en `packages/contracts`), `self_hash`, `chain_hash`, `prev_chain_hash`, hashes de configuración y `persisted_at`. Únicos `(tenant_id, event_uuid)` y `(tenant_id, episode_id, seq)`. |
| `dead_letters` | Eventos que fallaron: `seq`, `raw_payload`, `error_reason` (empieza con `[causa]`), `failed_attempts`, fechas, y `hueco_desde`/`hueco_hasta` (rango de `seq` que quedó sin ocupar; NULL si el descarte no dejó hueco, como en todas las filas anteriores a la migración `20261228_0004`). |

Migraciones en `apps/ctr-service/alembic/versions/`: esquema inicial, `ENABLE` + `FORCE ROW LEVEL SECURITY` con policy `tenant_isolation_<tabla>` (ADR-001), triggers append-only de `events` y `20261228_0004` (columnas `seq_perdidos`, `hueco_desde`, `hueco_hasta`; no toca `events`). La tabla `events` es **única, no particionada**: el sharding vive solo en Redis.

Los tipos de evento y sus payloads están en `packages/contracts/src/platform_contracts/ctr/events.py`.

## 5. Configuración

Variables de `src/ctr_service/config.py` (pydantic-settings, lee `.env` del CWD):

| Variable | Default | Para qué |
|---|---|---|
| `SERVICE_PORT` | `8007` | Puerto declarado. |
| `ENVIRONMENT` | `production` | Sin declarar se asume producción. En desarrollo, declarar `ENVIRONMENT=development`. |
| `LOG_LEVEL` / `LOG_FORMAT` | `info` / `json` | Logging. |
| `CORS_ORIGINS` | `[]` | Vacío: solo lo llama el gateway server-to-server. |
| `OTEL_ENDPOINT` | `http://127.0.0.1:4317` | Exportador OTLP. |
| `SENTRY_DSN` | vacío | Error reporting opcional. |
| `KEYCLOAK_URL` / `KEYCLOAK_REALM` | `http://127.0.0.1:8180` / `demo_uni` | Heredados; el servicio no valida JWT. |
| `REQUIRE_GATEWAY_SIGNATURE` | automático | Con `true`, exige la firma HMAC del api-gateway o un `X-Internal-Service-Token` válido (llamadas directas de otros servicios); si no, 401. El tutor y el classifier llaman directo: sin el token, con el flag prendido no se escribe el CTR. |
| `GATEWAY_SHARED_SECRET` | vacío | Secreto de esa firma. |
| `GATEWAY_SIGNATURE_ACCEPT_LEGACY` | `true` | Transición de la firma del gateway (ANV5-AUTH-002). Si el pedido trae la firma versión 2 (`X-Gateway-Signature-V2`), manda ella. Si no la trae, con `true` se acepta la firma vieja, que no cubre el email, y con `false` se rechaza. Se apaga cuando gateway y servicios ya están desplegados (cierre en [api-gateway.md](api-gateway.md)). |
| `INTERNAL_SERVICE_TOKEN` | vacío | Token que aceptan las llamadas directas de otros servicios. Mismo valor en todos. |
| `INTERNAL_SERVICE_TOKEN_CLASSIFIER`, `INTERNAL_SERVICE_TOKEN_TUTOR`, `INTERNAL_TOKEN_SOLO_POR_SERVICIO`, `GATEWAY_SIGNATURE_STRICT_STARTUP` | vacío, vacío, `false`, `false` | ANV5-AUTH-003. Acepta pedidos directos de classifier (`INTERNAL_SERVICE_TOKEN_CLASSIFIER`), tutor (`INTERNAL_SERVICE_TOKEN_TUTOR`): con el token de ese emisor cargado acá, el pedido se compara contra ese token y solo puede declarar los roles de la tabla `EMISORES_ACEPTADOS` (403 si declara otro). `INTERNAL_TOKEN_SOLO_POR_SERVICIO=true` deja de aceptar el token compartido. `GATEWAY_SIGNATURE_STRICT_STARTUP=true` hace que no arranque fuera de desarrollo sin `GATEWAY_SHARED_SECRET` (por defecto arranca con un WARNING). Plan de activación en [`api-gateway.md`](api-gateway.md#identidad-entre-servicios-anv5-auth-003). |
| `CTR_DB_URL` | `postgresql+asyncpg://ctr_user:…@127.0.0.1:5432/ctr_store` | Base del CTR. El entrypoint acepta también `CTR_STORE_URL` como alias. |
| `DB_ECHO` | `false` | Log de SQL. |
| `ACADEMIC_DB_URL` | vacío | Lectura de `usuarios_comision` para el gate. Vacío + gate prendido = 503. |
| `ENFORCE_COMISION_ACCESS` | `true` | Gate de lectura por comisión. |
| `REDIS_URL` | `redis://127.0.0.1:6379/0` | Bus. |
| `NUM_PARTITIONS` | `8` | Particiones al publicar. Debe coincidir con `NUM_PARTITIONS` de `services/producer.py` y con la cantidad de workers. |

`REQUIRE_GATEWAY_SIGNATURE` sin declarar es automático (ANV5-AUTH-003): se exige la firma si el servicio tiene `GATEWAY_SHARED_SECRET` y `ENVIRONMENT` no es de desarrollo. Declarada (`true` o `false`), manda ella; `false` es la vía de escape.

Variables del contenedor (`docker-entrypoint.sh`, `ctr-supervise-worker.sh`):

| Variable | Default | Para qué |
|---|---|---|
| `CTR_MODE` | `server` | `server`: HTTP + 8 workers supervisados en el mismo contenedor (dev, nodo único). `http`: solo HTTP (cuando los workers corren en contenedores propios). `worker`: un solo worker. |
| `CTR_WORKER_PARTITION` | — | Partición (0–7) con `CTR_MODE=worker`. |
| `CTR_SUPERVISE_BACKOFF_MAX` | `30` | Tope en segundos del backoff al relanzar un worker caído. |
| `CTR_SUPERVISE_RESET_AFTER` | `60` | Si el worker vivió al menos esto, el backoff vuelve a 1 s. |
| `CTR_SUPERVISE_MAX_RESTARTS` | vacío (infinito) | Solo para tests. |

El entrypoint espera a Postgres (TCP) y a Redis (`PING`), corre `alembic upgrade head` (si falla, no arranca) y después lanza el modo elegido.

### Verify con huecos (ANV5-CTR-006)

`verify` (y su alias de auditoría, mismo handler) devuelve `estado_cadena` con tres valores:

| `estado_cadena` | `valid` | Qué significa |
|---|---|---|
| `integra` | `true` | Traza completa e intacta. Mensaje `Cadena íntegra`. |
| `con_huecos_registrados` | `false` | Faltan `seq`, y todos están dentro de un rango `hueco_desde`..`hueco_hasta` de `dead_letters`. Los eventos persistidos encadenan bien (`hashes_validos`, `conteo_coincide` y `ancla_coincide` en `true`). No es evidencia de manipulación: la traza está incompleta y se sabe por qué. |
| `invalida` | `false` | Hashes que no cierran, conteo o ancla que no coinciden, `seq` repetido o fuera de rango, o un `seq` que falta **sin** registro en `dead_letters`. |

`valid` es `false` con huecos registrados a propósito: `valid` significa traza completa e intacta, y quien lea solo ese campo no debe concluir que no falta nada. La diferencia con una cadena rota está en `estado_cadena` y en `message`. Campos agregados: `seqs_faltantes` (cantidad), `huecos_registrados` (por cada descarte: `seq_desde`, `seq_hasta`, `dead_letter_id`, `event_uuid`, `seq_del_evento`, `causa`, `descartado_en`) y `seqs_sin_registro` (hasta 100). `seq_contiguo` conserva su significado (los `seq` persistidos son 0..n-1) y es `false` con un hueco en el medio.

El registro del hueco no reemplaza a los hashes: el evento posterior a un hueco real declara como anterior el `chain_hash` del último evento persistido, así que borrar un evento del medio rompe los hashes aunque alguien escriba una fila en `dead_letters` que lo "explique". Lo que el registro no puede probar es un truncado de la cola hecho por quien puede escribir `episodes` y `dead_letters`; para eso está la attestation externa.

Las pantallas (`AuditoriaPage` del web-admin, línea de tiempo del web-teacher) leen `valid` y `message`: hoy muestran un episodio con huecos registrados con el encabezado de cadena rota y, en el web-admin, el `message` que lo explica. Mostrar el tercer estado como tal es un cambio de pantalla pendiente.

## 6. Invariantes y gotchas

- **El tenant sale de la identidad del pedido** (ADR-067, ADR-068): `POST /api/v1/events` rechaza un evento cuyo `tenant_id` no sea el de quien llama, también si es `superadmin`, y toda lectura abre la sesión con ese tenant. El worker toma el tenant del mensaje solo en el primer evento de un episodio; después manda el del episodio guardado (ANV5-CTR-002). Lo fija `tests/unit/test_aislamiento_entre_tenants.py` con dos tenants.
- **Append-only** (ADR-010): nunca `UPDATE`/`DELETE` de `events`. Lo único mutable es la metadata del `Episode` (estado, contadores, `integrity_compromised`).
- **Fórmulas de hash** (no tocar; rompen la reproducibilidad):
  - `self_hash` = SHA-256 del JSON canónico del evento sin `self_hash`/`chain_hash`/`prev_chain_hash`, con `sort_keys=True`, `ensure_ascii=False`, `separators=(",", ":")` (`services/hashing.py`, espejo de `packages/contracts/src/platform_contracts/ctr/hashing.py`).
  - `chain_hash` = `sha256(f"{self_hash}{prev_chain_hash}")`: **self primero, prev después**.
  - `GENESIS_HASH = "0" * 64` es el `prev_chain_hash` de `seq=0` (`models/base.py`).
- **Sharding**: `shard_of(episode_id) = int.from_bytes(sha256(str(episode_id))[:4], "big") % 8`. Todos los eventos de un episodio caen en la misma partición.
- **Single-writer por partición**: exactamente un proceso por `ctr.pN` en todo el despliegue. No combinar `CTR_MODE=server` con contenedores de worker dedicados: habría dos escritores por partición, llegarían eventos fuera de orden y terminarían en la DLQ con el episodio comprometido. El supervisor relanza en serie, nunca dos a la vez (ADR-015 para la estrategia de deploy).
- **`events_count` no es el próximo `seq`** (ANV5-CTR-006): es la cantidad de eventos persistidos. El próximo `seq` es `events_count + seq_perdidos` (`models.proximo_seq`, campo `proximo_seq` del `GET` del episodio). Un `seq` que quedó sin ocupar por un evento descartado no se reusa nunca.
- **Attestation** (ADR-021): side-channel eventualmente consistente; su ausencia no bloquea el cierre. `scripts/reconciliar-attestations.py` (solo lectura) lista los episodios cerrados que no figuran en el journal. `ATTESTATION_REQUEST_HMAC_KEY` (default vacío) es la clave del MAC de los pedidos, la misma del attestation-service; se carga primero acá y después en el consumer (ver [integrity-attestation-service](integrity-attestation-service.md), "Orden de despliegue"). El inventario de claves de Redis y la ACL propuesta están en [`docs/runbooks/redis-acl-por-servicio.md`](../runbooks/redis-acl-por-servicio.md).
- **Alias de auditoría** (ADR-031): los alias `/api/v1/audit/*` se registran con `add_api_route` apuntando a las **mismas funciones** que las rutas legacy. Si movés los handlers, actualizá el `audit_router`; `tests/unit/test_audit_aliases.py` lo controla.
- `/health/ready` da 503 si falta el heartbeat de alguna partición: antes el HTTP respondía 202 con los workers caídos y nadie se enteraba.
- **Windows**: `loop.add_signal_handler` no existe en el `ProactorEventLoop`; el worker lo envuelve en `try/except NotImplementedError` y se corta con Ctrl+C.
- El docstring de `integrity_checker.py` menciona un evento `ctr.integrity.violation`, pero el código solo loguea `integrity_violation` y marca el episodio.

## 7. Correrlo y testearlo

Desde la raíz del repo (pydantic-settings busca `.env` en el CWD):

```bash
# HTTP
ENVIRONMENT=development uv run uvicorn ctr_service.main:app --port 8007 --reload

# Un worker por partición, cada uno en su terminal (0..7)
ENVIRONMENT=development uv run python -m ctr_service.workers.partition_worker --partition 0

# Verificación batch
ENVIRONMENT=development uv run python -m ctr_service.workers.integrity_checker --since-hours 24

# Migraciones
uv run alembic -c apps/ctr-service/alembic.ini upgrade head
```

Sin workers, `POST /api/v1/events` responde 202 pero el `GET` del episodio da 404: nadie drena el stream.

Tests:

```bash
uv run pytest apps/ctr-service/tests/unit -v
uv run pytest apps/ctr-service/tests/integration -v   # testcontainers (Postgres + Redis)
make test-rls                                          # requiere CTR_STORE_URL_FOR_RLS_TESTS
```

## 8. Archivos clave

- `apps/ctr-service/src/ctr_service/main.py` — app y routers.
- `apps/ctr-service/src/ctr_service/config.py` — settings.
- `apps/ctr-service/src/ctr_service/routes/events.py` — publish, lectura, verify y alias de auditoría.
- `apps/ctr-service/src/ctr_service/routes/health.py` — readiness con heartbeats.
- `apps/ctr-service/src/ctr_service/auth/dependencies.py` — roles y gate de lectura por comisión.
- `apps/ctr-service/src/ctr_service/services/hashing.py` — `self_hash`, `chain_hash`, `verify_chain_integrity`, `verify_chain_against_episode` (estados de la cadena).
- `scripts/reconciliar-attestations.py` — episodios cerrados sin attestation en el journal (solo lectura).
- `apps/ctr-service/src/ctr_service/services/producer.py` — `shard_of`, `NUM_PARTITIONS`.
- `apps/ctr-service/src/ctr_service/services/attestation_producer.py` — XADD a `attestation.requests`.
- `apps/ctr-service/src/ctr_service/workers/partition_worker.py` — consumo, persistencia y DLQ.
- `apps/ctr-service/src/ctr_service/workers/integrity_checker.py` — verificación batch.
- `apps/ctr-service/src/ctr_service/models/event.py` — `Episode`, `Event`, `DeadLetter`.
- `apps/ctr-service/docker-entrypoint.sh`, `apps/ctr-service/ctr-supervise-worker.sh` — arranque y supervisión.
- `packages/contracts/src/platform_contracts/ctr/` — contrato de eventos y hashing compartido.
- ADRs: [001](../adr/001-multi-tenancy-rls.md), [003](../adr/003-separacion-bases-logicas.md), [010](../adr/010-append-only-clasificaciones.md), [015](../adr/015-blue-green-rolling-deploy.md), [021](../adr/021-external-integrity-attestation.md), [031](../adr/031-audit-aliases-ctr.md), [055](../adr/055-reingreso-episodio-pausado.md).
