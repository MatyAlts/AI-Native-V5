# ai-gateway

## 1. Qué hace

Es el único camino de la plataforma hacia los proveedores de LLM ([ADR-004](../adr/004-ai-gateway-propio.md)). Expone una interfaz uniforme (`/complete`, `/stream`), resuelve qué API key usar con el resolver BYOK jerárquico (materia → facultad → tenant → variable de entorno), controla un budget mensual en USD por tenant y feature, cachea respuestas deterministas y reintenta los errores transitorios del proveedor.

Plano: **transversal** (infraestructura de IA compartida). Ningún otro servicio llama a un proveedor directo.

## 2. Puerto, base de datos y dependencias

| Ítem | Valor |
|---|---|
| Puerto | `8011` |
| Redis | DB 1 (`REDIS_URL`): budget y caché de respuestas. |
| Base de datos | `academic_main` (`ACADEMIC_DB_URL`), solo para las tablas BYOK. Las migraciones las hace el academic-service; el ai-gateway no tiene `alembic/`. |
| Proveedores | Anthropic, OpenAI, Gemini, Mistral, OpenRouter y `mock` ([`providers/base.py`](../../apps/ai-gateway/src/ai_gateway/providers/base.py)). |

Lo llaman, service-to-service: [tutor-service](./tutor-service.md) (chat, `POST /stream`), [classifier-service](./classifier-service.md) (juez semántico), [academic-service](./academic-service.md) (generación de ejercicios y TPs) y [evaluation-service](./evaluation-service.md) (corrección con IA y propuesta de devolución). Por el [api-gateway](./api-gateway.md) solo se expone `/api/v1/byok/*`.

## 3. Endpoints

### LLM proxy (interno, [`routes/complete.py`](../../apps/ai-gateway/src/ai_gateway/routes/complete.py))

Headers obligatorios: `X-Tenant-Id` (UUID) y `X-Caller` (nombre del servicio que llama).

| Método | Ruta | Qué hace |
|---|---|---|
| `POST` | `/api/v1/complete` | Completion síncrona. Orden: budget (429 si se excedió) → caché → resolver BYOK → reserva del presupuesto (429 si no entra) → proveedor con reintentos → modelo de respaldo (`LLM_FALLBACK_MODEL`) → 502 si todo falla. Guarda en caché, ajusta la reserva al costo real y suma uso BYOK. |
| `POST` | `/api/v1/stream` | SSE. Pide la respuesta completa al proveedor (sin streaming, con reintentos) y recién entonces la reemite en chunks de 48 caracteres (`{"type":"token"}`), cerrando con `{"type":"done", "cost_usd", "estimated_cost_usd", "provider", "tokens_input", "tokens_output"}`: tokens y costo son los del `usage` del proveedor, y `estimated_cost_usd` repite `cost_usd`. Reserva el presupuesto antes de abrir el stream y suma uso BYOK igual que `/complete`. Si falla, emite `{"type":"error"}`. Una respuesta vacía del modelo se trata como error transitorio (HU-116). |
| `GET` | `/api/v1/budget?feature=...` | Estado del budget del mes: `used_usd`, `limit_usd`, `remaining_usd`, `exceeded`. |

**Solo entre servicios** ([`auth.require_service_token`](../../apps/ai-gateway/src/ai_gateway/auth.py)): las tres rutas exigen `X-Internal-Service-Token`; sin él o con uno equivocado responden 401. Si el pedido trae `X-Internal-Service-Name` y el token de ese emisor está cargado, se compara contra ese token (403 si ese servicio no usa el proxy). La firma del gateway no alcanza, y no depende de `REQUIRE_GATEWAY_SIGNATURE`. En desarrollo, y solo si `INTERNAL_SERVICE_TOKEN` está vacío, no se exige nada (stack local y smoke sin secretos).

