# evaluation-service

## 1. Qué hace

Gestiona el ciclo de una entrega de trabajo práctico: el alumno crea su entrega, marca ejercicios como completados y entrega; el docente califica, recalifica o devuelve. Suma la corrección asistida por IA (motor propio o Active-IA), la propuesta de devolución, el Excel de estado académico para Moodle y los pedidos de ayuda del alumno al docente por errores de la plataforma.

Plano: **académico-operacional**. Las entregas y calificaciones no son eventos del CTR: se registran como audit log en structlog (`tp_entregada`, `tp_calificada`, `tp_recalificada`), y el classifier excluye esos tipos de su extracción de features.

## 2. Puerto, base de datos y dependencias

| Ítem | Valor |
|---|---|
| Puerto | `8004` |
| Base de datos | `academic_main` (`ACADEMIC_DB_URL`), compartida con el academic-service, con su propia tabla de versión de Alembic: `alembic_version_evaluation`. |
| Storage | PDF de correcciones vía `platform_ops.storage` (`STORAGE=mock|s3`, bucket `S3_BUCKET_CORRECCIONES`). |

Llamadas salientes (corrección asistida):

| Destino | Para qué |
|---|---|
| [execution-service](./execution-service.md) | Correr los casos de prueba del código entregado, con el rol interno `correccion_ia` (cupo propio de ejecuciones). |
| [governance-service](./governance-service.md) | Prompt `correccion` del motor propio. |
| [ai-gateway](./ai-gateway.md) | LLM del motor propio y de la propuesta de devolución. |
| [academic-service](./academic-service.md) | Datos del TP y sus ejercicios. |
| Active-IA (externo) | Solo con `CORRECCION_MOTOR=activeia` y `ACTIVEIA_ENABLED=true`; no pasa por el ai-gateway ([ADR-061](../adr/061-activeia-fuera-del-ai-gateway.md)). |

Lee además las tablas `unidades` y `declaraciones_unidad` del academic-service por SQL en la misma base (bloqueo por declaración pendiente, HU-089). El [tutor-service](./tutor-service.md) lo consulta en `GET /api/v1/entregas/declaracion-pendiente` antes de abrir un episodio.

## 3. Endpoints

Autorización: este servicio **no tiene enforcer Casbin**. `require_permission` ([`auth/dependencies.py`](../../apps/evaluation-service/src/evaluation_service/auth/dependencies.py)) deja pasar a `superadmin` y a los roles docentes (`docente_admin`, `docente`, `jtp`, `auxiliar`); a `estudiante` solo le permite leer `entrega`/`calificacion` y crear `entrega`. El alcance real (que el docente sea de la comisión, que el alumno sea el dueño) se valida en cada ruta.

### Entregas (`routes/entregas.py`, prefijo `/api/v1/entregas`)

| Método | Ruta | Permiso | Qué hace |
|---|---|---|---|
| `POST` | `` | `entrega:create` | Crea la entrega en `draft` (idempotente: si existe, devuelve la propia). Empezar un TP es del alumno con inscripción vigente en su comisión, y sólo si el TP está publicado y ya abrió (409 si no); el equipo docente de la comisión y la supervisión pasan siempre, también sobre un borrador. Cualquier otra cuenta recibe 403. Quien ya tiene entrega propia recibe la suya sin pasar por este control. Después, 403 `declaracion_pendiente` si falta la declaración de la unidad (HU-089). |
| `GET` | `` | `entrega:read` | Lista con filtros y cursor. `?propias=true` fuerza la vista de alumno (HU-022). |
| `GET` | `/declaracion-pendiente` | `entrega:create` | Si al caller le falta declarar la unidad del TP. |
| `GET` | `/conteos` | `entrega:read` | Cantidad por estado, con el mismo alcance que el listado. |
| `GET` | `/estado-academico.xlsx?comision_id=` | `entrega:read` + docente de la comisión | Excel de notas para Moodle (HU-115). Solo viajan notas de entregas `graded`. |
| `GET` | `/{id}` | `entrega:read` | Detalle. |
| `POST` | `/{id}/submit` | `entrega:create` + alumno dueño | `draft`/`returned` → `submitted`. Solo el dueño de la entrega; staff y supervisión reciben 403, quien no la ve 404 (HU-122, ANV5-AUTHZ-012). Después de responder, el servidor corre el código de cada ejercicio y guarda `verificacion_servidor` (ADR-066). |
| `GET` | `/{id}/artefacto` | `entrega:read` | Código entregado. |
| `PATCH` | `/{id}/ejercicio/{orden}` | `entrega:create` + alumno dueño | Solo el dueño, igual que `submit` (HU-122). Marca un ejercicio completado (con `episode_id`, y `pruebas_pasadas`/`pruebas_total` del último Probar). 409 si la entrega ya no está en `draft`/`returned`. Ese conteo es el que declara el navegador; `verificacion_servidor` queda `sin_verificar` (motivo `codigo_no_entregado`) y el cliente no la puede escribir. |
| `POST` | `/{id}/calificar` | `calificacion:create` + staff de la comisión | `submitted` → `graded`. Crea la calificación con `version=1` y `graded_by_email`. Si ya hay una: **409 `calificacion_existente`** con la vigente (se chequea antes que el estado). El alumno dueño no pasa (403). |
| `PATCH` | `/{id}/calificacion` | `calificacion:update` + staff de la comisión | Recalifica en el lugar y sube `version`. Con `expected_version` distinta de la vigente: **409 `calificacion_modificada`** sin tocar la nota; sin `expected_version`, gana el último. El alumno dueño no pasa (403). |
| `GET` | `/{id}/calificacion` | `calificacion:read` | Docente de la comisión o el alumno dueño. |
| `POST` | `/{id}/return` | `calificacion:create` + staff de la comisión | `graded` → `returned` y reabre ejercicios. El alumno dueño no pasa (403). |
| `PUT` | `/{id}/presencia` | `calificacion:create` + comisión | Aviso «lo estoy corrigiendo» (cada 30 s desde el front). Devuelve `{otros: [{email, desde}]}`: los otros docentes con aviso de **90 s** o menos. No bloquea nada. El dueño de la entrega recibe 404. |
| `DELETE` | `/{id}/presencia` | `calificacion:create` | Saca el aviso propio. 204 siempre. |

