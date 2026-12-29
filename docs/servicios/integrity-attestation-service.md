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
ENVIRONMENT=development uv run python -m integrity_attestation_service.workers.attestation_consumer
```

Lee `attestation.requests` (consumer `worker-0`, lotes de 32, `block_ms=2000`), arma el buffer canónico, firma y agrega la línea al JSONL del día. Tras `MAX_ATTEMPTS = 3` fallos el mensaje va a `attestation.dead`. Corre en un proceso aparte del HTTP.

Antes de firmar hace dos controles (ANV5-CTR-002). Un pedido que no los pasa va directo a `attestation.dead`, sin reintentos y sin firmarse, con el log `attestation_pedido_rechazado motivo=...`:

1. **MAC del pedido** (`services/request_mac.py`). El ctr-service agrega al mensaje los campos `mac` (HMAC-SHA256 en hex) y `mac_version` (`v1`), calculados con `ATTESTATION_REQUEST_HMAC_KEY` sobre `json.dumps(["attestation-request","v1",episode_id,tenant_id,final_chain_hash,total_events,ts_episode_closed], separators=(",",":"))`. El consumer lo compara en tiempo constante. Motivos: `mac_ausente`, `mac_invalido` (incluye versión desconocida), `mac_no_verificable`. Sin la clave cargada el consumer firma como antes y avisa con un WARNING al arrancar y otro por pedido (`attestation_sin_verificar_mac`).
2. **Una attestation por episodio** (`services/journal.py::IndiceDeJournal`). Un índice en memoria por episodio, armado con todos los JSONL al arrancar y actualizado con los bytes nuevos antes de cada cotejo. Pedido repetido con los mismos datos firmados (tenant, hash final, total, `ts` de cierre): no se firma ni se agrega otra línea. Pedido con datos distintos para un episodio ya atestado: motivo `episodio_ya_atestado`. El POST aplica el mismo control: devuelve la attestation existente si el pedido es el mismo y 409 si es distinto.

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
| `ENVIRONMENT` | `production` | Sin declarar se asume producción. La clave de ejemplo solo se acepta con `development` o `test`; con cualquier otro valor el servicio se niega a arrancar. Tambien se niega si la publica no corresponde a la privada. |
| `LOG_LEVEL` / `LOG_FORMAT` | `info` / `json` | Logging. |
| `CORS_ORIGINS` | `[]` | Sin CORS por default. |
| `OTEL_ENDPOINT` | `http://127.0.0.1:4317` | Exportador OTLP. |
| `SENTRY_DSN` | vacío | Error reporting opcional. |
| `REDIS_URL` | `redis://127.0.0.1:6379/0` | Stream `attestation.requests`. |
| `ATTESTATION_PRIVATE_KEY_PATH` | `apps/integrity-attestation-service/dev-keys/dev-private.pem` | Clave privada Ed25519 (PKCS8 sin contraseña). |
| `ATTESTATION_PUBLIC_KEY_PATH` | `apps/integrity-attestation-service/dev-keys/dev-public.pem` | Clave pública. |
| `ATTESTATION_LOG_DIR` | `./attestations` | Directorio de los JSONL. |
| `REQUIRE_GATEWAY_SIGNATURE` | automático | Con `true`, el POST exige firma HMAC del gateway o el token de servicio; si no, 401. Los GET siguen abiertos. |
| `GATEWAY_SHARED_SECRET` | vacío | Secreto de la firma HMAC. |
| `GATEWAY_SIGNATURE_ACCEPT_LEGACY` | `true` | Transición de la firma del gateway (ANV5-AUTH-002). Si el pedido trae la firma versión 2 (`X-Gateway-Signature-V2`), manda ella. Si no la trae, con `true` se acepta la firma vieja, que no cubre el email, y con `false` se rechaza. Se apaga cuando gateway y servicios ya están desplegados (cierre en [api-gateway.md](api-gateway.md)). |
| `INTERNAL_SERVICE_TOKEN` | vacío | Token esperado en el header `X-Internal-Service-Token`. |
| `INTERNAL_TOKEN_SOLO_POR_SERVICIO`, `GATEWAY_SIGNATURE_STRICT_STARTUP` | `false`, `false` | ANV5-AUTH-003. Ningún otro servicio lo llama por HTTP: un pedido con el token propio de un emisor da 403. `INTERNAL_TOKEN_SOLO_POR_SERVICIO=true` deja de aceptar el token compartido. `GATEWAY_SIGNATURE_STRICT_STARTUP=true` hace que no arranque fuera de desarrollo sin `GATEWAY_SHARED_SECRET` (por defecto arranca con un WARNING). Plan de activación en [`api-gateway.md`](api-gateway.md#identidad-entre-servicios-anv5-auth-003). |
| `ATTESTATION_REQUEST_HMAC_KEY` | vacío | Clave del MAC de los pedidos del stream, la misma del ctr-service (mínimo 32 caracteres; `openssl rand -base64 32`). Vacía: el consumer firma sin verificar y lo avisa. Con una clave más corta el consumer no arranca. |
| `ATTESTATION_REQUIRE_REQUEST_MAC` | `false` | Con `true` el consumer no arranca sin la clave. Pasarlo a `true` cuando los dos lados ya la tienen. |

`REQUIRE_GATEWAY_SIGNATURE` sin declarar es automático (ANV5-AUTH-003): se exige la firma si el servicio tiene `GATEWAY_SHARED_SECRET` y `ENVIRONMENT` no es de desarrollo. Declarada (`true` o `false`), manda ella; `false` es la vía de escape.

### Orden de despliegue del MAC

1. Generar la clave y cargar `ATTESTATION_REQUEST_HMAC_KEY` en los `ctr-worker-*` (en `infrastructure/docker-compose.prod.yml` ya está declarada por nombre). Reiniciarlos. Desde acá los pedidos salen con MAC; el consumer, todavía sin clave, los firma igual.
2. Desplegar esta versión del attestation-service en el host institucional con la misma `ATTESTATION_REQUEST_HMAC_KEY` y reiniciar el consumer. Desde acá un pedido sin MAC o con MAC inválido no se firma.
3. Poner `ATTESTATION_REQUIRE_REQUEST_MAC=true` en el consumer.

No invertir 1 y 2: con la clave solo en el consumer, los pedidos legítimos llegan sin MAC y van a `attestation.dead`. Los pedidos que hayan quedado en el stream de antes del paso 1 tampoco traen MAC: dejar que el consumer los drene antes del paso 2, o reenviarlos después desde la DLQ. Para rotar la clave: parar el consumer, cambiarla en los dos lados y volver a arrancarlo (lo publicado con la clave vieja y no consumido va a la DLQ).

## 6. Invariantes y gotchas

- **Una clave y un journal por institución** (ADR-069): hoy hay una sola. El servicio firma el `tenant_id` de cualquier pedido autenticado y el `GET` de un día devuelve las líneas de todos los tenants; antes de un segundo tenant, cada institución necesita su instancia, y esa instancia tiene que rechazar pedidos de otro tenant. Qué garantiza y qué no la attestation está en ese ADR.
- **Buffer canónico bit-exact** (ADR-021, RN-128): cambiar separador, orden, mayúsculas o el formato del `ts` (`Z`, no `+00:00`) rompe la verificación de todo lo firmado. Un cambio de formato exige nuevo `SCHEMA_VERSION`.
- **Eventualmente consistente**: SLO de 24 h. Su ausencia no bloquea el cierre del episodio; el productor es fail-soft.
- **Un solo consumer**: el journal agrega con `open("a")` sin lock de archivo. El cotejo con el índice evita la línea duplicada de un mensaje reentregado, pero entre dos procesos (dos réplicas, o el consumer y el POST a la vez) queda una ventana entre cotejar y escribir. Sigue valiendo `replicas: 1`.
- **Journal con duplicados previos**: si un episodio ya tiene en el journal dos attestations distintas (anteriores a este control), un pedido igual a cualquiera de las dos cuenta como repetido y uno distinto de ambas como conflicto. Una línea ilegible se saltea con el log `journal_linea_ilegible`.
- **Qué no cubre el MAC**: un ctr-service comprometido tiene la clave y puede pedir attestations de datos falsos. La ACL de Redis por servicio está propuesta y sin aplicar en [`docs/runbooks/redis-acl-por-servicio.md`](../runbooks/redis-acl-por-servicio.md).
- **Failsafe de clave**: `DEV_PUBKEY_ID = "26f7cf0749b5"` identifica la clave de desarrollo; con esa clave y un `ENVIRONMENT` distinto de `development`/`test`, el arranque falla con `DevKeyInProductionError`; si la publica no deriva de la privada, con `KeyPairMismatchError`. Lo cubre `tests/unit/test_signing.py`.
- **Los GET son públicos a propósito**: la clave pública y los JSONL (hashes y firmas, sin contenido de los episodios) tienen que poder verificarse sin credenciales.
- **Rotación de clave**: cada línea guarda su `signer_pubkey_id`, así que el registro viejo sigue verificable con la clave anterior.
- Para activar `REQUIRE_GATEWAY_SIGNATURE`, primero configurar el secreto o el token en los callers legítimos y recién después prender el flag.

## 7. Correrlo y testearlo

Desde la raíz del repo:

```bash
ENVIRONMENT=development uv run uvicorn integrity_attestation_service.main:app --port 8012 --reload
ENVIRONMENT=development uv run python -m integrity_attestation_service.workers.attestation_consumer

# Verificar un directorio de JSONL contra una clave pública
uv run python scripts/verify-attestations.py \
  --jsonl-dir apps/integrity-attestation-service/attestations/ \
  --pubkey-pem apps/integrity-attestation-service/dev-keys/dev-public.pem \
  --modo-desarrollo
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
- `apps/integrity-attestation-service/src/integrity_attestation_service/services/journal.py` — modelo `Attestation`, escritura del JSONL e índice por episodio.
- `apps/integrity-attestation-service/src/integrity_attestation_service/services/request_mac.py` — MAC de los pedidos del stream.
- `apps/integrity-attestation-service/src/integrity_attestation_service/workers/attestation_consumer.py` — consumer del stream.
- `apps/integrity-attestation-service/dev-keys/` — claves de desarrollo y `regenerate.py` ([README](../../apps/integrity-attestation-service/dev-keys/README.md)).
- `apps/ctr-service/src/ctr_service/services/attestation_producer.py` — productor.
- `scripts/verify-attestations.py`, `scripts/verify-attestation-deployment.py`, `scripts/smoke-test-attestation.sh`.
- El verificador externo (`scripts/verify-attestations.py`) falla ante duplicados en conflicto, rechaza la clave de ejemplo sin `--modo-desarrollo`, admite fijar la huella de la clave (`--huella-sha256`) y cruza el journal con los cierres de la base del CTR o con su exportación `cierres_ctr_v1` (`--exportar-cierres`, `--cruce-export`). Procedimiento en `docs/pilot/auditabilidad-externa.md`.
- [ADR-021](../adr/021-external-integrity-attestation.md).
