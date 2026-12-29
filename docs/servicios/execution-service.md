# execution-service (y execution-runner)

## 1. Qué hace

Ejecuta código de alumnos del lado del servidor, en contenedores Docker efímeros y sin privilegios ([ADR-060](../adr/060-ejecucion-java-docker-directo-sin-judge0.md), que reemplazó a Judge0 y al [ADR-059](../adr/059-aislamiento-ejecucion-java-judge0-gestionado.md)). Es el intermediario entre el navegador y el sandbox: lee el ejercicio con sus casos ocultos, aplica cuotas por usuario, manda el código al runner, traduce el resultado a casos de prueba y, si la corrida pertenece a un episodio, registra `tests_ejecutados` en el CTR a través del tutor-service.

Lenguajes: **Java** en todos los casos. **Python y PSeInt** solo para la corrección con IA (HU-015, HU-030): el alumno los ejecuta y prueba en el navegador (Pyodide y el intérprete de [`packages/pseint`](../../packages/pseint/), [ADR-064](../adr/064-pseint-interprete-propio.md)).

Plano: **pedagógico-evaluativo** (alimenta el CTR). El **execution-runner** vive en el mismo paquete (`runner_main.py`) y es el único componente con acceso al socket de Docker.

## 2. Puerto, base de datos y dependencias

| Componente | Puerto | Imagen | Acceso |
|---|---|---|---|
| execution-service | `8013` | [`Dockerfile`](../../apps/execution-service/Dockerfile) (`execution_service.main:app`) | Expuesto por el api-gateway en `/api/v1/executions`. **Sin** socket de Docker. |
| execution-runner | `8015` | [`Dockerfile.runner`](../../apps/execution-service/Dockerfile.runner) (`execution_service.runner_main:app`, instala `docker-cli`) | Solo red interna. Con `/var/run/docker.sock` montado. |

| Dependencia | Para qué |
|---|---|
| Redis (`REDIS_URL`, DB 0) | Cuotas (`exec:quota:*`, `exec:quota-correccion:*`), corridas en curso por usuario (`exec:activas:*`, `exec:activas-correccion:*`, vencen a los 900 s) y estado de cada ejecución (`exec:run:*`, TTL 600 s). |
| [academic-service](./academic-service.md) | `GET /api/v1/ejercicios/{id}`. Con episodio (ya comprobado) o para la corrección con IA, con la cuenta de servicio `execution_service` (rol en `FULL_CONTENT_ROLES`), que trae los casos ocultos. Sin episodio, con la identidad de quien pide: el academic-service da el ejercicio entero al staff vigente de su materia y 403 al resto (HU-120). |
| [tutor-service](./tutor-service.md) | `GET /api/v1/episodes/{id}` con la identidad de quien pide, para comprobar que el episodio es suyo y cuál es su ejercicio. `POST /api/v1/episodes/{id}/run-tests` para emitir `tests_ejecutados` con el `user_id` del alumno y un `Idempotency-Key` derivado del `execution_id`. |
| execution-runner | `POST /run` con `X-Runner-Token`. |

No tiene base de datos.

Lo llaman el editor del alumno ([web-student](./web-student.md)), el panel de prueba del docente ([web-teacher](./web-teacher.md)) y el [evaluation-service](./evaluation-service.md) (corrección con IA y verificación en el servidor de la entrega, ADR-066; las dos con el rol interno `correccion_ia`).

## 3. Endpoints

### execution-service ([`routes/executions.py`](../../apps/execution-service/src/execution_service/routes/executions.py))

Roles aceptados: `estudiante`, `docente`, `docente_admin`, `jtp`, `auxiliar`, `superadmin`.

| Método | Ruta | Qué hace |
|---|---|---|
| `POST` | `/api/v1/executions` | Encola una ejecución y responde 202 `{execution_id, state, quota_remaining}`. Body: `ejercicio_id`, `source_code` (≤ 100 000), `comision_id?`, `episode_id?`, `modo` (`tests` corre los casos, `libre` corre una vez con `stdin`), `stdin` (≤ 10 000). 503 si la ejecución está apagada o la comisión no está habilitada, 503 si no se puede contar la cuota, 429 si se agotó. Con `episode_id`: 404 si el episodio no existe o es de otro usuario, 409 si está cerrado, 403 si el ejercicio no es el del episodio, 503 si el tutor-service no responde. |
| `GET` | `/api/v1/executions/{id}` | Estado y resultado. Solo el dueño (mismo usuario y tenant); un id ajeno da 404. |
| `GET` | `/health`, `/health/ready` | `redis` y `runner` (ambos críticos). `runner` consulta el `/health/live` del execution-runner. |
| `GET` | `/health/live`, `/` | Liveness. |

