# Deploy limpio en EasyPanel (sin GPU y sin stack externo de observabilidad/Keycloak)

## Objetivo
Esta guía deja la plataforma lista para desplegar en EasyPanel evitando errores por:
- dependencias GPU,
- servicios externos removidos (Grafana/Keycloak/Otel/Jaeger/Prometheus/Loki/keycloak-db),
- conflictos de proxy (EasyPanel ya incluye reverse proxy),
- builds cruzados (un servicio instalando dependencias de todo el monorepo).

## 1) Servicios removidos del compose
En `infrastructure/docker-compose.prod.yml` se removieron/comentaron:
- `keycloak-db`
- `keycloak`
- `otel-collector`
- `jaeger`
- `prometheus`
- `loki`
- `grafana`

No se tocaron los demás servicios de negocio.

## 2) GPU removida
En `apps/content-service/src/content_service/embedding/embedder.py` se forzó `device = "cpu"` para evitar runtime CUDA/NVIDIA.

## 3) Build individual por servicio (cambio clave para EasyPanel)
Todos los Dockerfiles Python ahora instalan **solo su paquete** de workspace con `uv sync --package <nombre-paquete> --no-dev` (en lugar de `--all-packages`).

Esto evita que al buildear `api-gateway` (o cualquier otro) se descarguen deps de servicios no relacionados (por ejemplo, stacks de IA/GPU).

### Matrix de build (EasyPanel)
Para cada servicio en EasyPanel (tipo **App > Dockerfile**):

- **Build context / Ruta de compilación**: `/` — la raíz del repo.
  > ⚠️ **Cambio obligatorio al mergear el PR #33.** Hasta ese merge los servicios
  > de EasyPanel apuntan a `/AI-NativeV3-main`, que era el wrapper del monorepo.
  > El PR #33 colapsa ese wrapper a la raíz, así que ese directorio **deja de
  > existir**. Hay que actualizar la Ruta de compilación de los **13 servicios +
  > el de frontends** ANTES de deployar: el que quede apuntando a la ruta vieja
  > falla el build.
- **Dockerfile path**: `apps/<servicio>/Dockerfile`.
- **Port interno**: el `SERVICE_PORT`/`ENTRYPOINT` de cada servicio.

| Servicio | Dockerfile | Puerto |
|---|---|---:|
| api-gateway | `apps/api-gateway/Dockerfile` | 8000 |
| academic-service | `apps/academic-service/Dockerfile` | 8002 |
| evaluation-service | `apps/evaluation-service/Dockerfile` | 8004 |
| analytics-service | `apps/analytics-service/Dockerfile` | 8005 |
| tutor-service | `apps/tutor-service/Dockerfile` | 8006 |
| ctr-service | `apps/ctr-service/Dockerfile` | 8007 |
| classifier-service | `apps/classifier-service/Dockerfile` | 8008 |
| content-service | `apps/content-service/Dockerfile` | 8009 |
| governance-service | `apps/governance-service/Dockerfile` | 8010 |
| ai-gateway | `apps/ai-gateway/Dockerfile` | 8011 |
| **execution-service** | `apps/execution-service/Dockerfile` | 8013 |
| **execution-runner** | `apps/execution-service/Dockerfile.runner` | 8015 |

### Ejecución server-side (ADR-060) — los dos servicios nuevos

`execution-service` y `execution-runner` **no existían antes**: hay que crearlos,
no redeployarlos. De a uno por vez — el VPS tiene la RAM justa.

**Variables obligatorias.** `RUNNER_TOKEN`, `JAVA_IMAGE` y `PYTHON_IMAGE` son las
que hacen que el runner ni arranque si faltan o están mal; `INTERNAL_SERVICE_TOKEN`
falla en silencio, que es peor:

