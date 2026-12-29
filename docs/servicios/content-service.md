# content-service

## 1. Qué hace

Ingesta el material de cátedra (PDF, Markdown, ZIP de código, texto plano), lo parte en chunks con embedding vectorial (pgvector) y expone el retrieval RAG que el tutor-service usa para anclar sus respuestas. El corpus se aísla por **materia**: todas las comisiones de una materia comparten el material. Cada retrieval devuelve un `chunks_used_hash` que el tutor registra en el CTR.

Pertenece al **plano pedagógico-evaluativo**.

## 2. Puerto, base y dependencias

| | |
|---|---|
| Puerto | `8009` |
| Base | `content_db` (ADR-003), tablas `materiales` y `chunks`, con la extensión `vector` |
| Storage | S3/MinIO (bucket `materials`) o mock en memoria |
| Embedder | `mock`, `gemini` (API REST de Google) o `local` (sentence-transformers) |
| Reranker | `identity` o cross-encoder local `BAAI/bge-reranker-base` |

Quién lo llama:

- **tutor-service**: `POST /api/v1/retrieve` directo (service-to-service, rol `tutor_service`), no vía api-gateway. Se puede apagar desde el tutor con `RAG_ENABLED=false`.
- **academic-service**: `POST /api/v1/retrieve` directo desde los generadores con IA (rol `academic_service`). Si la búsqueda falla, el generador sigue sin material.
- **api-gateway**: expone solo el prefijo `/api/v1/materiales` en el `ROUTE_MAP`. `/api/v1/retrieve` salió del `ROUTE_MAP` (no lo consumía ningún frontend).
- Hoy ningún frontend consume `/api/v1/materiales`: la vista «Materiales» del web-teacher se quitó en HU-075. Los endpoints siguen operativos por API.

El servicio no llama a otros servicios de la plataforma. Con `EMBEDDER=gemini` habla directo con la API de Google (no pasa por el ai-gateway).

## 3. Endpoints

Todos los de `/api/v1` resuelven la identidad con los headers `X-User-Id`, `X-Tenant-Id`, `X-User-Email` y `X-User-Roles` que inyecta el gateway (o el tutor). Sin esos headers y sin Bearer: 401; con Bearer pero sin headers: 501 (el servicio no valida JWT). Cada request abre la sesión con `SET LOCAL app.current_tenant` (RLS).

### Materiales (`routes/materiales.py`, prefijo `/api/v1/materiales`)

Roles: `MATERIAL_UPLOAD_ROLES = (docente, docente_admin, superadmin)`.

| Método | Ruta | Qué hace |
|---|---|---|
| `POST` | `/api/v1/materiales` | Multipart con `materia_id` (obligatorio), `file` y `comision_id` (opcional, deprecated). Corre la ingesta completa en el mismo request y responde 201 con `MaterialOut`. 400 sin nombre de archivo, 415 si el formato no se reconoce. Topes (`services/topes.py`): 413 si el archivo pasa 50 MB (se lee el tope más un byte, nunca entero), si un ZIP trae más archivos de código o más tamaño descomprimido que el permitido (se mira su índice antes de guardar nada), o si el material produce más chunks que `MAX_CHUNKS_POR_MATERIAL` (se corta antes de pedir embeddings; el material queda `failed` con el mensaje); 429 si quien sube pasó `MAX_SUBIDAS_POR_DIA` en 24 horas (la supervisión no tiene cuota). Sólo sube quien es docente de alguna comisión de esa materia (se le pregunta al academic-service con la identidad de quien llama) o la supervisión; el rol `docente` no alcanza: 403. Si viene `comision_id`, tiene que ser una comisión suya de esa materia: 403. Si no se puede consultar al academic-service, 503 y no se sube nada. |
| `GET` | `/api/v1/materiales` | Lista materiales no borrados. Filtra por `materia_id` (o `comision_id`). Paginado por cursor (`limit` 1–200, default 50). Cada cuenta ve lo que subió más el material de las materias donde es docente (según el academic-service); la supervisión ve todo. El filtro se suma a ese alcance: pedir una materia ajena devuelve lista vacía. 503 si no se puede consultar al academic-service. |
| `POST` | `/api/v1/materiales/probar-retrieval` | Corre el retrieval real sobre una materia y devuelve los top-k con `score_vector`/`score_rerank` más el modo del pipeline (`embedder_model`, `is_semantic_embedding`, `reranker_model`). Solo lectura. Exige ser docente de alguna comisión de esa materia, salvo `superadmin`/`docente_admin` (403; 503 si no se puede consultar al academic-service). |
| `GET` | `/api/v1/materiales/{id}` | Un material (404 si está borrado). Lo lee quien lo subió, un docente de su materia o la supervisión; cualquier otra cuenta recibe el mismo 404. |
| `GET` | `/api/v1/materiales/{id}/chunks` | Chunks del material (texto, orden, `chunk_type`, `meta`, `embedding_model`, `has_embedding`), paginados por `offset`/`limit`. Mismo control de lectura que el detalle: quien lo subió, un docente de su materia o la supervisión (si no, 404). |
| `POST` | `/api/v1/materiales/{id}/reingest` | Vuelve a bajar el original del storage y re-ingesta (borra y recrea los chunks). Mismo control de propiedad. 409 si el original ya no está en storage. |
| `DELETE` | `/api/v1/materiales/{id}` | Borrado lógico (`deleted_at`). 204. Los chunks y el archivo quedan. Mismo control de propiedad: 404 a quien no lo subió. 404 también si ya estaba borrado. |