### Corrección asistida (`routes/correccion_ia.py`, mismo prefijo)

Rol: `superadmin`, `docente_admin`, `docente` o `jtp` (`CORRECCION_IA_ROLES`).

| Método | Ruta | Qué hace |
|---|---|---|
| `POST` | `/{id}/correccion-ia` | Con `confirmado=false` devuelve un preview sin ejecutar ni gastar cuota; con `true` dispara (202). 503 si el motor configurado no está habilitado. |
| `GET` | `/{id}/correccion-ia` | Correcciones de la entrega. |
| `GET` | `/{id}/correccion-ia/{correccion_id}` | Una corrección. |
| `GET` | `/{id}/correccion-ia/{correccion_id}/pdf` | PDF de la devolución. |
| `POST` | `/{id}/devolucion-propuesta` | Borrador de devolución con IA (HU-088). |

### Active-IA (`routes/activeia.py`, prefijo `/api/v1/activeia`)

`POST/GET/DELETE /credenciales` (cuenta de Active-IA del docente, cifrada con `ACTIVEIA_MASTER_KEY`), `GET /tp/{id}/sincronizacion` y `POST /tp/{id}/sincronizar` (rúbricas). Mismo rol que la corrección asistida.

### Pedidos de ayuda (`routes/pedidos_ayuda.py`, prefijo `/api/v1/pedidos-ayuda`)

| Método | Ruta | Rol | Qué hace |
|---|---|---|---|
| `POST` | `` | `estudiante` | El alumno reporta un error de la plataforma (HU-076). No pasa por el tutor ni el CTR. |
| `GET` | `/mios` | `estudiante` | Pedidos propios. |
| `GET` | `?comision_id=` | docente de la comisión | Pedidos de la comisión. |
| `PATCH` | `/{id}/resolver` | docente de la comisión | Marca resuelto. |

### Health

`GET /health`, `/health/ready` (`academic_main`, crítico) y `/health/live`.

`/api/v1/calificaciones` figura en el `ROUTE_MAP` del api-gateway pero ningún router lo sirve.

## 4. Modelos y tablas

Modelos en [`models/`](../../apps/evaluation-service/src/evaluation_service/models/). Migraciones en [`alembic/versions/`](../../apps/evaluation-service/alembic/versions/).