| Variable | Dónde | Por qué |
|---|---|---|
| `RUNNER_TOKEN` | ambos, **mismo valor** | Secreto compartido. Sin él el runner **no arranca** fuera de dev. `openssl rand -base64 32` |
| `JAVA_IMAGE` | ambos | Pineada por **digest**, no por tag. Con tag mutable el runner **no arranca**. `docker inspect --format='{{index .RepoDigests 0}}' <imagen>` |
| `PYTHON_IMAGE` | execution-runner | Desde HU-015. Imagen de Python (`python:3.12-slim`) pineada por **digest** de 64 hex, mismo control que `JAVA_IMAGE`: con tag el runner **no arranca**. Se usa SOLO para la corrección con IA; el Probar del alumno en Python sigue en Pyodide. `docker pull python:3.12-slim && docker inspect --format='{{index .RepoDigests 0}}' python:3.12-slim` |
| `PSEINT_IMAGE` | execution-runner | Desde HU-030, **opcional**. Imagen del sandbox de PSeInt (`ghcr.io/<dueño>/pseint-sandbox`), pineada por **digest** de 64 hex si se carga: con tag el runner **no arranca**, igual que las otras. **Si falta**, el runner arranca igual, Java y Python siguen andando, y la corrección con IA de un ejercicio PSeInt sale **sin ejecutar** (el runner responde 503 `lenguaje_no_disponible`, todos los casos quedan `skipped` y no es fallo de infraestructura). El alumno no lo nota: ejecuta y prueba PSeInt en el navegador. Ver «Imagen de PSeInt» abajo. |
| `RUNNER_URL` | execution-service | Apunta al runner por la red interna |
| **`INTERNAL_SERVICE_TOKEN`** | execution-service y **tutor-service**, **mismo valor** | ⚠️ Si no coincide, los ejercicios **con casos ocultos** pierden su `tests_ejecutados`: el tutor los rechaza con 422 y la emisión falla soft. **No se cae nada** — queda un agujero en el corpus, justo en los ejercicios que sostienen el claim del ADR-060. Vigilar `execution_ctr_emissions_failed_total`. |
| `EXECUTION_ENABLED` | execution-service | Default **`false`** (falla cerrado, como el resto del servicio): un deploy que no la toque deja la ejecución **apagada**, que es el estado seguro. Para encender hay que ponerla explícitamente en `true`, y recién después abrir de a una comisión con `EXECUTION_ENABLED_COMISIONES`. Hasta el 2026-08-03 el default era `true` y esta fila advertía lo contrario: era la única pieza del ADR-060 que fallaba abierto. |

**Orden del deploy de HU-015 (Python en el sandbox).** El runner que trae HU-015
exige `PYTHON_IMAGE` por digest al arrancar, igual que `JAVA_IMAGE`. Si falta o
va por tag, el runner **no arranca, y con él se cae también la ejecución de
Java**: no es "Python apagado", es el sandbox entero abajo. Por eso:

1. **Cargar `PYTHON_IMAGE` en el execution-runner**, por digest de 64 hex
   (comando en la tabla de arriba), antes de tocar ningún build.
2. **Redeployar el execution-runner** y comprobar que arrancó (`/health` 200 y,
   en el host, `bash scripts/verificar-despliegue-ejecucion.sh`, que valida las
   dos imágenes).
3. **Recién después, redeployar el execution-service.** Al revés, el servicio
   nuevo le pide `language=python` a un runner viejo que no lo entiende.

De a un servicio por vez, como siempre. El runner nuevo además mata el
contenedor cuando un programa vence el wall time (`--name` + `docker kill`):
antes moría solo el CLI de `docker run` y el contenedor seguía al 100% de CPU.
Y con `episode_id` el servidor no ejecuta Python: el Probar del alumno sigue
en Pyodide; server-side corre solo la corrección con IA, que llega sin episodio.

**Imagen de PSeInt (HU-030, ADR-064).** La construye y publica GitHub, no
EasyPanel: el workflow `.github/workflows/pseint-sandbox.yml` corre en cada push
a `main` que toque `packages/pseint/**` o `infrastructure/pseint-sandbox.Dockerfile`
(y a mano con *Run workflow*), la sube a `ghcr.io/<dueño>/pseint-sandbox`, le
hace una prueba de humo con las banderas del runner y deja en el resumen del job
una línea `PSEINT_IMAGE=ghcr.io/...@sha256:<64 hex>`. Para activarla:

1. Copiar esa línea **entera** (el digest se corta fácil al pegarlo) a la
   variable `PSEINT_IMAGE` del execution-runner. Si el paquete de GHCR es
   privado, el host necesita `docker login ghcr.io` o hacerlo público.
2. Redeployar **solo el execution-runner**. Al arrancar baja la imagen en segundo
   plano (warmup) y su `GET /health/live` lista los lenguajes que puede correr:
   `{"status":"alive","lenguajes":["java","python","pseint"]}`. Sin `pseint` en
   esa lista, la imagen no está cargada.
3. Comprobar en el host con `PSEINT_IMAGE=<valor> bash scripts/verificar-despliegue-ejecucion.sh`.

Cada cambio del intérprete publica una imagen nueva con otro digest: hasta que
no se copie el digest nuevo, el servidor sigue corrigiendo con el intérprete
anterior mientras el navegador ya usa el nuevo. Mientras `PSEINT_IMAGE` esté
vacía, el arranque del runner deja un aviso `runner_sin_pseint` en el log.

**El runner NO debe ser alcanzable desde fuera de la red interna.** Su Dockerfile
bindea `0.0.0.0`, así que esto depende de que EasyPanel no publique el puerto
8015. Es el control D3 del ADR-060: el runner es el único con el socket de
Docker, y permitir `POST /containers/create` es permitir crear un contenedor
privilegiado con `/` montado.

Verificar sobre el host del runner, antes de habilitar:

```bash
bash scripts/verificar-despliegue-ejecucion.sh
```

Su paso 0 avisa si Docker corre **rootless** — en ese caso el runner sobra.

---

## 4) Variables `.env` por servicio (EasyPanel > Environment)

> Regla: usar los nombres en MAYÚSCULAS exactamente como abajo. Valores por ambiente (`dev/stage/prod`) y URLs internas de EasyPanel (`http://<service-name>:<port>`).

### api-gateway
`SERVICE_NAME, SERVICE_PORT, ENVIRONMENT, LOG_LEVEL, LOG_FORMAT, CORS_ORIGINS, OTEL_ENDPOINT, SENTRY_DSN, KEYCLOAK_URL, KEYCLOAK_REALM, ACADEMIC_SERVICE_URL, EVALUATION_SERVICE_URL, ANALYTICS_SERVICE_URL, TUTOR_SERVICE_URL, CTR_SERVICE_URL, CLASSIFIER_SERVICE_URL, CONTENT_SERVICE_URL, GOVERNANCE_SERVICE_URL, AI_GATEWAY_URL, RATE_LIMIT_REDIS_URL, RATE_LIMIT_DEFAULT, RATE_LIMIT_ENABLED, JWT_ISSUER, JWT_AUDIENCE, JWT_JWKS_URI, JWT_JWKS_CACHE_TTL, DEV_TRUST_HEADERS, DEMO_USER_ID, DEMO_TENANT_ID, DEMO_USER_EMAIL, DEMO_USER_ROLES, DEMO_USER_REALM`

### academic-service
`SERVICE_NAME, SERVICE_PORT, ENVIRONMENT, LOG_LEVEL, LOG_FORMAT, CORS_ORIGINS, OTEL_ENDPOINT, SENTRY_DSN, KEYCLOAK_URL, KEYCLOAK_REALM, ACADEMIC_DB_URL, DB_ECHO, GOVERNANCE_SERVICE_URL, AI_GATEWAY_URL, CONTENT_SERVICE_URL, CLASSIFIER_SERVICE_URL, TP_GENERATOR_PROMPT_VERSION, TP_GENERATOR_DEFAULT_MODEL, EJERCICIO_GENERATOR_PROMPT_VERSION, EJERCICIO_GENERATOR_DEFAULT_MODEL`

### evaluation-service
`SERVICE_NAME, SERVICE_PORT, ENVIRONMENT, LOG_LEVEL, LOG_FORMAT, CORS_ORIGINS, OTEL_ENDPOINT, SENTRY_DSN, KEYCLOAK_URL, KEYCLOAK_REALM, ACADEMIC_DB_URL, CTR_SERVICE_URL, ACADEMIC_SERVICE_URL, EXECUTION_SERVICE_URL, AI_GATEWAY_URL, GOVERNANCE_SERVICE_URL, CORRECCION_MOTOR, CORRECCION_MODEL, ACTIVEIA_ENABLED, ACTIVEIA_MASTER_KEY, ACTIVEIA_URL, ACTIVEIA_SYNC_RUBRICAS_ENABLED`