### Retrieval (`routes/retrieve.py`)

Roles: `RETRIEVAL_ROLES = (tutor_service, academic_service)`. Es una ruta sólo para cuentas de servicio: busca en cualquier materia, no está en el `ROUTE_MAP` y no acepta roles de persona (403). Los docentes prueban su corpus con `/api/v1/materiales/probar-retrieval`.

| Método | Ruta | Qué hace |
|---|---|---|
| `POST` | `/api/v1/retrieve` | Body `RetrievalRequest`: `query` (1–2000 chars), `materia_id` o `comision_id` (al menos uno, si no 422), `top_k` (1–20, default 5), `score_threshold` (0–1, default 0.3). Devuelve `chunks`, `chunks_used_hash`, `latency_ms`, `rerank_applied`. |

### Health (`routes/health.py`)

| Método | Ruta | Qué hace |
|---|---|---|
| `GET` | `/health`, `/health/ready` | Readiness con dos checks críticos: `content_db` (Postgres) y `pgvector_extension` (que exista la extensión `vector`). 503 si alguno falla. |
| `GET` | `/health/live` | Liveness. |
| `GET` | `/` | Nombre y versión del servicio. |

## 4. Modelos y flujo

Modelos en `src/content_service/models/material.py`. Las dos tablas tienen `tenant_id` con RLS (`apply_tenant_rls`). No hay FK a `materias`/`comisiones`: viven en `academic_main` (ADR-003).

- **`materiales`**: `materia_id` (scope principal, nullable), `comision_id` (deprecated, nullable), `tipo` (`pdf | markdown | code_archive | text`), `nombre`, `tamano_bytes`, `storage_path`, `estado` (`uploaded → extracting → chunking → embedding → indexed`, o `failed` con `error_message`), `uploaded_by`, `indexed_at`, `meta` JSONB, `chunks_count`, `content_hash` (SHA-256 del original), `deleted_at`.
- **`chunks`**: `material_id` (FK), `materia_id`/`comision_id` desnormalizados, `contenido`, `contenido_hash`, `embedding Vector(1024)`, `embedding_model`, `position`, `chunk_type`, `meta`. UNIQUE `(tenant_id, material_id, position)`. Índice IVFFlat coseno sobre `embedding`.

Migraciones (`alembic/versions/`): `20260521_0001_content_schema_with_rls.py` (schema, pgvector, RLS) y `20260606_0001_add_materia_id_to_materiales_and_chunks.py` (agrega `materia_id`, `comision_id` pasa a nullable).

### Ingesta (`services/ingestion.py`)