| Tabla | Contenido |
|---|---|
| `entregas` | Una por alumno y TP. Estado `draft` → `submitted` → `graded` → `returned` (CHECK `ck_entregas_estado`). `ejercicio_estados` JSONB; cada estado puede llevar `verificacion_servidor` (`{estado, pasadas, total, compila, motivo, sha256, verificado_en}`, ADR-066). |
| `entrega_artefactos` | Código entregado por ejercicio. |
| `calificaciones` | Nota y detalle; `nota_final` es `Numeric(5,2)` y se serializa como `float`. `version` (1 al crear, +1 por recalificación) y `graded_by_email` (NULL en las anteriores al 14/12/2026) sostienen la concurrencia optimista entre docentes: los dos 409 traen `detail = {code, message, calificacion}`. |
| `presencias_correccion` | Quién tiene abierta una entrega para corregir. UNIQUE `(entrega_id, user_id)`, RLS por tenant. Vence sola por `ultimo_aviso` (90 s); cada `PUT` borra las filas de esa entrega con más de 10 min. Aviso, no bloqueo. |
| `correcciones_ia` | Cada corrección asistida, con motor y datos de reproducibilidad. |
| `activeia_credenciales`, `activeia_rubrica_ejercicio` | Cuenta de Active-IA del docente y sincronización de rúbricas. |
| `pedidos_ayuda` | Reportes del alumno al docente, con RLS. |

`entregas` y `calificaciones` nacieron en una migración del academic-service, que se considera congelada: los cambios a esas tablas van por el Alembic de este servicio.

## 5. Configuración

Variables de [`config.py`](../../apps/evaluation-service/src/evaluation_service/config.py).