> **Las tres URL de servicios internos NO son opcionales, aunque el codigo tenga default.**
> `EXECUTION_SERVICE_URL`, `AI_GATEWAY_URL` y `GOVERNANCE_SERVICE_URL` defaultean a
> `http://127.0.0.1:<puerto>` — que **adentro del contenedor apunta a si mismo**. El servicio
> arranca igual, contesta `/health` igual, y falla recien cuando alguien dispara una correccion.
>
> Es el mismo modo de falla que costo el incidente del 2026-08-03 con el api-gateway (sin
> `EXECUTION_SERVICE_URL` apuntaba a `127.0.0.1:8013`, o sea a si mismo) y se repitio en
> septiembre con el evaluation-service. **Copiar los valores del `tutor-service`**, que ya los
> tiene resueltos contra la red interna. No inventarlos.

> **`CORRECCION_MOTOR` elige quien corrige, y el valor es `nativa` — con A.**
> Default `activeia` (el camino de siempre). `nativa` corrige contra `Ejercicio.rubrica`, la que
> el docente escribio, pasando por el ai-gateway.
>
> Un valor que el codigo no reconoce **cae a `activeia` en silencio**: `pydantic-settings` ignora
> las extras y la comparacion es por igualdad exacta. Un `CORRECCION_MOTOR=nativo` mal tipeado no
> da error — corrige con el motor equivocado.
>
> Y para que `nativa` funcione hacen falta DOS deploys, no uno: el `evaluation-service` (el
> codigo) y el `governance-service` (el prompt `correccion/v1.0.0` viaja **adentro de su imagen**,
> via `COPY . /app`). Sin el segundo, toda correccion cierra con `SIN_PROMPT`.

> **Corrección asistida por Active-IA — leer antes del primer deploy con esto adentro.**
>
> **`ACTIVEIA_ENABLED` va en `false`.** Mergear ≠ encender, igual que con `EXECUTION_ENABLED` en
> la epic de Java. El código sube apagado y prenderlo es una decisión aparte, después de los
> gates.
>
> **`ACTIVEIA_MASTER_KEY` hay que generarla y no puede quedar vacía**: `openssl rand -base64 32`.
> Es la clave con la que se cifran las credenciales de Active-IA de cada docente (AES-256-GCM).
> Sin ella el docente no puede conectar su cuenta, y el modo de falla es confuso — no explota al
> arrancar, explota recién cuando alguien intenta guardar una credencial.
>
> Es **propia y distinta de `BYOK_MASTER_KEY`**, a propósito (design D5): compartirlas ampliaría
> el blast radius de una superficie a dos. Nunca en disco ni en logs. Rotación: incidente I13 del
> runbook.
>
> **La migración `20260818_0002_activeia_credenciales` NO está aplicada en producción**
> (verificado el 2026-08-27: la tabla `activeia_rubrica_ejercicio` no existe). El deploy tiene
> que correr las migraciones del evaluation-service o el servicio levanta y falla al primer
> query. Consecuencia útil del mismo hecho: **nunca se sincronizó una rúbrica con Active-IA**, así
> que la primera sincronización arranca limpia.

### analytics-service
`SERVICE_NAME, SERVICE_PORT, ENVIRONMENT, LOG_LEVEL, LOG_FORMAT, CORS_ORIGINS, OTEL_ENDPOINT, SENTRY_DSN, KEYCLOAK_URL, KEYCLOAK_REALM, CTR_STORE_URL, CLASSIFIER_DB_URL, ACADEMIC_DB_URL`

