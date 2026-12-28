# integrity-attestation-service

## 1. Qué hace

Firma con una clave Ed25519 institucional el hash final de la cadena CTR de cada episodio cerrado y lo agrega a un registro diario `attestations-YYYY-MM-DD.jsonl`. Es una prueba de integridad **externa e independiente** de la verificación interna del ctr-service: permite que un auditor compruebe, con la clave pública, que la cadena de un episodio no cambió después del cierre (ADR-021).

Es infraestructura transversal del **plano pedagógico-evaluativo**. En el piloto está pensada para correr en infraestructura institucional separada del resto de la plataforma.

## 2. Puerto, almacenamiento y dependencias

| Ítem | Valor |
|---|---|
| Puerto HTTP | `8012` |
| Base de datos | Ninguna. Persiste en archivos JSONL dentro de `ATTESTATION_LOG_DIR`. |
| Bus | Redis Stream `attestation.requests` (consumer group `attestation_workers`), DLQ `attestation.dead`. Tiene que ser la misma instancia y base de Redis que usa el ctr-service. |
| Claves | PEM Ed25519 en `ATTESTATION_PRIVATE_KEY_PATH` / `ATTESTATION_PUBLIC_KEY_PATH`. |
| Productor | ctr-service (`services/attestation_producer.py`), post-commit de cada `episodio_cerrado`. |

**No está en el ROUTE_MAP del api-gateway** ni en `infrastructure/docker-compose.prod.yml`, y no tiene Dockerfile en el repo. En local no suele estar levantado: los pedidos se acumulan en el stream y se procesan cuando el consumer arranca.

## 3. Endpoints y worker

| Método | Ruta | Quién lo llama | Qué hace |
|---|---|---|---|
| POST | `/api/v1/attestations` | caller interno | Firma y agrega una attestation; responde 201 con el registro. 400 si el buffer canónico es inválido; 503 si las claves no están cargadas. Protegido por `require_gateway_auth`. |
| GET | `/api/v1/attestations/pubkey` | auditores | Clave pública en PEM, con header `X-Signer-Pubkey-Id`. Público. |
| GET | `/api/v1/attestations/{day}` | auditores | JSONL crudo del día `YYYY-MM-DD` (`application/x-ndjson`), bytes exactos del disco. 400 si el formato es inválido, 404 si no hay archivo. Público. |
| GET | `/health`, `/health/ready` | probes | Chequea que el directorio de logs sea escribible y la clave privada legible. |
| GET | `/health/live` | probes | 200 si el proceso corre. |
| GET | `/` | — | Identificación del servicio. |

El ctr-service **no** usa el POST: publica en el stream. El camino real es el worker:

```bash
uv run python -m integrity_attestation_service.workers.attestation_consumer
```

Lee `attestation.requests` (consumer `worker-0`, lotes de 32, `block_ms=2000`), arma el buffer canónico, firma y agrega la línea al JSONL del día. Tras `MAX_ATTEMPTS = 3` fallos el mensaje va a `attestation.dead`. Corre en un proceso aparte del HTTP.

## 4. Formato

Payload que llega del ctr-service: `episode_id`, `tenant_id`, `final_chain_hash` (64 hex), `total_events` (≥ 1), `ts_episode_closed` (ISO-8601 UTC con sufijo `Z`).

Buffer canónico firmado (`services/signing.py::compute_canonical_buffer`, `SCHEMA_VERSION = "1.0.0"`):

```
{episode_id}|{tenant_id}|{final_chain_hash}|{total_events}|{ts_episode_closed}|{schema_version}
```

UUIDs en minúscula con guiones, separador `|` sin espacios, orden fijo, UTF-8. `ts_attested` **no** entra en el buffer.

Cada línea del JSONL (`services/journal.py::Attestation`): `episode_id`, `tenant_id`, `final_chain_hash`, `total_events`, `ts_episode_closed`, `ts_attested`, `signer_pubkey_id` (primeros 12 hex del SHA-256 de la clave pública cruda), `signature` (128 hex) y `schema_version`. El archivo del día se elige por la fecha UTC de `ts_attested`.

## 5. Configuración

Variables de `src/integrity_attestation_service/config.py`:

| Variable | Default | Para qué |
|---|---|---|
| `SERVICE_PORT` | `8012` | Puerto declarado. |
| `ENVIRONMENT` | `development` | La clave de ejemplo solo se acepta con `development` o `test`; con cualquier otro valor el servicio se niega a arrancar. Tambien se niega si la publica no corresponde a la privada. |
| `LOG_LEVEL` / `LOG_FORMAT` | `info` / `json` | Logging. |
| `CORS_ORIGINS` | `[]` | Sin CORS por default. |
| `OTEL_ENDPOINT` | `http://127.0.0.1:4317` | Exportador OTLP. |
| `SENTRY_DSN` | vacío | Error reporting opcional. |
| `REDIS_URL` | `redis://127.0.0.1:6379/0` | Stream `attestation.requests`. |
| `ATTESTATION_PRIVATE_KEY_PATH` | `apps/integrity-attestation-service/dev-keys/dev-private.pem` | Clave privada Ed25519 (PKCS8 sin contraseña). |
| `ATTESTATION_PUBLIC_KEY_PATH` | `apps/integrity-attestation-service/dev-keys/dev-public.pem` | Clave pública. |
| `ATTESTATION_LOG_DIR` | `./attestations` | Directorio de los JSONL. |
| `REQUIRE_GATEWAY_SIGNATURE` | `false` | Con `true`, el POST exige firma HMAC del gateway o el token de servicio; si no, 401. Los GET siguen abiertos. |
| `GATEWAY_SHARED_SECRET` | vacío | Secreto de la firma HMAC. |
| `INTERNAL_SERVICE_TOKEN` | vacío | Token esperado en el header `X-Internal-Service-Token`. |

## 6. Invariantes y gotchas

- **Una clave y un journal por institución** (ADR-069): hoy hay una sola. El servicio firma el `tenant_id` que venga en el pedido y el `GET` de un día devuelve las líneas de todos los tenants; antes de un segundo tenant, cada institución necesita su instancia, y esa instancia tiene que rechazar pedidos de otro tenant. Qué garantiza y qué no la attestation está en ese ADR.
- **Buffer canónico bit-exact** (ADR-021, RN-128): cambiar separador, orden, mayúsculas o el formato del `ts` (`Z`, no `+00:00`) rompe la verificación de todo lo firmado. Un cambio de formato exige nuevo `SCHEMA_VERSION`.
- **Eventualmente consistente**: SLO de 24 h. Su ausencia no bloquea el cierre del episodio; el productor es fail-soft.
- **Un solo consumer**: el journal agrega con `open("a")` sin lock de archivo. Con dos réplicas puede haber líneas duplicadas. Un duplicado no es un problema de seguridad (las dos firmas validan) y el verificador deduplica por `episode_id`.
- **Failsafe de clave**: `DEV_PUBKEY_ID = "26f7cf0749b5"` identifica la clave de desarrollo; con esa clave y un `ENVIRONMENT` distinto de `development`/`test`, el arranque falla con `DevKeyInProductionError`; si la publica no deriva de la privada, con `KeyPairMismatchError`. Lo cubre `tests/unit/test_signing.py`.
- **Los GET son públicos a propósito**: la clave pública y los JSONL (hashes y firmas, sin contenido de los episodios) tienen que poder verificarse sin credenciales.
- **Rotación de clave**: cada línea guarda su `signer_pubkey_id`, así que el registro viejo sigue verificable con la clave anterior.
- Para activar `REQUIRE_GATEWAY_SIGNATURE`, primero configurar el secreto o el token en los callers legítimos y recién después prender el flag.

## 7. Correrlo y testearlo

Desde la raíz del repo:

```bash
uv run uvicorn integrity_attestation_service.main:app --port 8012 --reload
uv run python -m integrity_attestation_service.workers.attestation_consumer

# Verificar un directorio de JSONL contra una clave pública
uv run python scripts/verify-attestations.py \
  --jsonl-dir apps/integrity-attestation-service/attestations/ \
  --pubkey-pem apps/integrity-attestation-service/dev-keys/dev-public.pem
```

Tests:

```bash
uv run pytest apps/integrity-attestation-service/tests/unit -v
uv run pytest apps/integrity-attestation-service/tests/integration -v
```

La suite smoke chequea este servicio como precondición; en local, donde no está levantado, exportar `SMOKE_SKIP_ATTESTATION_CHECK=1` o usar `make test-smoke-local`.

## 8. Archivos clave

- `apps/integrity-attestation-service/src/integrity_attestation_service/main.py` — app; carga las claves en el `lifespan`.
- `apps/integrity-attestation-service/src/integrity_attestation_service/config.py` — settings.
- `apps/integrity-attestation-service/src/integrity_attestation_service/routes/attestations.py` — POST y GET.
- `apps/integrity-attestation-service/src/integrity_attestation_service/auth.py` — `require_gateway_auth`.
- `apps/integrity-attestation-service/src/integrity_attestation_service/services/signing.py` — buffer canónico, firma, failsafe.
- `apps/integrity-attestation-service/src/integrity_attestation_service/services/journal.py` — modelo `Attestation` y escritura del JSONL.
- `apps/integrity-attestation-service/src/integrity_attestation_service/workers/attestation_consumer.py` — consumer del stream.
- `apps/integrity-attestation-service/dev-keys/` — claves de desarrollo y `regenerate.py` ([README](../../apps/integrity-attestation-service/dev-keys/README.md)).
- `apps/ctr-service/src/ctr_service/services/attestation_producer.py` — productor.
- `scripts/verify-attestations.py`, `scripts/verify-attestation-deployment.py`, `scripts/smoke-test-attestation.sh`.
- [ADR-021](../adr/021-external-integrity-attestation.md).
