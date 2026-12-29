# Deploy en EasyPanel

Runbook del único método de despliegue vigente de la plataforma: servicios
construidos desde los Dockerfiles del repo y orquestados por EasyPanel, que
pone el reverse proxy y el TLS. El mapa de qué habla con qué está en
[`MAPA-DEPLOY.md`](MAPA-DEPLOY.md).

Lo que **no** está en el repo: la configuración del proyecto en EasyPanel
(servicios creados, dominios, variables cargadas). Este documento describe lo
que el código espera; lo que efectivamente está cargado en el panel se
verifica en el panel.

## 1. Qué hay en el repo y qué se usa

| Archivo | Uso real |
|---|---|
| `apps/<servicio>/Dockerfile` | Imagen de cada servicio Python. Es lo que construye EasyPanel. |
| `apps/execution-service/Dockerfile.runner` | Imagen del `execution-runner` (mismo paquete, otro entrypoint). |
| `infrastructure/frontends.Dockerfile` + `infrastructure/nginx-frontends.conf` | Imagen única `frontends`: build de los 4 SPA y nginx que los sirve y proxea `/api/`. |
| `infrastructure/docker-compose.prod.yml` | Referencia de cableado (variables, dependencias, workers del CTR). No incluye `execution-service`, `execution-runner` ni `integrity-attestation-service`. Tiene diferencias con lo que leen los servicios: ver §5.8. |
| `infrastructure/env.prod.example` | Plantilla de secretos para el compose. Incluye secciones de Keycloak y Grafana que el despliegue actual no usa. |
| `infrastructure/pseint-sandbox.Dockerfile` + `.github/workflows/pseint-sandbox.yml` | Imagen opcional del sandbox de PSeInt, publicada en GHCR (§6.3). |
| `scripts/backup.sh`, `scripts/restore.sh`, `infrastructure/systemd/platform-backup.*` | Backups (§9). |
| `.github/workflows/deploy.yml` | Camino Helm/Kubernetes **no usado**. Solo tiene `workflow_dispatch`; nunca desplegó nada. |
| `infrastructure/helm/`, `infrastructure/terraform/`, `ops/k8s/` | Material de referencia no desplegado. Ver el README de cada carpeta. |

## 2. Componentes

| Componente | Imagen / Dockerfile | Puerto interno | Dominio público |
|---|---|---:|---|
| `frontends` | `infrastructure/frontends.Dockerfile` | 80 | Sí |
| `api-gateway` | `apps/api-gateway/Dockerfile` | 8000 | Solo si los frontends se construyen con `VITE_API_URL` (§4) |
| `academic-service` | `apps/academic-service/Dockerfile` | 8002 | No |
| `evaluation-service` | `apps/evaluation-service/Dockerfile` | 8004 | No |
| `analytics-service` | `apps/analytics-service/Dockerfile` | 8005 | No |
| `tutor-service` | `apps/tutor-service/Dockerfile` | 8006 | No |
| `ctr-service` | `apps/ctr-service/Dockerfile` | 8007 | No |
| `ctr-worker-0` a `ctr-worker-7` (si se separan, §5.4) | `apps/ctr-service/Dockerfile` con `CTR_MODE=worker` | sin HTTP | No |
| `classifier-service` | `apps/classifier-service/Dockerfile` | 8008 | No |
| `content-service` | `apps/content-service/Dockerfile` | 8009 | No |
| `governance-service` | `apps/governance-service/Dockerfile` | 8010 | No |
| `ai-gateway` | `apps/ai-gateway/Dockerfile` | 8011 | No |
| `execution-service` | `apps/execution-service/Dockerfile` | 8013 | No |
| `execution-runner` | `apps/execution-service/Dockerfile.runner` | 8015 | **Nunca** |
| Postgres | `pgvector/pgvector:pg16` | 5432 | No |
| Redis | `redis:7-alpine` | 6379 | No |
| MinIO (S3) | `minio/minio` | 9000 | No |

`integrity-attestation-service` (8012, ADR-021) no forma parte de este
despliegue: es infraestructura institucional aparte y no tiene Dockerfile.
Ver [`pilot/attestation-deploy-checklist.md`](pilot/attestation-deploy-checklist.md).

## 3. Build

Para cada servicio, en EasyPanel (App con Dockerfile):

- **Contexto de build**: la raíz del repo (`/`).
- **Dockerfile**: la ruta de la tabla de §2.
- **Puerto**: el de la tabla. Cada `ENTRYPOINT` fija el puerto; no hay
  variable `SERVICE_PORT` que lo cambie en el contenedor.

Cada imagen Python instala solo su paquete y los paquetes del workspace de los
que depende (`uv sync --package <paquete> --no-dev --frozen`, con las versiones
de `uv.lock`), y la imagen final lleva solo `/app/.venv`, `packages/` (los tres
paquetes Python compartidos) y `apps/<servicio>`. La etapa de build sigue
necesitando el repo entero como contexto: no cambia nada en EasyPanel. Dos
servicios llevan algo más, declarado en su Dockerfile: el `governance-service`
copia `ai-native-prompts/` (los prompts viajan en su imagen) y el
`analytics-service` copia el código de `academic-service`, `classifier-service`
y `ctr-service`, cuyos modelos y pipeline importa. El `ai-gateway` instala
además el extra `gemini`. Las imágenes ya no traen `scripts/`, `uv.lock` ni el
código de los otros servicios: un script del repo no se puede correr adentro de
un contenedor de servicio. Si un servicio empieza a importar un paquete nuevo,
hay que declararlo en su `pyproject.toml` (antes podía funcionar por la
dependencia de otro servicio). En el CI, `scripts/check-dockerfiles-paquete.py`
falla si un Dockerfile vuelve a instalar todo el workspace o a copiar el repo
entero.

### Arranque y migraciones

| Servicio | Qué hace el entrypoint |
|---|---|
| `academic-service`, `classifier-service`, `content-service` | `alembic upgrade head` y después uvicorn. **Si alembic falla, arranca igual** (`|| echo WARN`). Verificar `alembic_version` después de cada deploy con migraciones. |
| `evaluation-service` | `alembic upgrade head && uvicorn`: si alembic falla, el contenedor no arranca. |
| `ctr-service` | `docker-entrypoint.sh`: espera Postgres (TCP) y Redis (PING real), corre alembic y falla duro si no migra; después arranca según `CTR_MODE` (§5.4). |
| Resto | Solo uvicorn. No tienen migraciones propias (el `ai-gateway` usa tablas de `academic_main`). |

Los cinco que migran lo hacen con la credencial de su `*_MIGRATION_DB_URL`, no
con la del servicio (§5.9).

### Frontends

`infrastructure/frontends.Dockerfile` construye `web-admin`, `web-teacher`,
`web-student` y `web-landing` y los sirve con nginx:

| Ruta | App |
|---|---|
| `/` | web-student |
| `/teacher/` | web-teacher |
| `/admin/` | web-admin |
| `/landing/` | web-landing |
| `/api/` | proxy al api-gateway por la red interna |

Variables de Vite: se cargan como **Build Args**, no como variables de runtime
(Vite las incrusta al compilar). El Dockerfile declara estas:

| Build Arg | Para qué |
|---|---|
| `VITE_API_URL` | Base de la API. Vacía: los frontends llaman `/api/*` relativo y nginx lo proxea al gateway (recomendado). Con valor: el navegador llama directo a esa URL, y el gateway necesita dominio público y `CORS_ORIGINS`. |
| `VITE_CLERK_PUBLISHABLE_KEY` | Clave pública de Clerk; debe empezar con `pk_` (si empieza con otra cosa, p. ej. una secret key `sk_`, el build falla a propósito: `scripts/check-clerk-key.sh`). Con `pk_test_` el build avisa que es una instancia de desarrollo. Sin ella los frontends arrancan sin pantalla de login. |
| `VITE_SENTRY_DSN`, `VITE_SENTRY_ENVIRONMENT`, `VITE_SENTRY_RELEASE` | Sentry de los frontends (opcional; sin DSN no se envía nada). Sin `VITE_SENTRY_RELEASE` se usa el commit del build (`GIT_SHA`). |
| `SENTRY_AUTH_TOKEN`, `SENTRY_ORG`, `SENTRY_PROJECT` | Subida de sourcemaps. Si se cargan y la subida falla, falla el build. Los `.map` se borran de la imagen igual. |
| `FRONTEND_CACHEBUST` | Cambiar su valor fuerza a recompilar si EasyPanel sirve un bundle viejo por caché de build. |

Dos Build Args más, opcionales:

- `VITE_INSTRUMENTOS_HABILITADOS` (web-student): solo `true` muestra los
  cuestionarios de investigación (ADR-053); vacía o ausente, quedan ocultos.
- `VITE_STUDENT_APP_URL` (web-teacher): URL pública del web-student, para el
  link a los instrumentos que copia el docente. Vacía o ausente, el bundle usa
  el origen del propio web-teacher, que solo sirve si el web-student se sirve
  en el mismo dominio.

Dos detalles del nginx de la imagen:

- El upstream del bloque `/api/` es el nombre interno del servicio
  api-gateway en EasyPanel, escrito fijo en `infrastructure/nginx-frontends.conf`.
  Si se renombra el servicio, hay que editar ese archivo y reconstruir.
- La imagen espera un archivo montado en runtime que no está en el repo.
  Revisar los comentarios de `infrastructure/frontends.Dockerfile` antes de
  crear el servicio: sin ese montaje nginx no arranca.

### Política de contenido (`CSP_MODO`)

La política dice desde dónde puede cargar cosas el navegador. Sus reglas se
arman en el build; el modo es una **variable de runtime** de `frontends`:

| `CSP_MODO` | Qué hace |
|---|---|
| `reporte` (o vacía) | El navegador avisa y no bloquea nada. |
| `bloqueo` | Bloquea lo que la política no admite, y también avisa. |

Con otro valor queda en `reporte` y el log del arranque lo dice con `[ERROR]`.

**Antes de activar**: dos semanas de avisos en Sentry sin falsos positivos,
contadas desde que se despliega la versión con `CSP_MODO`: los anteriores
incluyen avisos falsos de los propios recuadros
(los avisos llegan si el gateway tiene `CSP_AVISOS_SENTRY_DSN`, §5.3). Estos
son esperados y no frenan la activación, pero con `bloqueo` dejan de verse:

- `img-src`: una imagen de otro sitio en un enunciado.
- `frame-src`: un enlace externo dentro de la bienvenida o de la introducción
  de una unidad, que hoy se abre dentro del recuadro.

Cualquier otro aviso sobre algo que usa la plataforma se corrige primero en
`scripts/generar-csp.sh`.

**Activar**: cargar `CSP_MODO=bloqueo` en `frontends` y volver a desplegarlo. La
imagen no necesita cambios, pero el contenedor se tiene que crear de nuevo: un
`docker restart` conserva el valor anterior. El log tiene que decir
`politica de contenido en modo bloqueo`,
y la respuesta de `/` traer `Content-Security-Policy` sin `-Report-Only`.

**Comprobar**, como alumno y como docente: iniciar sesión, abrir la bienvenida
de un curso, probar un ejercicio de Python y uno de PSeInt, y descargar un
archivo.

**Volver**: `CSP_MODO=reporte`, volver a desplegar y confirmar en el log que dice
`en modo reporte`.

nginx manda además `Strict-Transport-Security` por 30 días, sin subdominios. El
navegador lo recuerda ese tiempo: mientras tanto el sitio solo abre por HTTPS.

## 4. Dominios y red

- Publicar `frontends` (puerto 80, HTTPS en EasyPanel). Es la única entrada
  necesaria si `VITE_API_URL` queda vacía.
- Publicar `api-gateway` (puerto 8000) solo si los frontends se construyen con
  `VITE_API_URL`. En ese caso, `CORS_ORIGINS` del gateway tiene que incluir el
  origen HTTPS del frontend.
- Ningún otro servicio necesita dominio. Se hablan por la red interna con
  `http://<nombre-interno>:<puerto>`.
- El `execution-runner` no debe ser alcanzable fuera de la red interna: es el
  único contenedor con el socket de Docker montado (ADR-060, D3).

No usar un nginx adicional delante: el proxy y el TLS los pone EasyPanel.

## 5. Variables por servicio

Nombres en mayúsculas, exactamente como figuran acá; los leen
`pydantic-settings` desde el entorno (o desde `.env` en el directorio de
trabajo). Las variables que un servicio no declara se ignoran sin aviso.

### 5.1 Comunes a todos los servicios Python

| Variable | Nota |
|---|---|
| `ENVIRONMENT` | `production` en prod. Varios controles dependen de esto (el runner falla cerrado, el content-service rechaza embeddings falsos, el attestation rechaza la clave de dev). |
| `LOG_LEVEL`, `LOG_FORMAT` | `info` / `json`. |
| `SENTRY_DSN` | Opcional. |
| `SERVICE_VERSION` | No cargarla: la imagen ya la trae con el commit desplegado y Sentry la muestra como `release`. Sale del build arg `GIT_SHA`, que EasyPanel pasa solo al construir desde GitHub. Una variable cargada a mano la pisa y queda vieja en el siguiente deploy. Fuera de EasyPanel: `docker build --build-arg GIT_SHA=$(git rev-parse HEAD) ...`. |
| `OTEL_ENDPOINT` | Las métricas y trazas salen por OTLP push. Sin collector desplegado no hay métricas en prod: se trabaja con logs y Sentry. |
| `CORS_ORIGINS` | En el api-gateway es una cadena CSV. En los demás servicios es una lista y se carga como JSON (`["https://..."]`); como el navegador solo habla con el gateway, en los servicios internos puede quedar vacía. |