### tutor-service
`SERVICE_NAME, SERVICE_PORT, ENVIRONMENT, LOG_LEVEL, LOG_FORMAT, CORS_ORIGINS, OTEL_ENDPOINT, SENTRY_DSN, REDIS_URL, GOVERNANCE_SERVICE_URL, CONTENT_SERVICE_URL, AI_GATEWAY_URL, CTR_SERVICE_URL, ACADEMIC_SERVICE_URL, EVALUATION_SERVICE_URL, DEFAULT_PROMPT_NAME, DEFAULT_PROMPT_VERSION, DEFAULT_MODEL, OPUS_MODEL, FEATURE_FLAGS_PATH, FEATURE_FLAGS_RELOAD_SECONDS, EPISODE_IDLE_TIMEOUT_SECONDS, ABANDONMENT_CHECK_INTERVAL_SECONDS, ENABLE_ABANDONMENT_WORKER, DISTRACTION_THRESHOLD_SECONDS, DISTRACTION_CHECK_INTERVAL_SECONDS, ENABLE_DISTRACTION_WORKER, SOCRATIC_COMPLIANCE_ENABLED`

### ctr-service
`SERVICE_NAME, SERVICE_PORT, ENVIRONMENT, LOG_LEVEL, LOG_FORMAT, CORS_ORIGINS, OTEL_ENDPOINT, SENTRY_DSN, KEYCLOAK_URL, KEYCLOAK_REALM, CTR_DB_URL, DB_ECHO, REDIS_URL, NUM_PARTITIONS, ACADEMIC_DB_URL`

> **`ACADEMIC_DB_URL` es obligatoria en el ctr-service y en el classifier-service (HU-017).**
> Con Clerk toda cuenta trae `estudiante,docente`, así que el rol no separa a un alumno de un
> docente: lo que separa es la membresía en `usuarios_comision` (academic_main), y para leerla
> hace falta esta variable. **Copiar el valor del academic-service** (mismo
> `postgresql+asyncpg://...academic_main`, solo se usa para leer).
>
> Sin ella, los dos servicios **fallan cerrado**: responden **503** a todo el que no sea
> oversight (`superadmin`, `docente_admin`, service-accounts) ni dueño del episodio. El alumno
> sigue viendo su propio CTR y su clasificación; el docente pierde la auditoría, la cola de
> revisión y el detalle de clasificaciones hasta que se cargue. Antes de HU-017 la falta era
> silenciosa y dejaba que cualquiera leyera el CTR de otro alumno.
>
> `ENFORCE_COMISION_ACCESS=false` apaga el chequeo: es **solo para dev** sin base académica.
> Nunca en producción.
>
> **El redeploy del ctr-service va en una ventana sin alumnos** (regla de siempre: nunca en
> caliente con usuarios activos). Orden: cargar `ACADEMIC_DB_URL` primero, redeployar el
> ctr-service, después el classifier-service, de a uno.

### classifier-service
`SERVICE_NAME, SERVICE_PORT, ENVIRONMENT, LOG_LEVEL, LOG_FORMAT, CORS_ORIGINS, OTEL_ENDPOINT, SENTRY_DSN, CLASSIFIER_DB_URL, DB_ECHO, REDIS_URL, CTR_SERVICE_URL, AI_GATEWAY_URL, LEXICAL_ANOTACION_OVERRIDE_ENABLED, GUARDRAIL_MODIFIER_ENABLED, EJE_FINO_MAX_TOKENS, EJE_FINO_JUEZ_VERSION, EJE_FINO_JUEZ_V3_PROMPT, ACADEMIC_DB_URL`