Orden en el `POST`: interruptor general y habilitación por comisión (sin excepción por rol: con lista configurada pasan solo las comisiones listadas) → cola del servicio (503 si hay `EXECUTION_MAX_IN_FLIGHT` corridas sin terminar) → turno del usuario (429 si ya tiene una corrida en curso; tres para la corrección con IA) → comprobación del episodio, si el pedido trae uno → lectura del ejercicio → cuota por caso (429) → encolado. Lo que se rechaza no consume cuota ni turno. El turno se libera antes de publicar el resultado. La corrida corre en un `BackgroundTask`.

### execution-runner ([`runner_main.py`](../../apps/execution-service/src/execution_service/runner_main.py))

| Método | Ruta | Qué hace |
|---|---|---|
| `POST` | `/run` | Body **solo** `{source_code, stdin, language}`, con `language` ∈ `java`/`python`/`pseint`. Header `X-Runner-Token`. Devuelve `exit_code`, `stdout`, `stderr`, `timed_out`, `compile_failed`. 503 `lenguaje_no_disponible` si se pide PSeInt sin `PSEINT_IMAGE`. |
| `GET` | `/health/live` | `{"status": "alive", "lenguajes": [...]}`. |

El caller no puede elegir imagen, banderas, límites ni montajes: todo está fijo en [`services/docker_runner.py`](../../apps/execution-service/src/execution_service/services/docker_runner.py).

## 4. Sandbox

Cada corrida es un `docker run --rm` con:

- `--network=none`, `--read-only` con `--tmpfs=/work` (64 MB, `noexec,nosuid,nodev`: guarda el fuente y los `.class`, no ejecutables), `--cap-drop=ALL`, `--security-opt=no-new-privileges`, `--user` no root, `--log-driver=none`, `--pull=never` (una corrida no descarga imágenes);
- `--memory`, `--memory-swap` (igual a `--memory`: sin swap), `--cpus` y `--pids-limit` desde la configuración; `--ulimit nofile=512` y `--ulimit fsize` de 64 MB;
- `-e SRC` sin valor: el fuente va en el entorno del proceso `docker`, no en su línea de comandos;
- `--name=exec-<uuid>`: al vencer el wall time se hace `docker kill` del **contenedor** por nombre, no solo del CLI (con `--rm`, matar el CLI dejaba el contenedor vivo).

Con `episode_id`, los lenguajes de `executor.LENGUAJES_DE_NAVEGADOR` (`python`, `pseint`) **no se ejecutan**: todos los casos salen `skipped` (`executor.sin_ejecutar`) y no se emite evento. La salida se compara con `normalize_output`/`outputs_match` de `docker_runner.py`, que tiene que dar el mismo veredicto que [`packages/contracts/src/comparacionSalida.ts`](../../packages/contracts/src/comparacionSalida.ts); los ata [`tests/fixtures/paridad-salida.json`](../../tests/fixtures/paridad-salida.json). La excepción por caso es `ignorar_tildes`.

## 5. Configuración

Variables de [`config.py`](../../apps/execution-service/src/execution_service/config.py). El runner usa el mismo módulo.