1. `detect_format` (`extractors/base.py`): `%PDF-` → `pdf`; ZIP con extensión `.zip` → `code_archive`; `.md`/`.markdown` → `markdown`; `.txt` → `text`; el resto `unknown`.
2. Extractor por formato (`extractors/pdf.py`, `markdown.py`, `code.py`, `text.py`) → secciones.
3. `chunk_sections` (`services/chunker.py`): código (`code_function`, `code_class`, `code_header`, `code_file`) un chunk por unidad hasta `MAX_CODE_TOKENS = 1500`; tablas un chunk entero; prosa en ventanas de `DEFAULT_TARGET_TOKENS = 512` con `DEFAULT_OVERLAP_TOKENS = 50`; aproximación `CHARS_PER_TOKEN = 4`.
4. Embedding en lote.
5. Persistencia dentro de un SAVEPOINT: borra los chunks anteriores del material e inserta los nuevos. Si la inserción falla, el rollback del savepoint conserva los chunks viejos; el material queda `failed`.

Un fallo en cualquier paso deja `estado="failed"` y el endpoint responde igual 201/200 con ese estado (no 500).

La key de storage es `materials/{tenant_id}/{comision_id o materia_id}/{material_id}/original.{ext}` (`services/storage.py::make_storage_key`).

### Retrieval (`services/retrieval.py`)

1. Embed de la query.
2. Top `VECTOR_TOP_N = 20` por distancia coseno, con filtro doble: RLS por tenant más `WHERE materia_id = :scope` (o `comision_id`), `embedding IS NOT NULL`, material no borrado y `embedding_model` igual al embedder activo (o NULL, para chunks anteriores a la columna).
3. Descarta los que no llegan a `score_threshold`.
4. Rerank y corte en `top_k`.
5. `chunks_used_hash` (`_hash_chunk_ids`): `sha256("|".join(sorted(str(id) for id in chunk_ids)).encode("utf-8")).hexdigest()`. Lista vacía → hash del string vacío (`e3b0c442…b855`).

Si en el scope hay chunks indexados con otro embedder, se loguea `rag_corpus_de_otro_embedder` en nivel ERROR: quedan fuera del resultado.

## 5. Configuración

Declaradas en `config.py` (`Settings`, leen `.env`):