`feature` es una lista cerrada: `tutor`, `correccion`, `devolucion`, `ejercicio_generator`, `tp_generator`, `episode_eje_fino`. Otro valor da 422. Es la clave del budget y la etiqueta de las métricas: al sumar un consumidor del proxy hay que sumar su feature en `routes/complete.py`.

Body de `complete`/`stream`: `messages` (`role` en `system|user|assistant`), `model`, `feature`, `temperature` (0–2, default 0.7), `max_tokens` (1–65536, default 1024), `materia_id?` ([ADR-040](../adr/040-materia-id-propagation-cross-service.md)) y `response_format?` (objeto libre, se pasa tal cual al SDK, incluido `json_schema`). En `/stream` no se usa `response_format`.

Elección de proveedor por nombre de modelo: con `/` (namespaced, `google/gemini-...`) va a OpenRouter si hay key de OpenRouter resoluble; si no, se le saca el namespace y se usa el proveedor nativo. Sin `/`, por subcadena: `claude` → anthropic, `mistral`/`codestral` → mistral, `gpt` → openai, `gemini`/`gemma` → gemini; otro → anthropic. Si no se resuelve ninguna key, se usa `get_provider()` (`LLM_PROVIDER`, `mock` por default).

### BYOK (expuesto vía api-gateway, [`routes/byok.py`](../../apps/ai-gateway/src/ai_gateway/routes/byok.py))

Roles leídos de `X-User-Roles`. Mutaciones y lectura: `superadmin` o `docente_admin`. El rol `docente` solo no lee el inventario (con Clerk lo trae toda cuenta, ANV5-CRYPTO-001): responde 403. La única pantalla que usa estos endpoints es la de claves del web-admin.

| Método | Ruta | Rol | Qué hace |
|---|---|---|---|
| `POST` | `/api/v1/byok/keys` | admin | Crea una key (`scope_type` `tenant`/`facultad`/`materia`, `scope_id`, `provider` `anthropic`/`gemini`/`mistral`/`openai`/`openrouter`, `plaintext_value`, `monthly_budget_usd?`). 409 si ya hay una activa para el mismo scope y proveedor. |
| `GET` | `/api/v1/byok/keys` | admin | Lista las keys del tenant (sin plaintext; `fingerprint_last4`). |
| `POST` | `/api/v1/byok/keys/{id}/rotate` | admin | Re-encripta un nuevo valor conservando el id. Siempre escribe el formato con datos asociados. |
| `POST` | `/api/v1/byok/keys/{id}/revoke` | admin | `revoked_at = now()`; deja de resolverse. |
| `GET` | `/api/v1/byok/keys/{id}/usage?yyyymm=` | admin | Agregado mensual (default: mes actual). |
| `POST` | `/api/v1/byok/keys/{id}/test` | admin | No implementado: responde **501**. |

### Health

| Método | Ruta | Qué hace |
|---|---|---|
| `GET` | `/health`, `/health/ready` | `redis` (crítico), `llm_provider` y `byok_resolver` (no críticos: degradan). |
| `GET` | `/health/live` | Liveness. |
| `GET` | `/` | Estado trivial. |

## 4. Modelos y almacenamiento

| Dónde | Qué |
|---|---|
| `academic_main.byok_keys` | `id`, `tenant_id`, `scope_type`, `scope_id`, `provider`, `encrypted_value` (AES-256-GCM), `fingerprint_last4`, `monthly_budget_usd`, `created_at/by`, `revoked_at`, `last_used_at`. UNIQUE parcial `uq_byok_keys_active` (una activa por tenant+scope+proveedor). RLS forzada. |
| `academic_main.byok_keys_usage` | PK `(key_id, yyyymm)`: tokens de entrada/salida, costo y cantidad de requests. Los usos con key de entorno se registran contra una key sentinela con UUID v5 determinista por `(tenant, provider)`. |
| Redis `aigw:budget:{tenant}:{feature}:{YYYY-MM}` | Gasto acumulado del mes, TTL 35 días. Incluye lo apartado por pedidos en curso. |
| Redis `aigw:budget:key:{key_id}:{YYYY-MM}` | Gasto del mes de una key con `monthly_budget_usd`. Si no existe se siembra con `byok_keys_usage.cost_usd_total`. |
| Redis `aigw:cache:v2:{tenant_id}:{sha256}` | Caché de `/complete` solo si `temperature == 0`. El hash es el SHA-256 del JSON canónico de `messages`, `model`, `temperature`, `max_tokens` y `response_format`. El tenant va en la clave: dos tenants no comparten respuestas. `v2` es `ResponseCache.VERSION_DE_CLAVE`; si cambia lo que entra al hash, se sube y las entradas viejas vencen solas. TTL 7 días. |

