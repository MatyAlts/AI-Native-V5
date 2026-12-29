# governance-service

## 1. Qué hace

Sirve los prompts versionados de la plataforma (tutor, corrección, devolución, generadores de TP y de ejercicios) leyéndolos de un repositorio de prompts en disco, y devuelve con cada uno su SHA-256. Si la versión declara un hash en su `manifest.yaml` y el contenido no coincide, se niega a servirla. Ese hash es el que el tutor registra como `prompt_system_hash` en el CTR, y es lo que permite recuperar el texto exacto del prompt de cualquier episodio (ADR-009).

Pertenece al **plano pedagógico-evaluativo**. Es **solo interno**: no está en el `ROUTE_MAP` del api-gateway.

## 2. Puerto, base y dependencias

| | |
|---|---|
| Puerto | `8010` |
| Base | Ninguna. La fuente es el filesystem en `PROMPTS_REPO_PATH` (en el repo: `ai-native-prompts/`). |
| Depende de | Nada en runtime. |

Quién lo llama (directo, sin pasar por el gateway):

- **tutor-service**: `GET /api/v1/prompts/tutor/{version}` al abrir y al reanudar episodios. Manda `X-Internal-Service-Token` si tiene `INTERNAL_SERVICE_TOKEN` configurado.
- **academic-service**: `tp_generator`, `ejercicio_generator` y sus variantes por lenguaje (`<base>_<lenguaje>`, por ejemplo `tp_generator_java`), para la generación con IA (ADR-036).
- **evaluation-service**: `correccion` (corrección con IA) y `devolucion` (borrador de la devolución al alumno).

## 3. Endpoints

`routes/prompts.py`, prefijo `/api/v1`. Todo el router pasa por `require_gateway_auth` (ver configuración).

| Método | Ruta | Qué hace |
|---|---|---|
| `GET` | `/api/v1/active_configs` | Devuelve el manifest global (`{"active": {"default": {...}, "<tenant_uuid>": {...}}}`). Es **declarativo**: ningún servicio lo consulta para decidir qué versión usar. Si el archivo no existe, devuelve un default fijo (`tutor: v1.0.0`, `classifier: v1.0.0`). |
| `GET` | `/api/v1/prompts/{name}/{version}` | Devuelve `{name, version, content, hash, path}`. 404 si no existe `prompts/{name}/{version}/system.md`. 500 `Prompt integrity compromised: ...` si el hash declarado no coincide. |
| `POST` | `/api/v1/prompts/{name}/{version}/verify` | Recomputa el hash. 200 con `valid: true`, o 200 con `valid: false` y el motivo si no coincide (no 500: es para auditoría). 404 si no existe. |

`routes/health.py` (sin auth):

| Método | Ruta | Qué hace |
|---|---|---|
| `GET` | `/health`, `/health/ready` | Check crítico `prompts_filesystem`: que exista y sea legible `{PROMPTS_REPO_PATH}/prompts/tutor/v1.0.1/system.md`. 503 si no. |
| `GET` | `/health/live` | Liveness. |
| `GET` | `/` | Nombre y versión. |

## 4. Estructura del repositorio de prompts

```
{PROMPTS_REPO_PATH}/
├── manifest.yaml                  # versiones "activas" por tenant (declarativo)
└── prompts/
    └── <name>/
        └── <version>/
            ├── system.md          # el prompt
            └── manifest.yaml      # opcional: files: system.md: <sha256>
```

Familias presentes en `ai-native-prompts/prompts/`: `tutor` (de `v1.0.0` a `v1.13.0`), `correccion`, `devolucion`, `reflection`, `tp_generator`, `tp_generator_java`, `ejercicio_generator`, `ejercicio_generator_java` (todas `v1.0.0` salvo el tutor). El `manifest.yaml` raíz declara hoy `tutor: v1.13.0` como activo.

El hash es `sha256(content.encode("utf-8")).hexdigest()` sobre el texto de `system.md` (`services/prompt_loader.py::compute_content_hash`). El servicio no tiene modelos ni tablas.

## 5. Configuración

`config.py` (`Settings`, lee `.env`):