| Variable | Default | Para qué |
|---|---|---|
| `CONTENT_DB_URL` | `postgresql+asyncpg://content_user:content_pass@127.0.0.1:5432/content_db` | Base del servicio. |
| `DB_ECHO` | `false` | Log de SQL. |
| `ENVIRONMENT` | `production` | Entorno (ver guard del embedder). En desarrollo, declarar `development`: con cualquier otro valor el servicio no arranca si `CONTENT_DB_URL` es la de desarrollo o si las claves S3 son las de fábrica de MinIO (salvo `STORAGE=mock`). |
| `LOG_LEVEL` / `LOG_FORMAT` | `info` / `json` | Logging. |
| `CORS_ORIGINS` | `[]` | Orígenes permitidos (vacío: solo server-to-server). |
| `OTEL_ENDPOINT` | `http://127.0.0.1:4317` | OpenTelemetry. |
| `SENTRY_DSN` | vacío | Sentry. |
| `REQUIRE_GATEWAY_SIGNATURE` | automático | Con `true`, exige la firma HMAC del api-gateway o un `X-Internal-Service-Token` válido (llamadas directas de otros servicios); si no, 401. |
| `GATEWAY_SHARED_SECRET` | vacío | Secreto de esa firma. |
| `GATEWAY_SIGNATURE_ACCEPT_LEGACY` | `true` | Transición de la firma del gateway (ANV5-AUTH-002). Si el pedido trae la firma versión 2 (`X-Gateway-Signature-V2`), manda ella. Si no la trae, con `true` se acepta la firma vieja, que no cubre el email, y con `false` se rechaza. Se apaga cuando gateway y servicios ya están desplegados (cierre en [api-gateway.md](api-gateway.md)). |
| `INTERNAL_SERVICE_TOKEN` | vacío | Token que aceptan las llamadas directas (tutor, academic). Mismo valor en todos. |
| `INTERNAL_SERVICE_TOKEN_CONTENT`, `INTERNAL_SERVICE_TOKEN_ACADEMIC`, `INTERNAL_SERVICE_TOKEN_TUTOR`, `INTERNAL_TOKEN_SOLO_POR_SERVICIO`, `GATEWAY_SIGNATURE_STRICT_STARTUP` | vacío, vacío, vacío, `false`, `false` | ANV5-AUTH-003. `INTERNAL_SERVICE_TOKEN_CONTENT` es el token propio: si está cargado, el servicio lo manda en sus llamadas directas junto con `X-Internal-Service-Name: content`, en lugar del compartido. Acepta pedidos directos de academic (`INTERNAL_SERVICE_TOKEN_ACADEMIC`), tutor (`INTERNAL_SERVICE_TOKEN_TUTOR`): con el token de ese emisor cargado acá, el pedido se compara contra ese token y solo puede declarar los roles de la tabla `EMISORES_ACEPTADOS` (403 si declara otro). `INTERNAL_TOKEN_SOLO_POR_SERVICIO=true` deja de aceptar el token compartido. `GATEWAY_SIGNATURE_STRICT_STARTUP=true` hace que no arranque fuera de desarrollo sin `GATEWAY_SHARED_SECRET` (por defecto arranca con un WARNING). Plan de activación en [`api-gateway.md`](api-gateway.md#identidad-entre-servicios-anv5-auth-003). |
| `KEYCLOAK_URL` / `KEYCLOAK_REALM` | `http://127.0.0.1:8180` / `demo_uni` | Declaradas; el servicio no valida JWT. |

`REQUIRE_GATEWAY_SIGNATURE` sin declarar es automático (ANV5-AUTH-003): se exige la firma si el servicio tiene `GATEWAY_SHARED_SECRET` y `ENVIRONMENT` no es de desarrollo. Declarada (`true` o `false`), manda ella; `false` es la vía de escape.

Leídas con `os.environ` (no están en `Settings`: tenerlas en `.env` **no alcanza**, hay que exportarlas o pasarlas al contenedor):

| Variable | Default | Para qué |
|---|---|---|
| `EMBEDDER` | vacío | `mock` (`MockEmbedder`, hash, no semántico), `gemini` (`gemini-embedding-001`), `local` (`intfloat/multilingual-e5-large`). Vacío: intenta `local` y cae a `mock` si faltan las librerías. |
| `GEMINI_API_KEY` | — | Obligatoria con `EMBEDDER=gemini`. Viaja en el header `x-goog-api-key`, nunca en la URL. |
| `RERANKER` | vacío | `identity` no reordena. Vacío: cross-encoder si está `sentence-transformers`, si no `identity`. |
| `STORAGE` | vacío | `mock` (memoria). Cualquier otro valor: S3 (cae a mock si falta boto3). |
| `S3_ENDPOINT` | `http://127.0.0.1:9000` | Endpoint S3/MinIO. |
| `ACADEMIC_SERVICE_URL` | vacío | URL del academic-service, para saber en qué comisiones es docente quien sube material. Fuera de desarrollo el servicio no arranca sin ella; vacía en desarrollo, subir material responde 503. |
| `ZIP_MAX_ARCHIVOS`, `ZIP_MAX_BYTES_TOTAL`, `ZIP_MAX_BYTES_POR_ARCHIVO` | `200`, 20 MB, 1 MB | Topes de un ZIP de código: archivos de código, tamaño descomprimido total y por archivo. Lo que no es código no cuenta: el extractor no lo lee. |
| `MAX_CHUNKS_POR_MATERIAL` | `2000` | Chunks que puede producir un material. Va una llamada de embeddings por chunk. |
| `MAX_SUBIDAS_POR_DIA` | `20` | Subidas por usuario en 24 horas, contadas en `materiales` (también lo borrado). |
| `S3_ACCESS_KEY` / `S3_SECRET_KEY` | sin default | Credenciales S3. Fuera de desarrollo, si faltan o son las de fábrica de MinIO el servicio no arranca; en desarrollo usa las de fábrica y avisa. |
| `S3_BUCKET_MATERIALS` | `materials` | Bucket de originales. |

## 6. Invariantes y gotchas

- **`chunks_used_hash`** (RN-026 en `docs/specs/reglas.md`): la fórmula de arriba no se toca. El tutor la copia a `prompt_enviado` y `tutor_respondio` del mismo turno. Es por conjunto, no por orden.
- **Aislamiento por materia** (ADR-040): el `WHERE` explícito por `materia_id` es defensa en profundidad sobre la RLS por tenant (ADR-001). `comision_id` sigue aceptándose como fallback.
- **Embeddings falsos**: si se resuelve un embedder no semántico (mock, explícito o por fallback) con `ENVIRONMENT` en `production`, `prod` o `staging`, `get_embedder()` levanta `RuntimeError`. En dev el mock funciona pero cada chunk queda con `embedding_model="mock-deterministic"` y `probar-retrieval` devuelve `is_semantic_embedding=false`.
- **`EMBEDDER=local` en la imagen**: `sentence-transformers` y `torch` son el extra opcional `local-models` y el Dockerfile no lo instala. Con `EMBEDDER=local` sin esas librerías el servicio aborta al resolver el embedder en vez de fallar en la primera consulta.
- **Cambiar de embedder**: `gemini` rellena con ceros hasta 1024 dimensiones, así que comparar vectores de dos embedders no da error, da basura. Por eso el retrieval filtra por `embedding_model`. Al cambiar de embedder hay que reprocesar el corpus con `POST /api/v1/materiales/{id}/reingest`.
- **Gemini 429/503**: se reintenta hasta 3 veces, respetando `Retry-After` (backoff base 1 s, espera máxima 8 s).
- **`EMBEDDING_DIM = 1024`** está fijo en el modelo y en la migración: otro tamaño exige migración y re-ingesta.
- **Ingesta síncrona**: el upload bloquea hasta terminar el pipeline.
- **Borrado lógico**: los chunks de un material borrado no se devuelven, pero no se eliminan.
- El tutor llama con `score_threshold=0.3` fijo y, si no tiene `materia_id` ni `comision_id`, no llama y usa el hash vacío.

## 7. Correrlo y testearlo

Desde la raíz del repo (para que `pydantic_settings` encuentre `.env`):

```bash
ENVIRONMENT=development EMBEDDER=mock RERANKER=identity STORAGE=mock \
  uv run uvicorn content_service.main:app --port 8009 --reload
curl http://127.0.0.1:8009/health/ready
```

Migraciones:

```bash
uv run alembic -c apps/content-service/alembic.ini upgrade head
```

El contenedor corre `alembic upgrade head` al arrancar (si falla, sigue con un WARN) y después uvicorn en `:8009`.

Tests:

```bash
uv run pytest apps/content-service/tests -v
make eval-retrieval   # golden queries de docs/golden-queries/programacion-2.yaml
```

Los tests unitarios cubren chunker, detección de formato, extractores, guard del embedder, Gemini (secreto en header y 429), offload del embedder local a thread, que el RAG no falle en silencio y los endpoints de observabilidad. No hay tests de integración contra pgvector real.

## 8. Archivos clave

- `apps/content-service/src/content_service/main.py`
- `apps/content-service/src/content_service/config.py`
- `apps/content-service/src/content_service/auth/dependencies.py`: identidad, roles, control de propiedad.
- `apps/content-service/src/content_service/routes/materiales.py`, `routes/retrieve.py`, `routes/health.py`
- `apps/content-service/src/content_service/services/ingestion.py`, `services/chunker.py`, `services/retrieval.py`, `services/storage.py`
- `apps/content-service/src/content_service/embedding/embedder.py`, `embedding/reranker.py`
- `apps/content-service/src/content_service/extractors/`
- `apps/content-service/src/content_service/models/material.py`
- `apps/content-service/alembic/versions/`
- `packages/platform-ops/src/platform_ops/storage.py`: cliente S3/mock compartido.
- `scripts/eval-retrieval.py`, `docs/golden-queries/programacion-2.yaml`

ADRs: [001](../adr/001-multi-tenancy-rls.md), [003](../adr/003-separacion-bases-logicas.md), [011](../adr/011-pgvector-rag.md), [040](../adr/040-materia-id-propagation-cross-service.md). Servicios relacionados: [tutor-service](./tutor-service.md), [api-gateway](./api-gateway.md).