> **Barrido de pendientes (HU-051).** `BARRIDO_TENANT_IDS` (JSON, p. ej. `'["<uuid del tenant>"]'`)
> lista los tenants que se barren desde el arranque: con RLS forzado `classifier_db` no deja listarlos.
> **Cargar el tenant del piloto**; sin la variable igual funciona, pero tras cada reinicio un tenant
> recién entra al barrido con su primer `POST /classify_episode`. Opcionales: `BARRIDO_HABILITADO`
> (default `true`), `BARRIDO_INTERVALO_SEGUNDOS` (300), `BARRIDO_PENDIENTE_MAX_DIAS` (7),
> `BARRIDO_LOTE_MAXIMO` (50 trazas por tenant y por tarea en cada pasada),
> `BARRIDO_REVISAR_CADA_SEGUNDOS` (1800).
>
> **Orden: la migración `20261126_0009` antes que el código nuevo.** El entrypoint del contenedor
> corre `alembic upgrade head` antes de uvicorn, pero si alembic falla **sigue igual** (`|| echo
> WARN`). Después del redeploy verificar `SELECT version_num FROM alembic_version` = `20261126_0009`
> en `classifier_db`. Sin la tabla, el POST sigue respondiendo 202 (la anotación falla y se loguea
> `classify_episode_no_se_pudo_anotar_pendiente`) y cada pasada del barrido loguea
> `barrido_pasada_fallo`: nada se rompe, pero nada se reintenta.
>
> Para seguirlo: `SELECT estado, COUNT(*) FROM clasificaciones_pendientes GROUP BY 1;` (con
> `app.current_tenant` seteado o como superusuario) y el log `barrido_pasada` con sus contadores.

> `ACADEMIC_DB_URL` obligatoria (HU-017): ver la nota del ctr-service. Sin ella, revisar una
> clasificación, la cola de revisión y `GET /classifications/{id}` responden 503 a quien no sea
> `superadmin`/`docente_admin` (el alumno dueño igual ve la suya).

> `EJE_FINO_JUEZ_VERSION` elige qué juez corre el eje fino: `v1` (default si no se setea, el de
> siempre), `v2` (codebook MTAC v1) o `v3` (codebook MTAC v2, el elegido en la HU-002). Los tres usan
> el mismo modelo (`EJE_FINO_MODEL`, Gemini por OpenRouter vía ai-gateway). Mergear el código no
> prende nada: **para activar el v3 se setea `EJE_FINO_JUEZ_VERSION=v3` sólo en el classifier-service
> y se reinicia ese servicio**; para volver atrás, se borra la variable (o `v1`) y se reinicia. No
> hace falta reclasificar: cada veredicto guarda `prompt_version` y `juez_version`. Con `v2`/`v3` la
> pasiva también la decide el juez, y lo que no sale `ok` va a la cola de revisión: mirar cuántos
> episodios caen ahí los primeros días con
> ```sql
> SELECT features->'regimen_llm'->>'estado', COUNT(*) FROM classifications
> WHERE is_current AND features->'regimen_llm'->>'juez_version' = 'v3'
> GROUP BY 1 ORDER BY 2 DESC;
> ```

> `EJE_FINO_JUEZ_V3_PROMPT` elige el prompt del juez v3 (solo cuenta con `EJE_FINO_JUEZ_VERSION=v3`):
> `mtac_v2_juez_v3.1.0` (default si no se setea), `mtac_v2_juez_v3.0.0` o `mtac_v2_juez_v3.2.0`
> (HU-094: ve los intentos de manipulación que detecta el tutor, las salidas de tema y la copia de
> lo que dicta el tutor, y sus ejemplos son ficticios). **Para prender la v3.2.0 se setea
> `EJE_FINO_JUEZ_V3_PROMPT=mtac_v2_juez_v3.2.0` sólo en el classifier-service y se reinicia ese
> servicio**; para volver atrás, se borra la variable y se reinicia. Lo ya clasificado no se
> reclasifica: no entra al `classifier_config_hash` y cada veredicto guarda su `prompt_version`.
> Antes de prenderla conviene correr la comparación de la HU-094 (`apps/classifier-service/scripts/hu094/comparar_juez_v3.py`,
> gasta 24 llamadas al modelo). Para ver qué versión juzgó cada episodio:
> ```sql
> SELECT features->'regimen_llm'->>'prompt_version', COUNT(*) FROM classifications
> WHERE is_current GROUP BY 1 ORDER BY 2 DESC;
> ```