| Variable | Default | Para qué |
|---|---|---|
| `SERVICE_PORT` | `8013` | Puerto declarado (las imágenes fijan 8013 y 8015). |
| `ENVIRONMENT` | `production` | Fuera de `development`/`dev`/`test`/`testing` (y con la variable ausente o vacía), el runner exige token e imágenes por digest y no arranca sin ellos. El desarrollo local debe declarar `ENVIRONMENT=development`. |
| `CORS_ORIGINS`, `OTEL_ENDPOINT`, `SENTRY_DSN` | vacío, `http://127.0.0.1:4317`, vacío | Varios. |
| `JAVA_IMAGE` | `eclipse-temurin:21-jdk` | Imagen de Java (en producción, por digest). |
| `PYTHON_IMAGE` | `python:3.12-slim` | Imagen de Python (en producción, por digest). |
| `PSEINT_IMAGE` | vacío | Opcional. Vacía: PSeInt responde `lenguaje_no_disponible` y la corrección PSeInt sale sin ejecutar. Se publica con [`.github/workflows/pseint-sandbox.yml`](../../.github/workflows/pseint-sandbox.yml). |
| `RUNNER_URL`, `RUNNER_TOKEN` | `http://127.0.0.1:8015`, vacío | Conexión con el runner. En producción el token es obligatorio (≥ 32 caracteres). |
| `EXECUTION_CPU_TIME_LIMIT_SECONDS` | `5.0` | Tiempo de CPU por corrida. |
| `EXECUTION_WALL_TIME_LIMIT_SECONDS` | `10.0` | Tiempo de reloj; al vencer se mata el contenedor. |
| `EXECUTION_MEMORY_LIMIT_KB` | `256000` | `--memory`. |
| `EXECUTION_MAX_CONCURRENT_RUNS` | `8` | Techo de corridas simultáneas. |
| `EXECUTION_MAX_PROCESSES` | `60` | `--pids-limit`. |
| `EXECUTION_MAX_OUTPUT_BYTES` | `262144` | Salida máxima que se conserva. |
| `EXECUTION_CPU_SHARES` | `1.0` | `--cpus`. |
| `EXECUTION_ENABLED` | `false` | Interruptor general. Apagado, nadie ejecuta. |
| `EXECUTION_ENABLED_COMISIONES` | vacío | CSV de comisiones habilitadas para alumnos. Vacío = todas. |
| `REDIS_URL` | `redis://127.0.0.1:6379/0` | Cuotas y estado. |
| `EXECUTION_QUOTA_MAX_PER_WINDOW` | `150` | Unidades por usuario por ventana. Una unidad es un caso ejecutado; un pedido consume tantas como casos va a correr (mínimo 1; la corrida libre, 1). |
| `EXECUTION_QUOTA_WINDOW_SECONDS` | `600` | Ventana de la cuota. |
| `EXECUTION_QUOTA_CORRECCION_MAX_PER_WINDOW` | `750` | Cupo propio de la corrección con IA (HU-108), en la misma unidad. |
| `EXECUTION_MAX_CONCURRENT_PER_USER` | `1` | Corridas a la vez por usuario. |
| `EXECUTION_MAX_CONCURRENT_CORRECCION` | `3` | Corridas a la vez de la corrección con IA, por docente. |
| `EXECUTION_MAX_IN_FLIGHT` | `24` | Corridas aceptadas y sin terminar en todo el servicio. El contador vive en memoria: el servicio corre con una réplica. |
| `EXECUTION_EPISODIO_REINTENTO_ESPERAS` | `0.5,1.0` | Esperas en segundos antes de volver a preguntar por un episodio que el tutor-service todavía no encuentra. Como mucho dos, de hasta 5 s. Vacío = sin reintento. |
| `REQUIRE_GATEWAY_SIGNATURE`, `GATEWAY_SHARED_SECRET` | automático, vacío | Con `true`, exige la firma HMAC del api-gateway o un `X-Internal-Service-Token` válido (llamadas directas de otros servicios); si no, 401. La corrección con IA del evaluation-service llega por el token. |
| `GATEWAY_SIGNATURE_ACCEPT_LEGACY` | `true` | Transición de la firma del gateway (ANV5-AUTH-002). Si el pedido trae la firma versión 2 (`X-Gateway-Signature-V2`), manda ella. Si no la trae, con `true` se acepta la firma vieja, que no cubre el email, y con `false` se rechaza. Se apaga cuando gateway y servicios ya están desplegados (cierre en [api-gateway.md](api-gateway.md)). |
| `INTERNAL_SERVICE_TOKEN` | vacío | Se manda al academic-service y al tutor-service, y se acepta de las llamadas directas del evaluation-service. Tiene que coincidir con el del tutor: sin él, los `tests_ejecutados` de ejercicios con casos ocultos se rechazan (el arranque lo loguea como error). |
| `INTERNAL_SERVICE_TOKEN_EXECUTION`, `INTERNAL_SERVICE_TOKEN_EVALUATION`, `INTERNAL_TOKEN_SOLO_POR_SERVICIO`, `GATEWAY_SIGNATURE_STRICT_STARTUP` | vacío, vacío, `false`, `false` | ANV5-AUTH-003. `INTERNAL_SERVICE_TOKEN_EXECUTION` es el token propio: si está cargado, el servicio lo manda en sus llamadas directas junto con `X-Internal-Service-Name: execution`, en lugar del compartido. Acepta pedidos directos de evaluation (`INTERNAL_SERVICE_TOKEN_EVALUATION`): con el token de ese emisor cargado acá, el pedido se compara contra ese token y solo puede declarar los roles de la tabla `EMISORES_ACEPTADOS` (403 si declara otro). `INTERNAL_TOKEN_SOLO_POR_SERVICIO=true` deja de aceptar el token compartido. `GATEWAY_SIGNATURE_STRICT_STARTUP=true` hace que no arranque fuera de desarrollo sin `GATEWAY_SHARED_SECRET` (por defecto arranca con un WARNING). Plan de activación en [`api-gateway.md`](api-gateway.md#identidad-entre-servicios-anv5-auth-003). |
| `ACADEMIC_SERVICE_URL`, `TUTOR_SERVICE_URL` | `http://127.0.0.1:8002`, `http://127.0.0.1:8006` | Servicios llamados. |

`REQUIRE_GATEWAY_SIGNATURE` sin declarar es automático (ANV5-AUTH-003): se exige la firma si el servicio tiene `GATEWAY_SHARED_SECRET` y `ENVIRONMENT` no es de desarrollo. Declarada (`true` o `false`), manda ella; `false` es la vía de escape.

## 6. Invariantes y gotchas

- **`exec:run:<id>` no lleva tenant en la clave, a propósito** (ADR-067): la entrada guarda `owner_id` y `tenant_id` y el `GET` compara los dos. No quitar esa comparación; la fija `tests/unit/test_aislamiento_entre_tenants.py` con dos tenants. Las cuotas y los turnos sí llevan el tenant en la clave.
- **El navegador nunca habla con el sandbox**: solo con este servicio, que inyecta los casos ocultos y nunca los devuelve (`tests/unit/test_hidden_cases_no_leak.py`).
- **El socket de Docker vive solo en el runner.** Un socket-proxy no sirve: permitir `POST /containers/create` es permitir un contenedor privilegiado con `/` montado. Que el runner no sea alcanzable desde afuera no lo garantiza el código: se verifica sobre el despliegue con [`scripts/verificar-despliegue-ejecucion.sh`](../../scripts/verificar-despliegue-ejecucion.sh). Despliegue: [`docs/EASYPANEL-DEPLOY.md`](../EASYPANEL-DEPLOY.md).
- **Con `episode_id`, solo corre el ejercicio de ese episodio y solo para su dueño** (ANV5-SBX-003, `routes/executions.py::_comprobar_episodio`). Antes de leer el ejercicio y de cobrar, el servicio le pregunta al tutor-service por el episodio con la identidad de quien pide (el tutor solo le responde al dueño) y exige que el `ejercicio_id` del `episodio_abierto` sea el pedido. Un episodio de TP sin ejercicios no habilita ninguno. Se ejecuta con el episodio en `open`, `paused` o `integrity_compromised` (los que el tutor deja retomar: retomar no emite evento y el CTR sigue en `paused` hasta el evento siguiente); en `closed`, 409. Si el tutor todavía no encuentra el episodio (el CTR guarda el `episodio_abierto` de forma asíncrona), vuelve a preguntar después de cada espera de `EXECUTION_EPISODIO_REINTENTO_ESPERAS` (tres intentos en total) y recién entonces responde 404; un episodio ajeno, uno cerrado y un tutor caído no se reintentan. Falla cerrado: sin respuesta del tutor, 503. El rol `correccion_ia` no lo saltea.
- **Sin `episode_id`, la cuenta de servicio solo se usa para la corrección con IA.** El resto (panel de prueba del docente) lee el ejercicio con la identidad de quien pide (`AcademicClient.get_ejercicio(..., como=user)`, que reenvía solo roles de usuario): el staff vigente de la materia del ejercicio recibe el ejercicio con los casos ocultos y cualquier otra cuenta recibe **403**, sin gastar cuota ni encolar (`puede_ver_contenido_completo` del academic-service y `SinAccesoAlEjercicioError`, HU-120). Otros errores del academic siguen siendo 503. El rol `docente` no alcanza: con Clerk lo trae toda cuenta.
- **Las cuotas fallan cerradas**: sin contador no se ejecuta (503), al revés que el resto de los límites del sistema.
- **El cupo de la corrección lo elige el rol `correccion_ia`**, que solo agrega el evaluation-service. No el rol de staff: con Clerk toda cuenta trae `docente`, y el api-gateway pisa `X-User-Roles`. La verificación de la entrega (ADR-066) usa ese mismo rol con la identidad del alumno dueño, así que se cobra del cupo de corrección de ese alumno: no toca el cupo de su editor ni el de un docente. Va sin `episode_id`, por eso Python y PSeInt sí se ejecutan y no se emite `tests_ejecutados`.
- **Un fallo de infraestructura o una corrida vacía no emiten evento CTR** (`ctr_emitter.should_emit`): el labeler lee `failed == 0` como "pasó todo" y etiquetaría N4 un episodio donde no corrió nada.
- **Sin `episode_id` no hay evento**: el panel de prueba del docente corre fuera de todo episodio.
- **Readiness del execution-service**: chequea Redis y el `/health/live` del execution-runner, no Docker: este proceso no tiene el cliente ni el socket. El liveness del runner dice que el proceso responde, no que el daemon de Docker esté sano; una falla de Docker se ve en las corridas (503).

## 7. Correr y testear

Necesita Docker en la máquina. Desde la raíz del repo:

```bash
# Runner (único con acceso al daemon local). Sin RUNNER_TOKEN solo vale en development.
uv run uvicorn execution_service.runner_main:app --host 127.0.0.1 --port 8015

# Servicio
EXECUTION_ENABLED=true uv run uvicorn execution_service.main:app --host 127.0.0.1 --port 8013 --reload
curl http://127.0.0.1:8015/health/live

uv run pytest apps/execution-service/tests/unit -v
uv run pytest apps/execution-service/tests/integration -v   # contra Docker real
```

Tests: [`tests/unit/`](../../apps/execution-service/tests/unit/) (cuotas y cupo de corrección, ejercicio del episodio, no fuga de casos ocultos, emisión del CTR, paridad de comparación, PSeInt, arranque seguro del runner, techo de concurrencia), [`tests/integration/`](../../apps/execution-service/tests/integration/) (Docker real) y [`tests/hu079/`](../../apps/execution-service/tests/hu079/).

## 8. Archivos clave

- [`apps/execution-service/src/execution_service/routes/executions.py`](../../apps/execution-service/src/execution_service/routes/executions.py): API pública.
- [`apps/execution-service/src/execution_service/runner_main.py`](../../apps/execution-service/src/execution_service/runner_main.py): runner y `verificar_configuracion_segura`.
- [`apps/execution-service/src/execution_service/services/docker_runner.py`](../../apps/execution-service/src/execution_service/services/docker_runner.py): comando `docker run` y comparación de salida.
- [`apps/execution-service/src/execution_service/services/executor.py`](../../apps/execution-service/src/execution_service/services/executor.py): casos, `LENGUAJES_DE_NAVEGADOR`, `sin_ejecutar`.
- [`apps/execution-service/src/execution_service/services/quotas.py`](../../apps/execution-service/src/execution_service/services/quotas.py): cuotas.
- [`apps/execution-service/src/execution_service/services/ctr_emitter.py`](../../apps/execution-service/src/execution_service/services/ctr_emitter.py) y [`tutor_client.py`](../../apps/execution-service/src/execution_service/services/tutor_client.py): emisión de `tests_ejecutados`.
- [`apps/execution-service/src/execution_service/services/academic_client.py`](../../apps/execution-service/src/execution_service/services/academic_client.py): lectura del ejercicio.