| Variable | Default | Para qué |
|---|---|---|
| `PROMPTS_REPO_PATH` | `/var/lib/platform/prompts` | Raíz del repo de prompts. En dev apuntarla a `ai-native-prompts/`. |
| `REQUIRE_GATEWAY_SIGNATURE` | automático | Cuando no se exige, la auth es un no-op. Cuando se exige, cada request a `/api/v1/*` tiene que traer un `X-Internal-Service-Token` válido **o** una firma HMAC del gateway válida (`X-Gateway-Signature` + `X-Gateway-Ts`); si no, 401. |
| `GATEWAY_SHARED_SECRET` | vacío | Secreto de la firma del gateway. |
| `GATEWAY_SIGNATURE_ACCEPT_LEGACY` | `true` | Transición de la firma del gateway (ANV5-AUTH-002). Si el pedido trae la firma versión 2 (`X-Gateway-Signature-V2`), manda ella. Si no la trae, con `true` se acepta la firma vieja, que no cubre el email, y con `false` se rechaza. Se apaga cuando gateway y servicios ya están desplegados (cierre en [api-gateway.md](api-gateway.md)). |
| `INTERNAL_SERVICE_TOKEN` | vacío | Token de service-account. Vacío deshabilita ese camino (no hay bypass con string vacío). Comparación en tiempo constante. |
| `INTERNAL_SERVICE_TOKEN_ACADEMIC`, `INTERNAL_SERVICE_TOKEN_EVALUATION`, `INTERNAL_SERVICE_TOKEN_TUTOR`, `INTERNAL_TOKEN_SOLO_POR_SERVICIO`, `GATEWAY_SIGNATURE_STRICT_STARTUP` | vacío, vacío, vacío, `false`, `false` | ANV5-AUTH-003. Acepta pedidos directos de academic (`INTERNAL_SERVICE_TOKEN_ACADEMIC`), evaluation (`INTERNAL_SERVICE_TOKEN_EVALUATION`), tutor (`INTERNAL_SERVICE_TOKEN_TUTOR`): con el token de ese emisor cargado acá, el pedido se compara contra ese token y solo puede declarar los roles de la tabla `EMISORES_ACEPTADOS` (403 si declara otro). `INTERNAL_TOKEN_SOLO_POR_SERVICIO=true` deja de aceptar el token compartido. `GATEWAY_SIGNATURE_STRICT_STARTUP=true` hace que no arranque fuera de desarrollo sin `GATEWAY_SHARED_SECRET` (por defecto arranca con un WARNING). Plan de activación en [`api-gateway.md`](api-gateway.md#identidad-entre-servicios-anv5-auth-003). |
| `ENVIRONMENT` | `production` | Sin declarar se asume producción. En desarrollo, declarar `ENVIRONMENT=development`. |
| `LOG_LEVEL` / `LOG_FORMAT` | `info` / `json` | Logging. |
| `CORS_ORIGINS` | `[]` | Orígenes permitidos. |
| `OTEL_ENDPOINT` | `http://127.0.0.1:4317` | OpenTelemetry. |
| `SENTRY_DSN` | vacío | Sentry. |

`REQUIRE_GATEWAY_SIGNATURE` sin declarar es automático (ANV5-AUTH-003): se exige la firma si el servicio tiene `GATEWAY_SHARED_SECRET` y `ENVIRONMENT` no es de desarrollo. Declarada (`true` o `false`), manda ella; `false` es la vía de escape.

Orden de activación de `REQUIRE_GATEWAY_SIGNATURE`: primero configurar el token en los callers, después prender el flag. Al revés, el tutor no puede abrir episodios. Los `GovernanceClient` del tutor-service, academic-service y evaluation-service mandan `X-Internal-Service-Token` cuando tienen `INTERNAL_SERVICE_TOKEN` configurado.

## 6. Invariantes y gotchas

- **Fail-loud ante manipulación** (ADR-009): si el `manifest.yaml` de la versión declara un hash distinto del computado, `GET` responde 500 y el episodio no se abre. No todas las versiones tienen manifest (por ejemplo `tutor/v1.0.0`, `v1.1.0`, `v1.2.0` y los generadores): esas se sirven sin verificación.
- **El tutor no consulta `active_configs`**: usa su propio `DEFAULT_PROMPT_VERSION` (`apps/tutor-service/src/tutor_service/config.py`). Rotar el prompt exige mover los dos: el `manifest.yaml` raíz y esa variable. Lo cubre `apps/tutor-service/tests/unit/test_config_prompt_version.py`.
- **Versiones nuevas, nunca in-place**: un prompt activo no se edita; se crea una versión nueva con su `manifest.yaml`. Las viejas quedan en disco para reproducir episodios históricos. Un episodio abierto conserva la versión con la que abrió.
- **Desplegar governance antes que el tutor**: si el tutor pide una versión que governance todavía no tiene, recibe 404 y `POST /api/v1/episodes` falla.
- **El health mira una versión fija**: `DEFAULT_TUTOR_PROMPT_VERSION = "v1.0.1"` en `routes/health.py`, no la versión activa. El readiness puede dar verde aunque falte la versión que el tutor pide.
- **Caché sin invalidación**: `PromptLoader` cachea por `(name, version)` en memoria. Si se edita un archivo con el servicio corriendo, hay que reiniciarlo.
- **Parser mínimo**: `_declared_hash()` y `active_configs()` leen línea por línea, sin PyYAML. No soportan anchors ni escalares multilínea. `tests/unit/test_manifests_de_prompts_parsean.py` verifica aparte que todo `manifest.yaml` sea YAML válido y declare el hash real.
- **Sin firmas GPG**: ADR-009 las prevé, pero el servicio solo verifica hashes de contenido.
- **No cambia el `classifier_config_hash`**: los prompts son de runtime, no del etiquetador.

## 7. Correrlo y testearlo

Desde la raíz del repo:

```bash
ENVIRONMENT=development PROMPTS_REPO_PATH="$(pwd)/ai-native-prompts" \
  uv run uvicorn governance_service.main:app --port 8010 --reload
curl http://127.0.0.1:8010/health/ready
curl http://127.0.0.1:8010/api/v1/prompts/tutor/v1.13.0
```

En `infrastructure/docker-compose.prod.yml` el repo de prompts se monta de solo lectura en `/var/lib/platform/prompts`.

Tests:

```bash
uv run pytest apps/governance-service/tests -v
```

Cubren el loader (hash, manifest, caché), que los manifests parseen y declaren el hash real, el bump de `tutor/v1.0.1`, la auth con y sin flag, la config y el health.

## 8. Archivos clave

- `apps/governance-service/src/governance_service/main.py`
- `apps/governance-service/src/governance_service/config.py`
- `apps/governance-service/src/governance_service/auth.py`
- `apps/governance-service/src/governance_service/routes/prompts.py`
- `apps/governance-service/src/governance_service/routes/health.py`
- `apps/governance-service/src/governance_service/services/prompt_loader.py`
- `ai-native-prompts/manifest.yaml`
- `ai-native-prompts/prompts/`

ADRs: [009](../adr/009-git-fuente-prompt.md), [036](../adr/036-tp-gen-caller-academic-service.md). Servicios relacionados: [tutor-service](./tutor-service.md), [academic-service](./academic-service.md), [evaluation-service](./evaluation-service.md).