**Procesos por servicio.** `academic-service` y `api-gateway` corren con 2
procesos de uvicorn (`WEB_CONCURRENCY`, definida en su Dockerfile; se puede
cambiar en el panel). Cada proceso de `academic-service` puede abrir hasta 8
conexiones a Postgres: revisar `max_connections` antes de subirla. Con 2 o más,
el `api-gateway` cuenta el cupo por usuario en Redis y, con
`DOCENTE_POR_MEMBRESIA` prendida, un docente recién vinculado puede tardar
hasta `DOCENTE_MEMBRESIA_CACHE_TTL` segundos en ver su rol.

**Validación de arranque.** Con `ENVIRONMENT` distinto de `development`, `dev`,
`test` o `testing` (también vacía o sin cargar), estos servicios no arrancan si
falta algo, y el log nombra las variables sin mostrar valores:

| Servicio | Qué exige |
|---|---|
| academic-service | `ACADEMIC_DB_URL` propia |
| analytics-service | `ACADEMIC_DB_URL`, `CTR_STORE_URL`, `CLASSIFIER_DB_URL`; `EXPORT_WORKER_SALT` propia de 16 caracteres o más; `ENFORCE_COMISION_ACCESS` encendida |
| classifier-service | `CLASSIFIER_DB_URL` propia y `ACADEMIC_DB_URL` |
| content-service | `CONTENT_DB_URL` propia; `ACADEMIC_SERVICE_URL`; `S3_ACCESS_KEY` y `S3_SECRET_KEY` que no sean las de fábrica de MinIO (salvo `STORAGE=mock`) |
| evaluation-service | Con `CORRECCION_MOTOR` distinto de `nativa` (Active-IA guarda PDF): `S3_ACCESS_KEY` y `S3_SECRET_KEY` que no sean las de fábrica de MinIO (salvo `STORAGE=mock`). Con `nativa`, el de producción, no las exige al arrancar |

`ctr-service`, `evaluation-service`, `tutor-service`, `governance-service` e
`integrity-attestation-service` también asumen producción sin `ENVIRONMENT`: con
`GATEWAY_SHARED_SECRET` cargado exigen la firma del gateway o el token entre
servicios (§5.2). Además, fuera de desarrollo el evaluation-service no arranca con
`ACTIVEIA_MOCK_ESCRITURA=true` y el attestation no arranca con la clave de dev.
Antes de desplegarlos, comprobar que `INTERNAL_SERVICE_TOKEN` (o los tokens por
emisor) esté cargado en quienes los llaman.

Cargar lo que falte **antes** de desplegar. Tests: `tests/unit/test_arranque_seguro.py` de cada servicio.

### 5.2 Firma del gateway y token entre servicios

El api-gateway es el único punto que valida identidad e inyecta `X-Tenant-Id`,
`X-User-Id` y `X-User-Roles`. Hay dos mecanismos opcionales de defensa en
profundidad para que un servicio interno pueda verificar de dónde vienen esos
headers:

| Variable | Dónde existe | Qué hace |
|---|---|---|
| `GATEWAY_SHARED_SECRET` | api-gateway y todos los servicios internos (academic, ai-gateway, analytics, classifier, content, ctr, evaluation, execution, governance, integrity-attestation, tutor) | El gateway firma con HMAC los headers de identidad si está seteada. Mismo valor en todos. |
| `REQUIRE_GATEWAY_SIGNATURE` | todos los servicios internos de la fila anterior (no el gateway) | Sin declarar es automático (ANV5-AUTH-003): el servicio exige la firma del gateway o un `X-Internal-Service-Token` válido (si no, 401) cuando tiene `GATEWAY_SHARED_SECRET` y `ENVIRONMENT` no es de desarrollo. Declarada manda ella: `true` exige siempre; `false` no exige nunca y es la vía de escape. |
| `GATEWAY_SIGNATURE_STRICT_STARTUP` | los mismos servicios | Default `false`: fuera de desarrollo, un servicio sin `GATEWAY_SHARED_SECRET` arranca con un WARNING (no puede comprobar la procedencia de los pedidos). Con `true` no arranca. |
| `GATEWAY_SIGNATURE_ACCEPT_LEGACY` | todos los servicios internos de la fila anterior (no el gateway) | Default `true`. Transición de la firma del gateway a la versión 2, que cubre el email (ANV5-AUTH-002). Gateway y servicios se despliegan en cualquier orden; con todo desplegado se pasa a `false`. Detalle en `docs/servicios/api-gateway.md`. |
| `GATEWAY_EMIT_LEGACY_SIGNATURE` | api-gateway | Default `true`: además de la firma versión 2 manda la vieja. Se pasa a `false` al final, después de apagar `GATEWAY_SIGNATURE_ACCEPT_LEGACY` en los servicios. |
| `EMAIL_VERIFIED_REQUIRED`, `JWT_EMAIL_VERIFIED_CLAIM` | api-gateway | Default `false` y `email_verified`. Con `true`, un token sin email verificado recibe 401. Prender después de agregar el claim al session token de Clerk: [`runbooks/activar-email-verificado-y-firma-v2.md`](runbooks/activar-email-verificado-y-firma-v2.md). |
| `INTERNAL_SERVICE_TOKEN` | todos los servicios internos de la primera fila (no el gateway) | Token de service-account para llamadas directas entre servicios que no pasan por el gateway: cada servicio lo manda en esas llamadas y lo acepta en lugar de la firma. Mismo valor en todos. |

Tokens por servicio emisor (ANV5-AUTH-003). Son opcionales: sin ellos todo se
compara contra `INTERNAL_SERVICE_TOKEN`, como antes. Cada valor es distinto
(`openssl rand -base64 32`) y va en el emisor y en los servicios que ese emisor
llama:

| Variable | Emisor (la manda) | Receptores (la comprueban) |
|---|---|---|
| `INTERNAL_SERVICE_TOKEN_ACADEMIC` | academic-service | ai-gateway, classifier-service, content-service, governance-service |
| `INTERNAL_SERVICE_TOKEN_CLASSIFIER` | classifier-service | ai-gateway, ctr-service, classifier-service |
| `INTERNAL_SERVICE_TOKEN_CONTENT` | content-service | academic-service |
| `INTERNAL_SERVICE_TOKEN_EVALUATION` | evaluation-service | ai-gateway, execution-service, governance-service |
| `INTERNAL_SERVICE_TOKEN_EXECUTION` | execution-service | academic-service, tutor-service |
| `INTERNAL_SERVICE_TOKEN_TUTOR` | tutor-service | academic-service, ai-gateway, content-service, ctr-service, evaluation-service, governance-service |
| `INTERNAL_TOKEN_SOLO_POR_SERVICIO` | | Todos los servicios internos. Default `false`. Con `true` el servicio deja de aceptar `INTERNAL_SERVICE_TOKEN`: solo entran los emisores con token propio. |