> `EJE_FINO_MAX_TOKENS` (default **6000**) es el techo de salida del juez LLM. Gemini 2.5 gasta
> tokens de *thinking* del mismo presupuesto con el que escribe, así que si queda corto el JSON
> llega cortado y el veredicto se pierde: el episodio cae al proxy conductual y va a revisión
> humana. Se diagnostica con esta consulta sobre `classifier_db` — si aparece "truncada", subir
> el número **sin tocar código**:
> ```sql
> SELECT features->'regimen_llm'->>'razon', COUNT(*) FROM classifications
> WHERE is_current AND features->'regimen_llm'->>'estado' = 'error_parseo'
> GROUP BY 1 ORDER BY 2 DESC;
> ```
> **No entra al `classifier_config_hash`** (que sólo cubre `tree_version` + `profile`): moverlo
> no invalida clasificaciones existentes ni obliga a reclasificar.

### content-service
`SERVICE_NAME, SERVICE_PORT, ENVIRONMENT, LOG_LEVEL, LOG_FORMAT, CORS_ORIGINS, OTEL_ENDPOINT, SENTRY_DSN, KEYCLOAK_URL, KEYCLOAK_REALM, CONTENT_DB_URL, DB_ECHO, S3_ENDPOINT, S3_ACCESS_KEY, S3_SECRET_KEY, S3_BUCKET_MATERIALS`

### governance-service
`SERVICE_NAME, SERVICE_PORT, ENVIRONMENT, LOG_LEVEL, LOG_FORMAT, CORS_ORIGINS, OTEL_ENDPOINT, SENTRY_DSN, PROMPTS_REPO_PATH`

### ai-gateway
`SERVICE_NAME, SERVICE_PORT, ENVIRONMENT, LOG_LEVEL, LOG_FORMAT, CORS_ORIGINS, OTEL_ENDPOINT, SENTRY_DSN, REDIS_URL, LLM_PROVIDER, DEFAULT_MONTHLY_BUDGET_USD, ANTHROPIC_API_KEY, OPENAI_API_KEY, GEMINI_API_KEY, MISTRAL_API_KEY, BYOK_MASTER_KEY, BYOK_ENABLED, ACADEMIC_DB_URL`

`OPENROUTER_PROVIDER_PREFS` (opcional, HU-077): JSON objeto que fija el proveedor de OpenRouter por modelo; se pasa tal cual como `provider` en cada pedido. Vacía = sin preferencias. Ejemplo: `{"deepseek/deepseek-v4.1-flash-1017":{"order":["deepinfra"],"allow_fallbacks":false}}`. Detalle en `docs/servicios/ai-gateway.md` §9.

### integrity-attestation-service (si lo publicás)
`SERVICE_NAME, SERVICE_PORT, ENVIRONMENT, LOG_LEVEL, LOG_FORMAT, CORS_ORIGINS, OTEL_ENDPOINT, SENTRY_DSN, REDIS_URL, ATTESTATION_PRIVATE_KEY_PATH, ATTESTATION_PUBLIC_KEY_PATH, ATTESTATION_LOG_DIR`

---

## 5) Configuración de Domain en EasyPanel (frontend)
Para mostrar frontend correctamente, no uses Nginx externo adicional: EasyPanel ya maneja el proxy.

### Config recomendada
En el Domain del servicio frontend (`frontends`):

- **HTTPS**: ON
- **Host**: `tu-dominio` (ej: `ai-native-radar-b2b.3xzl86.easypanel.host`)
- **Path (arriba)**: `/`

**Destination**
- **Protocol**: `HTTP`
- **Port**: `80`
- **Path (destination)**: `/`
- **Compose Service**: `frontends`

### Reglas clave
1. **Un dominio por app pública** (frontend, api-gateway, etc.) para evitar rutas ambiguas.
2. Si frontend consume API por `/api`, apunta otro Domain al `api-gateway` o usa el mismo host con path `/api` al servicio API.
3. `CORS_ORIGINS` debe incluir el host final HTTPS del frontend.
4. No publicar puertos manualmente en compose para estos servicios; EasyPanel enruta internamente por Domain.


## 6.1) Frontends en EasyPanel (Vite dev/proxy)

Si publicas `web-admin`, `web-teacher` o `web-student` con Vite, el proxy de `/api` usa `VITE_API_URL`.