| Variable | Default | Para qué |
|---|---|---|
| `SERVICE_PORT` | `8004` | Puerto. |
| `ENVIRONMENT` | `production` | Sin declarar se asume producción. En desarrollo, declarar `ENVIRONMENT=development`. Fuera de desarrollo el servicio no arranca si `ACTIVEIA_MOCK_ESCRITURA=true`. |
| `CORS_ORIGINS`, `OTEL_ENDPOINT`, `SENTRY_DSN` | vacío, `http://127.0.0.1:4317`, vacío | Varios. |
| `KEYCLOAK_URL`, `KEYCLOAK_REALM` | `http://127.0.0.1:8180`, `demo_uni` | Declaradas; la identidad llega por headers. |
| `REQUIRE_GATEWAY_SIGNATURE`, `GATEWAY_SHARED_SECRET` | automático, vacío | Con `true`, exige la firma HMAC del api-gateway o un `X-Internal-Service-Token` válido (llamadas directas de otros servicios); si no, 401. |
| `GATEWAY_SIGNATURE_ACCEPT_LEGACY` | `true` | Transición de la firma del gateway (ANV5-AUTH-002). Si el pedido trae la firma versión 2 (`X-Gateway-Signature-V2`), manda ella. Si no la trae, con `true` se acepta la firma vieja, que no cubre el email, y con `false` se rechaza. Se apaga cuando gateway y servicios ya están desplegados (cierre en [api-gateway.md](api-gateway.md)). |
| `INTERNAL_SERVICE_TOKEN` | vacío | Se envía como `X-Internal-Service-Token` al ai-gateway, al governance-service y al execution-service, y es el que este servicio acepta de las llamadas directas (el tutor). |
| `INTERNAL_SERVICE_TOKEN_EVALUATION`, `INTERNAL_SERVICE_TOKEN_TUTOR`, `INTERNAL_TOKEN_SOLO_POR_SERVICIO`, `GATEWAY_SIGNATURE_STRICT_STARTUP` | vacío, vacío, `false`, `false` | ANV5-AUTH-003. `INTERNAL_SERVICE_TOKEN_EVALUATION` es el token propio: si está cargado, el servicio lo manda en sus llamadas directas junto con `X-Internal-Service-Name: evaluation`, en lugar del compartido. Acepta pedidos directos de tutor (`INTERNAL_SERVICE_TOKEN_TUTOR`): con el token de ese emisor cargado acá, el pedido se compara contra ese token y solo puede declarar los roles de la tabla `EMISORES_ACEPTADOS` (403 si declara otro). `INTERNAL_TOKEN_SOLO_POR_SERVICIO=true` deja de aceptar el token compartido. `GATEWAY_SIGNATURE_STRICT_STARTUP=true` hace que no arranque fuera de desarrollo sin `GATEWAY_SHARED_SECRET` (por defecto arranca con un WARNING). Plan de activación en [`api-gateway.md`](api-gateway.md#identidad-entre-servicios-anv5-auth-003). |
| `ACADEMIC_DB_URL` | `postgresql+asyncpg://academic_user:...@127.0.0.1:5432/academic_main` | Base. |
| `CTR_SERVICE_URL` | `http://127.0.0.1:8007` | Declarada; hoy no se usa en el código. |
| `CORRECCION_MOTOR` | `activeia` | `nativa` enciende el motor propio (ai-gateway); `activeia`, la integración externa. |
| `CORRECCION_MODEL` | `google/gemini-2.5-flash-lite` | Modelo del motor propio. |
| `AI_GATEWAY_URL`, `GOVERNANCE_SERVICE_URL`, `EXECUTION_SERVICE_URL`, `ACADEMIC_SERVICE_URL` | `http://127.0.0.1:8011/8010/8013/8002` | Servicios llamados. |
| `VERIFICACION_SERVIDOR_ENABLED` | `true` | Al entregar, corre el código de cada ejercicio en el execution-service y guarda el resultado (ADR-066). Con `false` no se corre nada y los ejercicios quedan `sin_verificar`. |
| `VERIFICACION_SERVIDOR_CONCURRENCIA` | `2` | Entregas que se verifican a la vez en el proceso. |
| `ACTIVEIA_ENABLED` | `false` | Habilita el camino de Active-IA y su reconciliador. |
| `ACTIVEIA_URL`, `ACTIVEIA_TIMEOUT_SECONDS` | ver `config.py`, `90.0` | API externa. |
| `ACTIVEIA_MASTER_KEY` | vacío | Cifrado de las credenciales del docente. |
| `ACTIVEIA_CUOTA_DIARIA_POR_DOCENTE` | `100` | Correcciones por docente por día. Falla cerrada. |
| `ACTIVEIA_SYNC_RUBRICAS_ENABLED` | `false` | Sincronización de rúbricas. |
| `ACTIVEIA_MOCK_ESCRITURA` | `false` | Simulador de escritura (solo dev). |
| `ACTIVEIA_RECONCILIADOR_INTERVALO_S` | `300.0` | Intervalo del reconciliador de correcciones `running`. |

`REQUIRE_GATEWAY_SIGNATURE` sin declarar es automático (ANV5-AUTH-003): se exige la firma si el servicio tiene `GATEWAY_SHARED_SECRET` y `ENVIRONMENT` no es de desarrollo. Declarada (`true` o `false`), manda ella; `false` es la vía de escape.

Fuera de `Settings` (se leen con `os.environ` en `platform_ops.storage`: tener la variable en `.env` no alcanza, hay que exportarla): `STORAGE`, `S3_ENDPOINT`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_BUCKET_CORRECCIONES` (default `correcciones`). El storage solo guarda los PDF de Active-IA. Con `CORRECCION_MOTOR` distinto de `nativa` y `STORAGE` distinto de `mock`, el servicio no arranca sin `S3_ACCESS_KEY` y `S3_SECRET_KEY` propias (con `nativa` no las pide al arrancar; si algo usa el storage sin ellas, falla ahí y responde 503 o no guarda el PDF), salvo que `ENVIRONMENT` esté declarada como de desarrollo (ahí usa las de fábrica de MinIO y avisa).

## 6. Invariantes y gotchas

- **Con Clerk toda cuenta trae `docente`**: `require_permission` deja pasar por rol, así que el control que importa es el de alcance de cada ruta (docente de la comisión, alumno dueño). Entregar y marcar el borrador son solo del dueño: ahí el staff tampoco pasa (HU-122). La vista de alumno usa `?propias=true`. Lo cubren los tests `test_scope_comision_*` y `test_scope_con_roles_de_produccion.py`.
- **Las cuotas de corrección fallan cerradas**: si no se puede contar, no se corrige.
- **El código del alumno viaja al corrector entre marcas con sello** (`correccion_nativa.armar_mensaje_usuario`): `<<<CODIGO_DEL_ALUMNO sello>>>` y `<<<FIN_CODIGO_DEL_ALUMNO sello>>>`, con el aviso de que lo de adentro es dato. El sello son 16 hex del SHA-256 del código más los resultados de los tests: el alumno no puede escribirlo adentro y la misma entrega produce el mismo mensaje. La salida de su programa va dentro del JSON de resultados, escapada. No reemplazar las marcas por una cerca fija: un código que la cierre puede escribir su propia sección de «hechos».
- **El rol `correccion_ia` lo agrega este servicio** al pedirle la ejecución al execution-service. No viene del usuario: el api-gateway pisa `X-User-Roles`.
- **El conteo de pruebas tiene origen** (ADR-066): `pruebas_pasadas`/`pruebas_total` son lo que declaró el navegador; `verificacion_servidor` es lo que dio correr el código entregado contra todos los casos (públicos y ocultos) y la escribe solo el servidor, en segundo plano después del submit, con la identidad del alumno dueño y sin `episode_id` (no emite nada al CTR). Nunca bloquea: sandbox caído, cupo agotado, lenguaje sin runtime o casos de un tipo que el servidor no ejecuta (`pytest_assert`; motivo `casos_no_ejecutados`) dejan `estado: "sin_verificar"` con su `motivo` y sin conteos, nunca pruebas falladas. El resultado se guarda solo si el `sha256` del código corrido sigue siendo el de la entrega, y el mismo código ya verificado no se vuelve a correr. Al leer, `EntregaOut.ejercicio_estados` suma `pruebas_origen` y `pruebas_vigentes` (`{pasadas, total, origen}`): gana el servidor si verificó (`verificado_por_servidor`), si no vale el declarado (`declarado_por_cliente`). La corrida se cobra del cupo de corrección del propio alumno en el execution-service, no del de su editor ni del de un docente.
- **Qué nota viaja a Moodle** (HU-115): solo la de una entrega `graded` con calificación no borrada. Una reentrega `submitted` o una `returned` van vacías, nunca 0.
- **Entregas fuera del CTR**: `tp_entregada`/`tp_calificada` son audit log de structlog y están en `_EXCLUDED_FROM_FEATURES` del classifier.
- **Derecho al olvido**: [`services/olvido.py`](../../apps/evaluation-service/src/evaluation_service/services/olvido.py) borra artefactos y PDF y rota el identificador de la corrección. Lo usa `scripts/olvidar-alumno.py` como paso de `academic_main`; el procedimiento completo, base por base, está en el [runbook del piloto, I06](../pilot/runbook.md#i06).
- **Errores 422 sin `input`**: un handler en `main.py` quita el valor que causó el error, para no devolver el body (con código del alumno) en la respuesta.

## 7. Correr y testear

```bash
# Desde la raíz del repo
ENVIRONMENT=development uv run uvicorn evaluation_service.main:app --host 127.0.0.1 --port 8004 --reload

# Migraciones (tabla de versión propia)
ACADEMIC_DB_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/academic_main \
  uv run alembic -c apps/evaluation-service/alembic.ini upgrade head

uv run pytest apps/evaluation-service/tests -v
```

Tests: [`tests/unit/`](../../apps/evaluation-service/tests/unit/) (máquina de estados, reentregas, corrección propia y Active-IA, Excel HU-115), [`tests/integration/`](../../apps/evaluation-service/tests/integration/) (contra Postgres: aislamiento por comisión, cuotas, pedidos de ayuda con RLS, olvido), y las carpetas `hu079/`, `hu088/`, `hu089/` y los `test_scope_comision_*.py` en la raíz de `tests/`.

## 8. Archivos clave

- [`apps/evaluation-service/src/evaluation_service/routes/entregas.py`](../../apps/evaluation-service/src/evaluation_service/routes/entregas.py): ciclo de la entrega.
- [`apps/evaluation-service/src/evaluation_service/routes/presencias.py`](../../apps/evaluation-service/src/evaluation_service/routes/presencias.py): aviso de presencia entre docentes.
- [`apps/evaluation-service/src/evaluation_service/routes/correccion_ia.py`](../../apps/evaluation-service/src/evaluation_service/routes/correccion_ia.py): corrección asistida.
- [`apps/evaluation-service/src/evaluation_service/services/correccion_nativa.py`](../../apps/evaluation-service/src/evaluation_service/services/correccion_nativa.py): motor propio.
- [`apps/evaluation-service/src/evaluation_service/services/correccion_ejecutor.py`](../../apps/evaluation-service/src/evaluation_service/services/correccion_ejecutor.py) y [`correccion_cuota.py`](../../apps/evaluation-service/src/evaluation_service/services/correccion_cuota.py): ejecución y cupo.
- [`apps/evaluation-service/src/evaluation_service/services/verificacion_servidor.py`](../../apps/evaluation-service/src/evaluation_service/services/verificacion_servidor.py) y [`origen_pruebas.py`](../../apps/evaluation-service/src/evaluation_service/services/origen_pruebas.py): verificación en el servidor de la entrega y origen del conteo de pruebas (ADR-066).
- [`apps/evaluation-service/src/evaluation_service/services/estado_academico.py`](../../apps/evaluation-service/src/evaluation_service/services/estado_academico.py): Excel para Moodle.
- [`apps/evaluation-service/src/evaluation_service/auth/dependencies.py`](../../apps/evaluation-service/src/evaluation_service/auth/dependencies.py): roles y gates.
- [`apps/evaluation-service/src/evaluation_service/models/entregas.py`](../../apps/evaluation-service/src/evaluation_service/models/entregas.py): modelos.
- [`apps/evaluation-service/alembic/env.py`](../../apps/evaluation-service/alembic/env.py): `version_table="alembic_version_evaluation"`.