Modelos SQLAlchemy locales en [`services/byok.py`](../../apps/ai-gateway/src/ai_gateway/services/byok.py); migraciones en `apps/academic-service/alembic/versions/20260504_0002_add_byok_keys.py` y `20260507_0001_force_rls_byok_entregas_calificaciones.py`.

## 5. Configuración

Variables de [`config.py`](../../apps/ai-gateway/src/ai_gateway/config.py).

| Variable | Default | Para qué |
|---|---|---|
| `SERVICE_PORT` | `8011` | Puerto. |
| `CORS_ORIGINS` | lista vacía | Se llama server-to-server; sin CORS por default. |
| `OTEL_ENDPOINT`, `SENTRY_DSN` | `http://127.0.0.1:4317`, vacío | Observabilidad. |
| `REDIS_URL` | `redis://127.0.0.1:6379/1` | Budget y caché. |
| `LLM_PROVIDER` | `mock` | Proveedor por default cuando no se resuelve key. Un nombre desconocido cae a `mock` con warning. |
| `LLM_STREAM_MAX_ATTEMPTS` | `3` | Reintentos ante errores transitorios (backoff 0,6 s × 2^n). |
| `LLM_FALLBACK_MODEL` | vacío | Modelo de respaldo tras agotar reintentos. |
| `DEFAULT_MONTHLY_BUDGET_USD` | `100.0` | Límite mensual por tenant y feature. |
| `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `MISTRAL_API_KEY`, `OPENROUTER_API_KEY` | vacío | Keys de entorno (último escalón del resolver). |
| `OPENROUTER_REFERER`, `OPENROUTER_TITLE` | ver `config.py` | Atribución que se envía a OpenRouter. |
| `OPENROUTER_PROVIDER_PREFS` | vacío | JSON `{modelo: preferencias}` que va en `extra_body["provider"]` (HU-077). JSON inválido: se loguea y el pedido sale sin preferencias. |
| `BYOK_MASTER_KEY` | vacío | 32 bytes en base64 (`openssl rand -base64 32`). Sin ella el resolver salta a las keys de entorno. |
| `BYOK_ENABLED` | `true` | En `false` el resolver usa solo las keys de entorno. |
| `ACADEMIC_DB_URL` | `postgresql+asyncpg://academic_user:...@127.0.0.1:5432/academic_main` | Tablas BYOK. |
| `ENVIRONMENT` | `production` | Sin declarar se asume producción. Fuera de desarrollo el servicio no arranca sin `INTERNAL_SERVICE_TOKEN` ni tokens por servicio. |
| `REQUIRE_GATEWAY_SIGNATURE` | automático | Exige procedencia (firma del gateway o token de servicio) en BYOK. El proxy de LLM exige el token siempre. |
| `GATEWAY_SHARED_SECRET` | vacío | Verificación de la firma HMAC del api-gateway. |
| `GATEWAY_SIGNATURE_ACCEPT_LEGACY` | `true` | Transición de la firma del gateway (ANV5-AUTH-002). Si el pedido trae la firma versión 2 (`X-Gateway-Signature-V2`), manda ella. Si no la trae, con `true` se acepta la firma vieja, que no cubre el email, y con `false` se rechaza. Se apaga cuando gateway y servicios ya están desplegados (cierre en [api-gateway.md](api-gateway.md)). |
| `INTERNAL_SERVICE_TOKEN` | vacío | Token que los callers directos mandan en `X-Internal-Service-Token`. Obligatorio fuera de desarrollo, salvo que estén cargados los tokens por servicio. |
| `INTERNAL_SERVICE_TOKEN_ACADEMIC`, `INTERNAL_SERVICE_TOKEN_CLASSIFIER`, `INTERNAL_SERVICE_TOKEN_EVALUATION`, `INTERNAL_SERVICE_TOKEN_TUTOR`, `INTERNAL_TOKEN_SOLO_POR_SERVICIO`, `GATEWAY_SIGNATURE_STRICT_STARTUP` | vacío, vacío, vacío, vacío, `false`, `false` | ANV5-AUTH-003. Acepta pedidos directos de academic (`INTERNAL_SERVICE_TOKEN_ACADEMIC`), classifier (`INTERNAL_SERVICE_TOKEN_CLASSIFIER`), evaluation (`INTERNAL_SERVICE_TOKEN_EVALUATION`), tutor (`INTERNAL_SERVICE_TOKEN_TUTOR`): con el token de ese emisor cargado acá, el pedido se compara contra ese token y solo puede declarar los roles de la tabla `EMISORES_ACEPTADOS` (403 si declara otro). `INTERNAL_TOKEN_SOLO_POR_SERVICIO=true` deja de aceptar el token compartido. `GATEWAY_SIGNATURE_STRICT_STARTUP=true` hace que no arranque fuera de desarrollo sin `GATEWAY_SHARED_SECRET` (por defecto arranca con un WARNING). Plan de activación en [`api-gateway.md`](api-gateway.md#identidad-entre-servicios-anv5-auth-003). |

`REQUIRE_GATEWAY_SIGNATURE` sin declarar es automático (ANV5-AUTH-003): se exige la firma si el servicio tiene `GATEWAY_SHARED_SECRET` y `ENVIRONMENT` no es de desarrollo. Declarada (`true` o `false`), manda ella; `false` es la vía de escape.

## 6. Invariantes y gotchas

- **Toda llamada a un LLM pasa por acá.** Un servicio nuevo que necesite un modelo llama a este, no al SDK del proveedor. Hoy el ai-gateway no expone un endpoint de embeddings.
- **`BYOK_MASTER_KEY` nunca en disco ni en logs** ([ADR-038](../adr/038-byok-aes-gcm-master-key-env.md)). Si se pierde, todas las keys de `byok_keys` quedan inservibles y hay que rotarlas una por una. Cifrado en [`platform_ops/crypto.py`](../../packages/platform-ops/src/platform_ops/crypto.py).
- **Cada key se cifra atada a su fila** (ANV5-CRYPTO-001). `encrypted_value` es `anv5:aead:v2:` + nonce + texto cifrado, con datos asociados `tenant_id|key_id|provider` (`services/byok.py::_datos_asociados`): un valor copiado a otra fila, otro tenant u otro proveedor no descifra y el resolver sigue como si esa key no estuviera. Alta y rotación escriben siempre este formato. Lo guardado antes (nonce + texto cifrado, sin datos asociados) se sigue leyendo y deja un `byok_formato_viejo key_id=...` en el log cada vez que se resuelve; se pasa al formato nuevo rotando la key o con `scripts/recifrar-byok.py --tenant-id <uuid>` (por defecto solo cuenta; `--aplicar` escribe; idempotente). Cambiar la fórmula de los datos asociados deja ilegibles las keys ya guardadas.
- **Resolver jerárquico** ([ADR-039](../adr/039-byok-resolver-jerarquico.md)): materia → facultad → tenant → entorno. La rama facultad solo corre si el caller pasa `facultad_id`, y hoy ningún caller lo hace. Sin `materia_id`, arranca por tenant.
- **El presupuesto se reserva antes de llamar al proveedor** (`ReservaDePresupuesto`): cada pedido aparta una estimación (entrada por caracteres más `max_tokens` de salida, a USD 1 y 5 por millón) con un `INCRBYFLOAT`; si el total supera el límite, la devuelve y responde 429. Al terminar se ajusta al costo real, y si el proveedor falla se devuelve entera. Así pedidos simultáneos no pasan todos el límite. Un pedido puede pasarse del límite por la diferencia entre su costo real y lo estimado.
- **Dos límites**: `DEFAULT_MONTHLY_BUDGET_USD` por tenant y feature, y `monthly_budget_usd` de la key si lo tiene (429 `Presupuesto mensual de la clave excedido`).
- **Costo cobrado**: el que informa el proveedor. Si informa tokens y costo 0, se cobra por tokens a los precios por defecto. El proveedor `mock` no cuesta.
- **La auth de procedencia de BYOK se exige por defecto con `GATEWAY_SHARED_SECRET` cargado y fuera de desarrollo** (`REQUIRE_GATEWAY_SIGNATURE` automático, ANV5-AUTH-003). La del proxy de LLM no depende de ese flag: exige el token de servicio.
- **`max_tokens` llega a 65536** porque el generador de ejercicios necesita respuestas largas. El techo real de gasto es el budget.
- La corrección con Active-IA no pasa por acá ([ADR-061](../adr/061-activeia-fuera-del-ai-gateway.md)).

## 7. Correr y testear

```bash
# Desde la raíz del repo. Con LLM_PROVIDER=mock no hace falta ninguna key.
ENVIRONMENT=development uv run uvicorn ai_gateway.main:app --host 127.0.0.1 --port 8011 --reload

curl -X POST http://127.0.0.1:8011/api/v1/complete \
  -H 'X-Tenant-Id: aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa' -H 'X-Caller: manual' \
  -H 'Content-Type: application/json' \
  -d '{"messages":[{"role":"user","content":"hola"}],"model":"mock","feature":"tutor"}'

uv run pytest apps/ai-gateway/tests -v
```

Tests en [`tests/unit/`](../../apps/ai-gateway/tests/unit/) (resolver y rutas BYOK, budget y caché, proveedores, OpenRouter, auth, respuesta vacía HU-116, `response_format` por esquema) y [`tests/hu077/`](../../apps/ai-gateway/tests/hu077/) (preferencias de proveedor de OpenRouter).

## 8. Archivos clave

- [`apps/ai-gateway/src/ai_gateway/routes/complete.py`](../../apps/ai-gateway/src/ai_gateway/routes/complete.py): proxy LLM, reintentos, respaldo, elección de proveedor.
- [`apps/ai-gateway/src/ai_gateway/routes/byok.py`](../../apps/ai-gateway/src/ai_gateway/routes/byok.py): CRUD BYOK.
- [`apps/ai-gateway/src/ai_gateway/services/byok.py`](../../apps/ai-gateway/src/ai_gateway/services/byok.py): modelos, resolver, uso.
- [`apps/ai-gateway/src/ai_gateway/services/budget_and_cache.py`](../../apps/ai-gateway/src/ai_gateway/services/budget_and_cache.py): budget y caché.
- [`apps/ai-gateway/src/ai_gateway/providers/base.py`](../../apps/ai-gateway/src/ai_gateway/providers/base.py): adaptadores de proveedor y `get_provider()`.
- [`apps/ai-gateway/src/ai_gateway/auth.py`](../../apps/ai-gateway/src/ai_gateway/auth.py): firma HMAC o token de servicio.
- [`apps/ai-gateway/src/ai_gateway/metrics.py`](../../apps/ai-gateway/src/ai_gateway/metrics.py): métricas OTel (`ai_gateway_*`, `byok_key_*`).
- [`apps/ai-gateway/src/ai_gateway/config.py`](../../apps/ai-gateway/src/ai_gateway/config.py): settings.