- Si `VITE_API_URL` no esta seteada durante el **build** del frontend, el bundle puede terminar apuntando al fallback local en escenarios de Vite/proxy mal configurados.
- En EasyPanel con `infrastructure/frontends.Dockerfile`, `VITE_API_URL` debe cargarse como **Build Arg** (no solo variable runtime), porque Vite inyecta `import.meta.env` al compilar.
- Configura `VITE_API_URL` con la URL publica del gateway (ej. `https://api.tudominio.com`). Si usas URL interna (`http://api-gateway:8000`), solo sirve cuando quien resuelve esa URL es otro contenedor, no el navegador del usuario final.
- Evita hostnames mal tipeados: el nombre interno debe coincidir exactamente con el service name de EasyPanel (sin inventar `_` o `-`).

#### Sentry en los frontends (opcional)

Cargar como **Build Args** de `infrastructure/frontends.Dockerfile`:

| Build Arg | Valor |
|---|---|
| `VITE_SENTRY_DSN` | DSN del proyecto de front (uno para las 4 apps; se filtra por el tag `app`) |
| `VITE_SENTRY_ENVIRONMENT` | `production` (default) |
| `VITE_SENTRY_RELEASE` | hash del commit desplegado |
| `SENTRY_AUTH_TOKEN` | secreto, para subir sourcemaps |
| `SENTRY_ORG`, `SENTRY_PROJECT` | slugs de Sentry |

Sin DSN no se envía nada. Sin token, org y proyecto no se generan sourcemaps.
Con ellos se suben a Sentry y se borran del bundle; si la subida falla, falla el build.

Ejemplo recomendado para frontends publicados por dominio:

```env
VITE_API_URL=https://api.ai-native-tutor-socratico-api-gateway.3xzl86.easypanel.host
```

Con eso, llamadas como `/api/v1/universidades/mine` y `/api/v1/materias/mias` dejan de depender del fallback local.

## 6) Ejemplo de Domains mínimos

### Frontend público
- Host: `app.tudominio.com`
- Path: `/`
- Destination service: `frontends`
- Destination port: `80`

### API pública
- Host: `api.tudominio.com`
- Path: `/`
- Destination service: `api-gateway`
- Destination port: `8000`

> Alternativa: mismo host para ambos
- `app.tudominio.com` + Path `/` -> `frontends:80`
- `app.tudominio.com` + Path `/api` -> `api-gateway:8000`

## 7) Qué revisar si un servicio no levanta en EasyPanel
1. El Dockerfile del servicio correcto está seleccionado (`apps/<servicio>/Dockerfile`).
2. No usaste `--all-packages` en build (ya queda corregido en repo).
3. Las variables `.env` requeridas del servicio están cargadas en Environment.
4. URLs internas entre servicios apuntan a `http://<service-name>:<port>`.
5. El Domain (si aplica) apunta al puerto correcto del servicio.
6. Si ves `ModuleNotFoundError: No module named 'platform_observability'` en `api-gateway`, confirmá que la imagen incluya la versión con `platform-observability` en `apps/api-gateway/pyproject.toml` y rebuild sin cache.

## 8) Opciones para reemplazar lo removido (especial foco GPU)

### Reemplazos para GPU (si más adelante la necesitás)
1. **Mantener CPU (actual)**
   - Costo menor y máxima compatibilidad EasyPanel.
2. **Embeddings externos vía API**
   - OpenAI / Azure OpenAI / servicios gestionados.
   - Evita gestionar drivers GPU.
3. **Servicio de embeddings separado con GPU**
   - Desplegar en proveedor dedicado (RunPod, vast.ai, k8s con GPU) y consumir por HTTP interno/privado.
4. **Modelo más liviano CPU-first**
   - Ajustar `model_name` a variantes optimizadas para CPU.

### Reemplazos para servicios removidos
- **Keycloak**: Auth0, Clerk, Cognito, Supabase Auth, Zitadel.
- **Observabilidad**: Grafana Cloud (Prom/Loki/Tempo), Datadog, New Relic, Elastic Cloud.
- **OTel Collector**: agente gestionado del proveedor de observabilidad.

## 9) Nota operativa
Si necesitás reactivar observabilidad o IdP, recomendación práctica para EasyPanel:
- mantenerlos fuera del compose principal (servicios gestionados o proyecto aparte),
- y conectar por variables de entorno/URLs.