Cada variable se carga **primero en los receptores y después en el emisor**.
Al revés, el emisor manda un token que los receptores no conocen y sus
llamadas dan 401.

Orden de activación:

1. Con `DEV_TRUST_HEADERS=false` en el gateway (en ese camino el gateway no firma).
2. Cargar `GATEWAY_SHARED_SECRET` en el gateway y en los servicios, y el mismo
   `INTERNAL_SERVICE_TOKEN` en todos los servicios internos. Redeployar. Desde
   ANV5-AUTH-003, con el secreto cargado y fuera de desarrollo la firma se
   exige sola: no hace falta prender `REQUIRE_GATEWAY_SIGNATURE`.
3. Tokens por servicio, de a un emisor; después
   `INTERNAL_TOKEN_SOLO_POR_SERVICIO=true`; al final
   `GATEWAY_SIGNATURE_STRICT_STARTUP=true`.

El plan completo, con las comprobaciones previas y la vuelta atrás, está en
[`servicios/api-gateway.md`](servicios/api-gateway.md#identidad-entre-servicios-anv5-auth-003).

**Antes de desplegar el cambio de ANV5-AUTH-003:** un servicio que ya tiene
`GATEWAY_SHARED_SECRET` y no tiene `REQUIRE_GATEWAY_SIGNATURE` declarada pasa a
exigir la firma. Si el secreto no es el del gateway, o al servicio o a quienes
lo llaman directo (ver [`MAPA-DEPLOY.md`](MAPA-DEPLOY.md)) les falta
`INTERNAL_SERVICE_TOKEN`, ese servicio responde 401. Comprobarlo antes, o
declarar `REQUIRE_GATEWAY_SIGNATURE=false` en ese servicio hasta confirmarlo.

`INTERNAL_SERVICE_TOKEN` tiene además un uso que no depende del flag: el
`execution-service` lo manda al `tutor-service` al reportar `tests_ejecutados`,
y el tutor solo acepta resultados de casos ocultos de un emisor interno
verificado. Si no coincide entre los dos, esos eventos se pierden (falla
soft, el execution-service lo loguea al arrancar y lo cuenta en
`execution_ctr_emissions_failed_total`).

### 5.3 Tabla por servicio

Las URL de servicios internos tienen default `http://127.0.0.1:<puerto>`, que
dentro de un contenedor apunta a sí mismo: el servicio arranca, responde
`/health` y falla recién en la primera llamada. **Todas las URL de esta tabla
hay que cargarlas** con el nombre interno de EasyPanel.

| Servicio | Variables (además de las comunes y las de §5.2) |
|---|---|
| api-gateway | `ACADEMIC_SERVICE_URL`, `EVALUATION_SERVICE_URL`, `ANALYTICS_SERVICE_URL`, `TUTOR_SERVICE_URL`, `CTR_SERVICE_URL`, `CLASSIFIER_SERVICE_URL`, `CONTENT_SERVICE_URL`, `GOVERNANCE_SERVICE_URL`, `AI_GATEWAY_URL`, `EXECUTION_SERVICE_URL`; `RATE_LIMIT_REDIS_URL`, `RATE_LIMIT_ENABLED`, `RATE_LIMIT_DEFAULT`; `CSP_AVISOS_SENTRY_DSN` (el mismo valor que el Build Arg `VITE_SENTRY_DSN` de `frontends`; sin ella los avisos de la política de contenido no llegan a Sentry), `CSP_AVISOS_MAX_POR_MINUTO`; `AUTH_PROVIDER` (`clerk`), `JWT_ISSUER`, `JWT_JWKS_URI`, `JWT_AUDIENCE`, `JWT_JWKS_CACHE_TTL`; `CLERK_BASE_ROLES`, `CLERK_ADMIN_EMAILS`; `DEMO_TENANT_ID` (con Clerk es el tenant que se asigna a todo usuario); `DEV_TRUST_HEADERS` (default `false`); `ENABLE_DOCS` (default `false`); `PROXY_CLIENT_TIMEOUT_SECONDS`, `PROXY_LONG_RUNNING_TIMEOUT_SECONDS`, `PROXY_MAX_CONNECTIONS`, `PROXY_MAX_KEEPALIVE_CONNECTIONS` |
| academic-service | `ACADEMIC_DB_URL`, `ACADEMIC_MIGRATION_DB_URL` (§5.9); `GOVERNANCE_SERVICE_URL`, `AI_GATEWAY_URL`, `CONTENT_SERVICE_URL`, `CLASSIFIER_SERVICE_URL`; `RATE_LIMIT_REDIS_URL` (límite de intentos de código de invitación); opcionales: `TP_GENERATOR_*`, `EJERCICIO_GENERATOR_*`, `AI_GENERATION_MAX_CONCURRENCY`, `INVITE_JOIN_*` |
| evaluation-service | `ACADEMIC_DB_URL`, `ACADEMIC_MIGRATION_DB_URL` (§5.9); `CTR_SERVICE_URL`, `ACADEMIC_SERVICE_URL`, `EXECUTION_SERVICE_URL`, `AI_GATEWAY_URL`, `GOVERNANCE_SERVICE_URL`; `CORRECCION_MOTOR`, `CORRECCION_MODEL`; `ACTIVEIA_ENABLED`, `ACTIVEIA_MASTER_KEY`, `ACTIVEIA_URL`, `ACTIVEIA_SYNC_RUBRICAS_ENABLED`, `ACTIVEIA_CUOTA_DIARIA_POR_DOCENTE`, `ACTIVEIA_RECONCILIADOR_INTERVALO_S`; storage de PDF de devoluciones: `STORAGE`, `S3_ENDPOINT`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_BUCKET_CORRECCIONES` |
| analytics-service | `ACADEMIC_DB_URL`, `CTR_STORE_URL`, `CLASSIFIER_DB_URL` (sin las dos últimas el export cae a un origen de datos vacío); `ENFORCE_COMISION_ACCESS` (default `true`); `EXPORT_WORKER_SALT` (salt real de anonimización del export, §5.6) |
| tutor-service | `REDIS_URL`; `GOVERNANCE_SERVICE_URL`, `CONTENT_SERVICE_URL`, `AI_GATEWAY_URL`, `CTR_SERVICE_URL`, `ACADEMIC_SERVICE_URL`, `EVALUATION_SERVICE_URL`; `DEFAULT_PROMPT_NAME`, `DEFAULT_PROMPT_VERSION`, `DEFAULT_MODEL`, `OPUS_MODEL`; `RAG_ENABLED`; `MESSAGE_RATE_LIMIT_PER_MINUTE`; `EPISODE_IDLE_TIMEOUT_SECONDS`, `ABANDONMENT_CHECK_INTERVAL_SECONDS`, `ENABLE_ABANDONMENT_WORKER`; `ENABLE_DISTRACTION_WORKER`, `DISTRACTION_THRESHOLD_SECONDS`, `DISTRACTION_CHECK_INTERVAL_SECONDS`; `SOCRATIC_COMPLIANCE_ENABLED` (debe quedar `false`, ADR-044); `FEATURE_FLAGS_PATH`, `FEATURE_FLAGS_RELOAD_SECONDS` |
| ctr-service | `CTR_DB_URL` (ver §5.8), `CTR_MIGRATION_DB_URL` (§5.9); `REDIS_URL`; `ACADEMIC_DB_URL` (obligatoria, §5.5); `ENFORCE_COMISION_ACCESS`; `NUM_PARTITIONS` (no cambiar: 8); `CTR_MODE` (§5.4) |
| ctr-worker-N | `CTR_DB_URL`, `CTR_MIGRATION_DB_URL` (§5.9), `REDIS_URL`, `CTR_MODE=worker`, `CTR_WORKER_PARTITION` (0 a 7) |
| classifier-service | `CLASSIFIER_DB_URL`, `CLASSIFIER_MIGRATION_DB_URL` (§5.9), `REDIS_URL`, `ACADEMIC_DB_URL` (obligatoria, §5.5); `CTR_SERVICE_URL`, `AI_GATEWAY_URL`; `EJE_FINO_LLM_ENABLED`, `EJE_FINO_MODEL`, `EJE_FINO_MAX_TOKENS`, `EJE_FINO_JUEZ_VERSION`, `EJE_FINO_JUEZ_V3_PROMPT`; `LEXICAL_ANOTACION_OVERRIDE_ENABLED` y `GUARDRAIL_MODIFIER_ENABLED` (deben quedar `false`); `BARRIDO_HABILITADO`, `BARRIDO_TENANT_IDS`, `BARRIDO_INTERVALO_SEGUNDOS`, `BARRIDO_PENDIENTE_MAX_DIAS`, `BARRIDO_LOTE_MAXIMO`, `BARRIDO_REVISAR_CADA_SEGUNDOS` |
| content-service | `CONTENT_DB_URL`, `CONTENT_MIGRATION_DB_URL` (§5.9); `ACADEMIC_SERVICE_URL`; `EMBEDDER` (`gemini` en prod) y `GEMINI_API_KEY`; `RERANKER`; `STORAGE`, `S3_ENDPOINT`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_BUCKET_MATERIALS` |
| governance-service | `PROMPTS_REPO_PATH` (los prompts viajan en la imagen: `/app/ai-native-prompts`) |
| ai-gateway | `REDIS_URL`, `ACADEMIC_DB_URL` (tabla `byok_keys`); `LLM_PROVIDER`; `OPENROUTER_API_KEY`, `OPENROUTER_PROVIDER_PREFS`, `OPENROUTER_BASE_URL`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `GEMINI_API_KEY`, `MISTRAL_API_KEY` (solo las del proveedor en uso); `LLM_STREAM_MAX_ATTEMPTS`, `LLM_FALLBACK_MODEL`; `DEFAULT_MONTHLY_BUDGET_USD`; `BYOK_ENABLED`, `BYOK_MASTER_KEY` |
| execution-service | `RUNNER_URL`, `RUNNER_TOKEN`; `REDIS_URL` (cuotas); `ACADEMIC_SERVICE_URL`, `TUTOR_SERVICE_URL`; `EXECUTION_ENABLED` (default `false`), `EXECUTION_ENABLED_COMISIONES` (CSV de ids; vacía = todas); `EXECUTION_QUOTA_MAX_PER_WINDOW`, `EXECUTION_QUOTA_WINDOW_SECONDS`, `EXECUTION_QUOTA_CORRECCION_MAX_PER_WINDOW`; límites `EXECUTION_CPU_TIME_LIMIT_SECONDS`, `EXECUTION_WALL_TIME_LIMIT_SECONDS`, `EXECUTION_MEMORY_LIMIT_KB`, `EXECUTION_MAX_CONCURRENT_RUNS`, `EXECUTION_MAX_PROCESSES`, `EXECUTION_MAX_OUTPUT_BYTES`, `EXECUTION_CPU_SHARES` |
| execution-runner | `RUNNER_TOKEN` (el mismo que el execution-service, 32 caracteres o más); `JAVA_IMAGE`, `PYTHON_IMAGE` (por digest, obligatorias); `PSEINT_IMAGE` (opcional, por digest); `ENVIRONMENT=production`; socket `/var/run/docker.sock` montado |

Las variables `*_ENABLED` de features en sombra (`SOCRATIC_COMPLIANCE_ENABLED`,
`LEXICAL_ANOTACION_OVERRIDE_ENABLED`, `GUARDRAIL_MODIFIER_ENABLED`) existen
para pruebas; prenderlas cambia el comportamiento que la tesis declara y exige
el ADR correspondiente.

### 5.4 CTR: modo HTTP y workers

El `ctr-service` tiene tres modos según `CTR_MODE`:

| `CTR_MODE` | Qué corre |
|---|---|
| `server` (default) | HTTP en :8007 más los 8 workers de partición en el mismo contenedor, cada uno bajo un supervisor que lo relanza si muere. |
| `http` | Solo HTTP, sin workers. |
| `worker` | Un solo worker de la partición `CTR_WORKER_PARTITION`. |

Dos despliegues válidos:

1. Un `ctr-service` en `server`, con una sola réplica.
2. Un `ctr-service` en `http` y ocho servicios `ctr-worker-0..7`, uno por
   partición, cada uno con una sola réplica (es lo que describe el compose).

Nunca los dos a la vez: dos procesos sobre la misma partición rompen el
single-writer (ADR-010) y terminan en episodios con `integrity_compromised`.
Con `server`, un worker que se cae se relanza solo; con contenedores
separados, el relanzamiento depende de la política de reinicio de EasyPanel.

### 5.5 `ACADEMIC_DB_URL` en ctr-service y classifier-service

Con Clerk toda cuenta trae `estudiante,docente`, así que lo que separa a un
docente de un alumno es la membresía en `usuarios_comision`, que vive en
`academic_main`. Sin `ACADEMIC_DB_URL`, los dos servicios **fallan cerrado**:
responden 503 a todo el que no sea `superadmin`/`docente_admin`/service-account
ni dueño del episodio. `ENFORCE_COMISION_ACCESS=false` apaga el chequeo y es
solo para desarrollo.

### 5.6 Secretos que se generan

| Secreto | Servicio | Generar con | Si se pierde |
|---|---|---|---|
| `BYOK_MASTER_KEY` | ai-gateway | `openssl rand -base64 32` | Las claves BYOK guardadas quedan inservibles; hay que rotarlas todas (ADR-038). |
| `ACTIVEIA_MASTER_KEY` | evaluation-service | `openssl rand -base64 32` | Cada docente vuelve a conectar su cuenta de Active-IA. Distinta de `BYOK_MASTER_KEY` a propósito. |
| `RUNNER_TOKEN` | execution-service y runner | `openssl rand -base64 32` | Se genera otro y se carga en los dos. |
| `INTERNAL_SERVICE_TOKEN`, `GATEWAY_SHARED_SECRET` | ver §5.2 | `openssl rand -base64 32` | Se genera otro y se carga en todos. |
| `EXPORT_WORKER_SALT` | analytics-service | `openssl rand -hex 32` | Los exports nuevos dejan de ser cruzables con los viejos. Guardarlo en el gestor del grupo de investigación. |

Ninguno va en disco, en logs ni en el repo.

### 5.7 Notas por servicio

- **content-service**: no tiene `sentence-transformers` en sus dependencias.
  Con `ENVIRONMENT=production`, si `EMBEDDER` no es `gemini` el servicio se
  niega a indexar o consultar con embeddings falsos (error al resolver el
  embedder). Los embeddings van directo a la API de Gemini con
  `GEMINI_API_KEY`, no por el ai-gateway.
- **ai-gateway**: el presupuesto es mensual por tenant y feature, en Redis
  (`aigw:budget:{tenant}:{feature}:{YYYY-MM}`), con techo
  `DEFAULT_MONTHLY_BUDGET_USD`. Al superarlo responde 429. No hay endpoint para
  cambiarlo: se sube la variable y se reinicia.
- **classifier-service, juez del eje fino**: `EJE_FINO_JUEZ_VERSION` elige
  `v1` (default), `v2` o `v3`; `EJE_FINO_JUEZ_V3_PROMPT` elige el prompt del v3
  (`mtac_v2_juez_v3.1.0` por default). Ninguna entra al
  `classifier_config_hash`: cambiarlas no obliga a reclasificar, y cada
  veredicto guarda `prompt_version` y `juez_version`. Si los veredictos salen
  `error_parseo` con razón de respuesta truncada, subir `EJE_FINO_MAX_TOKENS`
  (default 6000).
- **classifier-service, barrido (HU-051)**: `BARRIDO_TENANT_IDS` es una lista
  JSON de UUID (`'["<uuid-del-tenant>"]'`). Con RLS forzado no se pueden listar
  tenants desde la base; sin la variable, un tenant entra al barrido recién con
  su primer `POST /classify_episode` después de cada reinicio. Tiene que estar
  cargada: el cierre se clasifica en segundo plano y, si el servicio se
  reinicia a mitad, el barrido es el que retoma los pendientes.
- **governance-service**: si el prompt pedido no existe en `PROMPTS_REPO_PATH`,
  el tutor devuelve 500 al abrir un episodio. Los prompts vigentes están en
  `ai-native-prompts/` (los de `infrastructure/prompts/` son una copia vieja
  que solo tiene el tutor v1.0.0).

### 5.8 Diferencias del compose de referencia con el código

`infrastructure/docker-compose.prod.yml` pasa `CTR_DB_URL` al ctr-service y a
los `ctr-worker-*` (la aplicación y `alembic/env.py` solo leen esa; el
entrypoint acepta también `CTR_STORE_URL` para esperar a Postgres) y `STORAGE`
y `S3_*` (con esquema, `http://minio:9000`) al content-service y al
evaluation-service, con las credenciales de MinIO. En EasyPanel se cargan con
esos mismos nombres. Cada servicio usa su propio usuario de MinIO:
`MINIO_EVALUATION_ACCESS_KEY` / `MINIO_EVALUATION_SECRET_KEY` (evaluation-service) y
`MINIO_CONTENT_ACCESS_KEY` / `MINIO_CONTENT_SECRET_KEY` (content-service). Las cuatro
son obligatorias: el compose no arranca sin ellas y ningún servicio usa las
credenciales de administrador de MinIO.

**Antes de desplegar esos dos servicios, en este orden.** Si falta el bucket, o el
usuario no puede crearlo, el servicio arranca sano y los archivos no se guardan:
solo queda `storage_bucket_no_disponible` en el log.

1. Crear los buckets `materials` y `correcciones`.
2. Crear cada usuario y darle una política limitada a su bucket.
3. Cargar las variables (en EasyPanel, como `S3_ACCESS_KEY` / `S3_SECRET_KEY` de cada
   servicio). Los valores de ejemplo (`CAMBIAR`) se rechazan.
4. Desplegar.

Pasos 1 y 2 con `mc`, con las cuatro `MINIO_*` y las `MINIO_ROOT_*` exportadas y
`MINIO_URL` apuntando a MinIO:

```bash
mc alias set plataforma "$MINIO_URL" "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD"
crear() { # <bucket> <usuario> <clave>
  mc mb --ignore-existing "plataforma/$1"
  cat > "politica-$1.json" <<EOF
{"Version":"2012-10-17","Statement":[
 {"Effect":"Allow","Action":["s3:ListBucket","s3:GetBucketLocation"],"Resource":["arn:aws:s3:::$1"]},
 {"Effect":"Allow","Action":["s3:GetObject","s3:PutObject","s3:DeleteObject"],"Resource":["arn:aws:s3:::$1/*"]}]}
EOF
  mc admin policy create plataforma "solo-$1" "politica-$1.json"
  mc admin user add plataforma "$2" "$3"
  mc admin policy attach plataforma "solo-$1" --user "$2"
}
crear materials "$MINIO_CONTENT_ACCESS_KEY" "$MINIO_CONTENT_SECRET_KEY"
crear correcciones "$MINIO_EVALUATION_ACCESS_KEY" "$MINIO_EVALUATION_SECRET_KEY"
```

Lo que todavía no coincide con lo que leen los servicios:

| En el compose | Lo que lee el código |
|---|---|
| `AI_GATEWAY_URL` en `content-service` | No la declara (no llama al ai-gateway). |
| `PROMPTS_REPO_PATH` en `tutor-service` y volumen `./prompts` | El tutor no la lee; el governance sí, y `infrastructure/prompts` está desactualizado (§5.7). |
| Falta `EXECUTION_SERVICE_URL` en el api-gateway y el bloque de ejecución completo | Ver §6. |

### 5.9 Base de datos: un rol por servicio

Cada servicio entra a Postgres con su propio rol `svc_*`, que no es
superusuario, no es dueño de ninguna tabla y no tiene `BYPASSRLS`
(ANV5-DB-001). Las URLs de base llevan ese usuario y su contraseña; la base y
el host no cambian. El compose de referencia las arma con `SVC_*_DB_PASSWORD`.

| Servicio | Variable | Usuario en la URL | Base | Contraseña (compose) |
|---|---|---|---|---|
| academic-service | `ACADEMIC_DB_URL` | `svc_academic` | `academic_main` | `SVC_ACADEMIC_DB_PASSWORD` |
| evaluation-service | `ACADEMIC_DB_URL` | `svc_evaluation` | `academic_main` | `SVC_EVALUATION_DB_PASSWORD` |
| analytics-service | `ACADEMIC_DB_URL` | `svc_analytics` | `academic_main` | `SVC_ANALYTICS_DB_PASSWORD` |
| analytics-service | `CTR_STORE_URL` | `svc_analytics` | `ctr_store` | `SVC_ANALYTICS_DB_PASSWORD` |
| analytics-service | `CLASSIFIER_DB_URL` | `svc_analytics` | `classifier_db` | `SVC_ANALYTICS_DB_PASSWORD` |
| ctr-service y ctr-worker-N | `CTR_DB_URL` | `svc_ctr` | `ctr_store` | `SVC_CTR_DB_PASSWORD` |
| ctr-service | `ACADEMIC_DB_URL` | `svc_ctr` | `academic_main` | `SVC_CTR_DB_PASSWORD` |
| classifier-service | `CLASSIFIER_DB_URL` | `svc_classifier` | `classifier_db` | `SVC_CLASSIFIER_DB_PASSWORD` |
| classifier-service | `ACADEMIC_DB_URL` | `svc_classifier` | `academic_main` | `SVC_CLASSIFIER_DB_PASSWORD` |
| content-service | `CONTENT_DB_URL` | `svc_content` | `content_db` | `SVC_CONTENT_DB_PASSWORD` |
| ai-gateway | `ACADEMIC_DB_URL` | `svc_aigateway` | `academic_main` | `SVC_AIGATEWAY_DB_PASSWORD` |

Un rol de servicio no puede crear ni alterar tablas. Los servicios que migran
al arrancar lo hacen con otra credencial, la de quien migra (en el compose, el
usuario `postgres` con `POSTGRES_PASSWORD`):

| Variable de migración | Servicios | Base |
|---|---|---|
| `ACADEMIC_MIGRATION_DB_URL` | academic-service, evaluation-service | `academic_main` |
| `CTR_MIGRATION_DB_URL` | ctr-service y ctr-worker-N | `ctr_store` |
| `CLASSIFIER_MIGRATION_DB_URL` | classifier-service | `classifier_db` |
| `CONTENT_MIGRATION_DB_URL` | content-service | `content_db` |

El evaluation-service no tiene una variable propia: su alembic lee
`ACADEMIC_MIGRATION_DB_URL`. Si la variable de migración falta, alembic usa la
URL del servicio y la próxima migración falla por permisos (en academic,
classifier y content el servicio arranca igual con el esquema viejo).
El analytics-service y el ai-gateway no migran y no la llevan.

Los roles no los crea `init-dbs.sql`: se crean a mano con
`infrastructure/postgres/roles-de-servicio.sql`, después de migrar, y se
verifican con `scripts/check-roles-de-servicio.py`. En una instalación nueva,
hasta correr ese SQL los servicios migran pero no logran entrar a la base.
Procedimiento, orden para cambiar un servicio por vez, vuelta atrás y lo que
queda pendiente en producción:
[`docs/runbooks/roles-de-base-por-servicio.md`](runbooks/roles-de-base-por-servicio.md).

Los usuarios por base (`academic_user`, `ctr_user`, `classifier_user`,
`content_user`) siguen existiendo como dueños; ningún servicio entra con ellos.

## 6. Ejecución server-side (ADR-060)

### 6.1 Qué ejecuta y dónde

El `execution-service` ejecuta Java para el alumno y el docente, y Java,
Python y PSeInt para la corrección con IA. Python y PSeInt los ejecuta el
alumno en el navegador (Pyodide y `packages/pseint`); con `episode_id`, el
servidor no los corre y devuelve los casos como `skipped`. El servicio no
monta el socket de Docker: le pide la corrida al `execution-runner`, que solo
acepta `{source_code, stdin, language}` y elige entre comandos fijos.

### 6.2 Variables y controles

- `RUNNER_TOKEN` igual en los dos y de 32 caracteres o más.
- `JAVA_IMAGE` y `PYTHON_IMAGE` por digest completo (`imagen@sha256:<64 hex>`).
  Obtenerlo con `docker inspect --format='{{index .RepoDigests 0}}' <imagen>`.
- Con `ENVIRONMENT` distinto de `development`/`dev`/`test`/`testing`, el
  runner **no arranca** si falta el token, si es corto, o si alguna imagen va
  por tag o con un digest cortado. Si `JAVA_IMAGE` o `PYTHON_IMAGE` están mal,
  se cae la ejecución entera, no solo ese lenguaje.
- `EXECUTION_ENABLED` arranca en `false`: un deploy que no la toque deja la
  ejecución apagada. Para encender: `true` y, si se quiere ir de a una
  comisión, `EXECUTION_ENABLED_COMISIONES`.
- Las cuotas fallan cerradas: sin Redis no se ejecuta.

Orden de deploy cuando cambia el runner: primero cargar las variables del
runner y redeployarlo, verificar que arrancó, y recién después redeployar el
`execution-service`.

Verificación sobre el host del runner (solo lee y reporta):

```bash
JAVA_IMAGE=<valor> PYTHON_IMAGE=<valor> PSEINT_IMAGE=<valor> \
  bash scripts/verificar-despliegue-ejecucion.sh
```

Su paso 0 detecta Docker rootless: en ese caso el runner sobra (ADR-060).

### 6.3 Imagen de PSeInt (opcional, ADR-064)

La construye GitHub, no EasyPanel. `.github/workflows/pseint-sandbox.yml` corre
en cada push a `main` que toque `packages/pseint/**`,
`infrastructure/pseint-sandbox.Dockerfile` o el propio workflow (y a mano con
*Run workflow*), publica `ghcr.io/<dueño>/pseint-sandbox`, le hace una prueba
de humo con las banderas del runner y deja en el resumen del job la línea
`PSEINT_IMAGE=...@sha256:<64 hex>`.

Para activarla:

1. Copiar esa línea entera a `PSEINT_IMAGE` del runner. Si el paquete de GHCR
   es privado, el host necesita credenciales para bajarlo.
2. Redeployar solo el runner. `GET /health/live` devuelve
   `{"status":"alive","lenguajes":[...]}`; sin `pseint` en la lista, la imagen
   no está cargada.
3. Verificar con `scripts/verificar-despliegue-ejecucion.sh`.

Sin `PSEINT_IMAGE` el runner arranca igual (deja `runner_sin_pseint` en el log)
y la corrección de un ejercicio PSeInt sale sin ejecutar (503
`lenguaje_no_disponible`, casos `skipped`). Cada cambio del intérprete publica
otro digest; hasta copiarlo, el servidor corrige con el intérprete anterior
mientras el navegador ya usa el nuevo.

## 7. Corrección con IA

`CORRECCION_MOTOR` elige el motor:

- `nativa`: corrige contra la rúbrica del ejercicio pasando por el ai-gateway,
  con el prompt `correccion/<versión>` que sirve el governance-service.
- `activeia` (default del código): usa el servicio externo Active-IA, y solo
  funciona con `ACTIVEIA_ENABLED=true` y `ACTIVEIA_MASTER_KEY` cargada.

Un valor que no sea exactamente `nativa` cae a `activeia`. Con `activeia` y
`ACTIVEIA_ENABLED=false`, los endpoints de corrección responden 503: es el
interruptor de apagado de los dos motores.

El reconciliador que cierra correcciones colgadas en `running` solo arranca con
`ACTIVEIA_ENABLED=true`. Con el motor `nativa` y Active-IA apagado, las filas
colgadas por un reinicio hay que cerrarlas a mano (runbook del piloto, I12).

## 8. Orden de deploy y reglas

- No redeployar en caliente con alumnos activos `ctr-service` (y workers),
  `tutor-service` ni `evaluation-service`: las correcciones corren en
  `BackgroundTasks` del proceso y un reinicio las deja en `running`.
- De a un servicio por vez.
- Cuando un cambio trae migraciones, verificar `SELECT version_num FROM
  alembic_version` en la base correspondiente después del deploy (en
  academic, classifier y content el entrypoint sigue aunque alembic falle).
- Variables antes que código: si una versión nueva exige una variable (por
  ejemplo `ACADEMIC_DB_URL` en ctr/classifier, o una imagen en el runner),
  cargarla antes de redeployar.
- `ACADEMIC_DB_URL` se carga primero; después ctr-service, después
  classifier-service.
- Un servicio que entra con su rol `svc_*` necesita su `*_MIGRATION_DB_URL`
  cargada antes de desplegar una versión con migraciones (§5.9).

## 9. Backups

En producción no hay backup configurado al 2026-12-28. El procedimiento
completo (claves, rol de backup, activación, restauración y ensayo trimestral)
está en [`docs/runbooks/backups-y-restauracion.md`](runbooks/backups-y-restauracion.md).

Scripts:

- `scripts/backup.sh [target_dir]`: `pg_dump` en formato custom de las 4 bases
  (`academic_main`, `ctr_store`, `classifier_db`, `content_db`), la
  configuración por base, `BGSAVE` de Redis (copia el `dump.rdb` solo si
  `REDIS_DUMP_PATH` apunta al archivo), `mc mirror` de los buckets de MinIO (si
  hay credenciales y `mc` en el PATH), los `attestations-*.jsonl` si existe
  `ATTESTATIONS_DIR` y un manifiesto con SHA-256. **Cada archivo se cifra con
  `age` antes de quedar en el destino**: sin `BACKUP_AGE_RECIPIENT` o sin el
  binario `age` el script termina con error y no vuelca nada. Si `pg_dump`
  falla o el volcado sale vacío, no sube nada. Con `REMOTE_BACKUP_URL` sube
  los `.age` y el manifiesto con `aws s3 sync` o `rclone copy`; si la subida
  no se puede hacer termina con exit 1 aunque la copia local quede.
  Default de destino: `/var/backups/platform/<fecha>/`.
- `scripts/restore.sh [--sobre-datos] <dir> [base]`: verifica el SHA-256,
  descifra con `BACKUP_AGE_IDENTITY_FILE`, borra y recrea cada base, hace
  `pg_restore`, repone la configuración por base, aplica
  `infrastructure/postgres/roles-de-servicio.sql` y corre
  `check-roles-de-servicio.py`, `check-rls.py` y la verificación de los
  triggers de `events`. No pisa una base con tablas sin `--sobre-datos` y
  termina con error si un chequeo falla.
- `scripts/ensayo-restauracion.sh [dir]` (`make ensayo-restauracion`): ensayo
  trimestral en un Postgres descartable.

Variables de `backup.sh`: `BACKUP_AGE_RECIPIENT` (obligatoria; clave pública
de age), `PG_HOST`, `PG_PORT`, `PG_BACKUP_USER` (default `backup_user`),
`PG_BACKUP_PASSWORD` (obligatoria), `REDIS_HOST`, `REDIS_PORT`,
`REDIS_PASSWORD`, `REDIS_DUMP_PATH`, `MINIO_HOST`, `MINIO_ACCESS_KEY`,
`MINIO_SECRET_KEY`, `MINIO_BUCKETS`, `ATTESTATIONS_DIR`, `REMOTE_BACKUP_URL`.
La clave privada de age no se carga en el servidor.

El usuario `backup_user` no lo crea `infrastructure/postgres/init-dbs.sql`.
Necesita `BYPASSRLS` además de permiso de lectura: las tablas con `tenant_id`
tienen RLS forzado y `pg_dump` falla con un rol que no puede saltearlo. Lee
todos los tenants, así que su contraseña se custodia como la de `postgres`
(comando en el runbook).
El default de `MINIO_BUCKETS` es `materials,correcciones`, los buckets de
`S3_BUCKET_MATERIALS` (content) y `S3_BUCKET_CORRECCIONES` (evaluation); si se
cambian esas variables, cambiar también esta.

Cómo programarlo:

- **Host con systemd**: `infrastructure/systemd/platform-backup.service` y
  `.timer` (diario a las 03:00, retención de 30 días). El unit supone el
  checkout del repo en `/opt/platform/ai-native-n4`; si está en otra ruta,
  ajustar `WorkingDirectory` y `ExecStart`.
  Instalación en el README de esa carpeta.
- **EasyPanel (sin acceso a systemd del host)**: servicio aparte con
  `scripts/backup-cron/Dockerfile` (contexto en la raíz, una réplica, sin
  dominio, volumen en `/var/backups/platform`). Variables y comprobación en el
  runbook, sección "El contenedor diario (EasyPanel)".

Los archivos de base se llaman `.sql.gz.age`: descifrados son formato custom
de `pg_dump` y se restauran con `pg_restore`, no con `zcat | psql`. La
restauración se hace con `scripts/restore.sh`, que es quien repone permisos y
verifica; un `pg_restore` a mano deja las bases sin los permisos de los roles
de servicio. Un backup sin restore probado no cuenta como backup: ver el
ensayo trimestral en el runbook.

## 10. Si un servicio no levanta

1. Contexto de build en la raíz y Dockerfile correcto.
2. Variables obligatorias cargadas (§5.3), sobre todo las URL internas.
3. Logs del arranque: alembic, `ArranqueInseguroError` (runner), error del
   embedder (content), `SettingsError` al parsear `CORS_ORIGINS` o
   `BARRIDO_TENANT_IDS` (van como JSON en esos servicios).
4. `GET /health/live` (proceso vivo) y `GET /health/ready` (dependencias). El
   `/health/ready` del api-gateway marca como crítico el JWKS configurado en
   `JWT_JWKS_URI`.
5. Si EasyPanel sirve un bundle viejo de los frontends, cambiar
   `FRONTEND_CACHEBUST` y reconstruir.
