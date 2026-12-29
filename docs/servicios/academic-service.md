# academic-service

## 1. Qué hace

Es el CRUD autoritativo del dominio académico: la jerarquía institucional (universidad → facultad → carrera → plan → materia), el período y la comisión, quién cursa (`inscripciones`) y quién enseña (`usuarios_comision`), el campus de cada comisión (bienvenida, unidades, declaraciones, plantillas) y el contenido que trabajan los alumnos (trabajos prácticos, plantillas de TP y banco de ejercicios). También genera borradores de TP y de ejercicios con IA, hace el bulk-import centralizado y guarda las respuestas a los instrumentos de investigación.

Plano: **académico-operacional**. Es la fuente de `TareaPractica`, a la que apunta `Episode.problema_id` en el CTR.

## 2. Puerto, base de datos y dependencias

| Ítem | Valor |
|---|---|
| Puerto | `8002` |
| Base de datos | `academic_main` (`ACADEMIC_DB_URL`), con RLS por `tenant_id` ([ADR-001](../adr/001-multi-tenancy-rls.md)). |
| Redis | DB 4 (`RATE_LIMIT_REDIS_URL`): rate limit del canje de códigos de invitación (falla abierto) y cuota de los generadores con IA (`academic:gen-ia:*`, falla cerrada: sin Redis los `/generate` dan 503). |
| Autorización | Casbin RBAC con dominios, in-process sobre la tabla `casbin_rules` ([ADR-008](../adr/008-casbin-autorizacion.md)). |

Llamadas salientes:

| Destino | Para qué |
|---|---|
| [governance-service](./governance-service.md) | Prompt del generador de TPs y de ejercicios. |
| [ai-gateway](./ai-gateway.md) | Generación con IA (`POST /tareas-practicas/generate`, `POST /ejercicios/generate`). |
| [content-service](./content-service.md) | Contexto RAG para la generación de TPs. |
| [classifier-service](./classifier-service.md) | `GET /api/v1/classifier/config-hash` para `GET /comisiones/{id}/config-hashes`. |

Comparten `academic_main`: [evaluation-service](./evaluation-service.md) (entregas, calificaciones, lectura de unidades y declaraciones), [ai-gateway](./ai-gateway.md) (tablas BYOK) y [analytics-service](./analytics-service.md) (lectura). El [tutor-service](./tutor-service.md) y el [execution-service](./execution-service.md) consultan TPs y ejercicios por HTTP.

## 3. Endpoints

Todas las rutas (salvo health) leen la identidad de los headers del [api-gateway](./api-gateway.md). La columna "Permiso" es el par Casbin `recurso:acción` que exige `require_permission`; donde dice "membresía", además se valida pertenencia a la comisión (`assert_comision_member` / `assert_comision_access` en `services/comision_service.py`).

### Jerarquía institucional

| Prefijo | Rutas | Permiso |
|---|---|---|
| `/api/v1/universidades` | `POST`, `GET`, `GET /mine` (donde el caller tiene rol), `GET/PATCH/DELETE /{id}` | `universidad:*` |
| `/api/v1/facultades` | CRUD | `facultad:*` |
| `/api/v1/carreras` | CRUD | `carrera:*` |
| `/api/v1/planes` | CRUD | `plan:*` |
| `/api/v1/materias` | CRUD + `GET /mias` (materias donde el alumno tiene inscripción activa) | `materia:*` |
| `/api/v1/periodos` | `POST`, `GET`, `PATCH/DELETE /{id}` | `periodo:*` |

### Comisiones (`routes/comisiones.py`, `routes/student_profiles.py`)

| Método | Ruta | Permiso | Qué hace |
|---|---|---|---|
| `POST`, `GET` | `/api/v1/comisiones` | `comision:create/read` | Alta y listado (filtros `materia_id`, `periodo_id`). El listado general es para supervisión (`superadmin`, `docente_admin`); el resto recibe lista vacía y pide las suyas por `/comisiones/mis`. |
| `POST` | `/api/v1/comisiones/join` | autenticado | Auto-inscripción con `invite_code`. Inscribe solo al caller y reactiva una inscripción borrada si existe. El código solo no alcanza: 409 `{code: "periodo_cerrado"}` si el período de la comisión está cerrado o pasó su `fecha_fin` (hora de Argentina; antes de `fecha_inicio` se permite), 409 `{code: "comision_completa"}` si las inscripciones vivas llegaron a `cupo_maximo` (se cuenta con la fila de la comisión bloqueada), y 403 `{code: "baja_por_docente"}` si al alumno lo dio de baja el staff. Quien ya está inscripto recibe 200 sin pasar por esos controles. Rate limit por actor y por código (Redis). La respuesta no incluye el `invite_code`. |
| `POST` | `/api/v1/comisiones/{id}/invite-code/rotate` | `unidad:update` + staff de la comisión | Genera un `invite_code` nuevo; el anterior deja de servir. Lo pide el staff de esa comisión o la supervisión (`assert_comision_member`). Audita `comision.invite_code_rotated` sin los códigos. Devuelve la comisión con el código nuevo. |
| `GET` | `/api/v1/comisiones/mis` | `comision:read` | Comisiones donde el caller está en `usuarios_comision` (docentes) con la asignación **vigente**: no borrada y con `fecha_hasta` nula o no vencida. No incluye inscripciones de alumnos: para eso, `GET /materias/mias`. |
| `GET/PATCH/DELETE` | `/api/v1/comisiones/{id}` | `comision:*`; el `GET` además staff vigente, alumno inscripto (`activa`/`cursando`), supervisión o `tutor_service` | Detalle, edición, baja lógica. El detalle lo cierra `assert_comision_access` (HU-121, ANV5-AUTHZ-013): el resto recibe 403. El tutor-service lo pide con `tutor_service` para leer el `tenant_id` al abrir un episodio. |
| `GET` | `/api/v1/comisiones/{id}/config-hashes` | `comision:read` + el mismo control que el detalle | Hashes de configuración vigentes (consulta al classifier). El control de membresía corre antes de llamar al classifier. |
| `GET`, `PUT` | `/api/v1/comisiones/{id}/bienvenida` | `GET`: `comision:read` + inscripción o membresía; `PUT`: `unidad:update` + membresía | HTML de bienvenida del campus (HU-033). |
| `GET`, `POST`, `DELETE` | `/api/v1/comisiones/{id}/docentes[/{uc_id}]` | `usuario_comision:*` | Equipo docente. |
| `DELETE` | `/api/v1/comisiones/{id}/inscripcion` | autenticado | El alumno sale de la comisión (HU-096): baja lógica de su propia inscripción, auditada como `inscripcion.self_delete`. |
| `GET`, `POST`, `DELETE` | `/api/v1/comisiones/{id}/inscripciones[/{insc_id}]` | `inscripcion:*` | Inscripciones. Un no privilegiado solo ve la propia. El `DELETE` (baja por staff) deja además `estado="baja"`: esa inscripción no se reactiva con el código. El `POST` reactiva la fila borrada del alumno si existe, en vez de insertar otra. |
| `GET` | `/api/v1/comisiones/{id}/students/profiles` | rol `docente`/`docente_admin`/`superadmin` | Nombre y email de los alumnos. |
| `POST` | `/api/v1/users/me/profile` | autenticado | El alumno registra su nombre y email al loguearse. También ata al usuario las asignaciones docentes cargadas con su email (ver abajo). |

**Vínculo docente por email** (ANV5-AUTH-002): `POST /users/me/profile` ata a quien se loguea las filas de `usuarios_comision` cargadas con su email. Solo lo hace si el email es confiable: vino en la firma versión 2 del api-gateway y el gateway lo dio por verificado (`User.email_confiable`; en desarrollo y sin exigir firma, vale como siempre). Con firma vieja, sin firma, con token de servicio o con email sin verificar, el perfil se guarda y no se vincula nada. Solo se atan filas con `user_id IS NULL`: una fila ya atada a otro usuario no cambia de manos y deja el aviso `usuario_comision_email_ya_atado_a_otro_usuario` (sin el email). Cada vinculación queda en `audit_log` con la acción `usuario_comision.vincular_por_email`. Si el servicio no tiene `GATEWAY_SHARED_SECRET` y no exige firma, no puede comprobar el email: lo usa como antes del cambio y deja un WARNING al arrancar. Con el secreto cargado rige la regla de la firma.

### Trabajos prácticos (`routes/tareas_practicas.py`)

| Método | Ruta | Permiso | Qué hace |
|---|---|---|---|
| `POST`, `GET` | `/api/v1/tareas-practicas` | `tarea_practica:create/read`; `POST` + membresía de la comisión | Alta y listado (filtros, incluido `unidad_id`). |
| `GET/PATCH/DELETE` | `/api/v1/tareas-practicas/{id}` | `tarea_practica:*`; `PATCH` y `DELETE` + membresía de la comisión | Un TP `published` no se edita. |
| `POST` | `/{id}/publish`, `/{id}/archive` | `tarea_practica:update` + membresía de la comisión | Transiciones de estado. |
| `POST` | `/{id}/new-version` | `tarea_practica:create` + membresía de la comisión | Clona y enlaza por `parent_tarea_id`. |
| `GET` | `/{id}/versions` | `tarea_practica:read` + acceso a la comisión | Cadena de versiones con `is_current`. Exige acceso a la comisión de la TP (staff o alumno inscripto), como el detalle; un alumno ve solo las versiones publicadas, y pedir un borrador da 404. |
| `GET` | `/{id}/test-cases?include_hidden=` | `tarea_practica:read` | Casos de prueba. Exige acceso a la comisión del TP (`assert_comision_access`): el alumno inscripto ve los públicos de un TP publicado; los ocultos (`include_hidden=true`) son para el staff de esa comisión o supervisión ([ADR-034](../adr/034-test-cases-jsonb-en-tp.md)). |
| `GET`, `POST`, `PATCH`, `DELETE` | `/{id}/ejercicios[/{ejercicio_id}]` | `tarea_practica:read/update`; las escrituras + membresía de la comisión | Ejercicios del TP (tabla `tp_ejercicios`), saneados para el alumno. |
| `POST` | `/api/v1/tareas-practicas/generate` | `tarea_practica:create` | Borrador de TP con IA ([ADR-036](../adr/036-tp-gen-caller-academic-service.md)): prompt de governance + contexto RAG + ai-gateway. Exige además ser staff de alguna comisión de la materia del pedido, o supervisión; un `comision_id` en el pedido pide ser staff de esa comisión, y la consigna de una plantilla se usa solo si es de esa materia. |

### Plantillas de TP (`routes/tareas_practicas_templates.py`, [ADR-016](../adr/016-tp-template-instance.md))

`/api/v1/tareas-practicas-templates`: CRUD, `POST /{id}/publish`, `/{id}/archive`, `/{id}/new-version`, `GET /{id}/instances`, `GET /{id}/prompt`, `GET /{id}/versions`. Permiso `tarea_practica_template:*`; las escrituras y las lecturas exigen además ser staff **vigente** de alguna comisión de la materia de la plantilla (`assert_staff_de_materia`), o supervisión (HU-121, ANV5-AUTHZ-013). El resto, alumno o docente de otra materia, recibe 403 aunque la plantilla esté publicada o archivada; ningún servicio las lee, así que tampoco hay excepción para cuentas de servicio. El listado da 403 con un `materia_id` del que no es staff vigente y sin ninguna asignación vigente; sin `materia_id` trae solo las plantillas de sus materias, filtrado en la consulta. Un borrador lo ven y lo tocan solo su autor y la supervisión (`superadmin`, `docente_admin`): para el resto no sale en la lista ni en las versiones, su consigna no entra a la generación con IA y pedirlo por id da 404, también a un colega de la materia. Crear una plantilla **no** crea instancias: el TP se crea en cada comisión y, si sale de una plantilla, queda con `template_id` y `has_drift=false`.

### Banco de ejercicios (`routes/ejercicios.py`, [ADR-047](../adr/047-ejercicio-primera-clase-reusable.md)/[048](../adr/048-ejercicio-schema-pedagogico.md))

Los dos `/generate` pasan por la admisión de [`services/generacion_ia.py`](../../apps/academic-service/src/academic_service/services/generacion_ia.py), después de autorizar: una generación en curso por usuario (429), cuota por usuario (429 con `Retry-After`; 503 si Redis no responde) y espera acotada del lugar para generar (503 con `Retry-After`, y la unidad de cuota vuelve). Un pedido que da 403 no gasta cuota. `unidad_tematica` admite hasta 30 caracteres.

`/api/v1/ejercicios`: CRUD con permiso `ejercicio:*`. Crear, editar y borrar exigen además ser staff de alguna comisión de la materia del ejercicio, o supervisión; un ejercicio sin materia pide ser staff de alguna comisión, y mudarlo de materia pide serlo en la de origen y en la de destino. El banco se lee por materia (HU-120, ANV5-AUTHZ-011): el detalle devuelve el ejercicio completo (casos ocultos, pistas, banco socrático) a supervisión, a las cuentas de servicio y al staff **vigente** de la materia del ejercicio (uno sin materia, a cualquiera con alguna asignación vigente); el resto, alumno o docente de otra materia, recibe 403 sin el ejercicio. No hay vista saneada del banco. El listado da 403 sin asignación vigente o con un `materia_id` de una materia de la que no es staff vigente; sin `materia_id` trae solo los ejercicios de sus materias y los sin materia, filtrado en la consulta (el cursor pagina sobre eso). Asociar un ejercicio a un TP (`POST /tareas-practicas/{id}/ejercicios`) da 422 si el ejercicio tiene una materia distinta de la de la comisión del TP; los TPs existentes no se revisan. `POST /generate` (`ejercicio:create`) genera un borrador completo con una sola llamada al LLM. Exige ser staff de alguna comisión de la materia del pedido, o supervisión; sin `materia_id` usa una materia donde el que llama es staff. Tiene presupuesto de `EJERCICIO_GENERATOR_BUDGET_SECONDS` (240 s) y el api-gateway le da un timeout largo (270 s).

### Campus (`routes/unidades.py`, `routes/plantillas_campus.py`)

| Método | Ruta | Qué hace |
|---|---|---|
| `POST`, `GET` | `/api/v1/unidades` | Unidades de una comisión. Al alumno no le llega la introducción de una unidad que todavía no abrió (fecha en hora de Argentina). |
| `POST` | `/api/v1/unidades/reorder` | Reordena. |
| `GET/PATCH/DELETE` | `/api/v1/unidades/{id}` | Detalle, edición (incluye `introduccion_html` y `declaraciones`), baja. |
| `GET`, `POST` | `/api/v1/unidades/{id}/declaracion` | El alumno lee y confirma "¿Estás listo para el TP?" (HU-085). 422 si falta alguna declaración. Idempotente. |
| `GET` | `/api/v1/unidades/{id}/declaraciones` | Cuántos declararon (solo staff). |
| `POST`, `GET` | `/api/v1/plantillas-campus` | Copia del campus de una comisión, por materia (HU-036). Permiso `plantilla_campus:*`. |
| `POST` | `/api/v1/plantillas-campus/{id}/aplicar` | Aplica la plantilla a una comisión de la misma materia (422 si no). No pisa nada por nombre ni código. |

### Bulk-import e instrumentos

| Método | Ruta | Qué hace |
|---|---|---|
| `POST` | `/api/v1/bulk/{entity}?dry_run=` | CSV multipart. `entity` ∈ `facultades`, `carreras`, `planes`, `materias`, `periodos`, `comisiones`, `tareas_practicas`, `inscripciones`. Exige `<recurso>:create`. Con `dry_run=true` solo valida ([ADR-029](../adr/029-bulk-import-inscripciones.md)). |
| `GET /catalogo`, `POST`, `GET /me`, `GET /{comision_id}/summary` | `/api/v1/instrumentos/cuestionario-ia`, `/pretest-autoeficacia`, `/transferencia` | Instrumentos de investigación: catálogo de preguntas, respuesta del alumno, respuesta propia y resumen por comisión. Permisos `instrumento_*`. El `POST` exige la versión vigente del instrumento (`services/instrumentos_content.py`: `CUESTIONARIO_IA_VERSION`, `PRETEST_AUTOEFICACIA_VERSION`, `TEST_TRANSFERENCIA_VERSION`); otra da 422 `version_no_vigente`. El `summary` es solo para el staff de esa comisión y la supervisión. El grupo del test de transferencia (`group_assignment`) sigue viniendo del pedido: no hay dato en la base contra el que validarlo. |

### Solo para servicios (`routes/interno.py`)

| Método | Ruta | Qué hace |
|---|---|---|
| `GET` | `/api/v1/interno/staff-vigente?user_id=` | Responde `{"es_staff": true|false}`: si `user_id` tiene alguna asignación vigente en `usuarios_comision` del tenant de `X-Tenant-Id` (`tiene_asignacion_vigente`, con `asignacion_vigente()`). Exige `X-Internal-Service-Token`; sin token válido, o con `INTERNAL_SERVICE_TOKEN` vacío, 401. No está en el `ROUTE_MAP` del api-gateway. La consulta el gateway para emitir el rol `docente` con `DOCENTE_POR_MEMBRESIA` (ANV5-AUTH-001, ver [api-gateway](api-gateway.md)). |

### Health

`GET /health`, `/health/ready` (chequea `academic_main`, crítico) y `/health/live`.

## 4. Modelos y tablas

Modelos en [`models/`](../../apps/academic-service/src/academic_service/models/). Migraciones en [`alembic/versions/`](../../apps/academic-service/alembic/versions/).

| Archivo | Tablas |
|---|---|
| `institucional.py` | `universidades` (es el tenant: sin `tenant_id` ni RLS), `facultades`, `carreras`, `planes_estudio`, `materias` |
| `operacional.py` | `periodos`, `comisiones` (`invite_code`, `curso_config_hash`, `bienvenida_html`), `inscripciones` (`student_pseudonym`, UNIQUE `(tenant_id, comision_id, student_pseudonym)`), `usuarios_comision`, `unidades`, `declaraciones_unidad`, `plantillas_campus`, `tareas_practicas`, `tareas_practicas_templates`, `ejercicios`, `tp_ejercicios` |
| `instrumentos.py` | `respuestas_cuestionario_ia`, `respuestas_pretest_autoeficacia`, `respuestas_test_transferencia` |
| `transversal.py` | `audit_log` (append-only, se escribe en la misma transacción), `student_profiles`, `casbin_rules` |

Esta base también aloja tablas que no son de este servicio: `entregas` y `calificaciones` (las extiende el evaluation-service con su propio Alembic) y `byok_keys`/`byok_keys_usage` (las usa el ai-gateway; sus migraciones están acá).

## 5. Configuración

Variables de [`config.py`](../../apps/academic-service/src/academic_service/config.py).

| Variable | Default | Para qué |
|---|---|---|
| `SERVICE_PORT` | `8002` | Puerto. |
| `CORS_ORIGINS` | lista vacía | Orígenes CORS. |
| `OTEL_ENDPOINT`, `SENTRY_DSN` | `http://127.0.0.1:4317`, vacío | Observabilidad. |
| `KEYCLOAK_URL`, `KEYCLOAK_REALM` | `http://127.0.0.1:8180`, `demo_uni` | Declaradas; la identidad llega por headers del gateway. |
| `REQUIRE_GATEWAY_SIGNATURE`, `GATEWAY_SHARED_SECRET` | automático, vacío | Con `true`, exige la firma HMAC del api-gateway o un `X-Internal-Service-Token` válido (llamadas directas de otros servicios); si no, 401. |
| `GATEWAY_SIGNATURE_ACCEPT_LEGACY` | `true` | Transición de la firma del gateway (ANV5-AUTH-002). Si el pedido trae la firma versión 2 (`X-Gateway-Signature-V2`), manda ella. Si no la trae, con `true` se acepta la firma vieja, que no cubre el email, y con `false` se rechaza. Se apaga cuando gateway y servicios ya están desplegados (cierre en [api-gateway.md](api-gateway.md)). |
| `INTERNAL_SERVICE_TOKEN` | vacío | Se envía como `X-Internal-Service-Token` al ai-gateway, al classifier, al content-service y al governance-service, y es el que este servicio acepta de las llamadas directas. |
| `INTERNAL_SERVICE_TOKEN_ACADEMIC`, `INTERNAL_SERVICE_TOKEN_CONTENT`, `INTERNAL_SERVICE_TOKEN_EXECUTION`, `INTERNAL_SERVICE_TOKEN_TUTOR`, `INTERNAL_TOKEN_SOLO_POR_SERVICIO`, `GATEWAY_SIGNATURE_STRICT_STARTUP` | vacío, vacío, vacío, vacío, `false`, `false` | ANV5-AUTH-003. `INTERNAL_SERVICE_TOKEN_ACADEMIC` es el token propio: si está cargado, el servicio lo manda en sus llamadas directas junto con `X-Internal-Service-Name: academic`, en lugar del compartido. Acepta pedidos directos de content (`INTERNAL_SERVICE_TOKEN_CONTENT`), execution (`INTERNAL_SERVICE_TOKEN_EXECUTION`), tutor (`INTERNAL_SERVICE_TOKEN_TUTOR`): con el token de ese emisor cargado acá, el pedido se compara contra ese token y solo puede declarar los roles de la tabla `EMISORES_ACEPTADOS` (403 si declara otro). `INTERNAL_TOKEN_SOLO_POR_SERVICIO=true` deja de aceptar el token compartido. `GATEWAY_SIGNATURE_STRICT_STARTUP=true` hace que no arranque fuera de desarrollo sin `GATEWAY_SHARED_SECRET` (por defecto arranca con un WARNING). Plan de activación en [`api-gateway.md`](api-gateway.md#identidad-entre-servicios-anv5-auth-003). |
| `ACADEMIC_DB_URL` | `postgresql+asyncpg://academic_user:...@127.0.0.1:5432/academic_main` | Base. |
| `DB_ECHO` | `false` | Log de SQL. |
| `RATE_LIMIT_REDIS_URL` | `redis://127.0.0.1:6379/4` | Rate limit del `join` y cuota de los generadores con IA. |
| `INVITE_JOIN_ACTOR_MAX_ATTEMPTS` / `_WINDOW_SECONDS` | `10` / `60` | Intentos de canje por actor. |
| `INVITE_JOIN_CODE_MAX_FAILURES` / `_WINDOW_SECONDS` | `20` / `300` | Fallos tolerados por código. |
| `GOVERNANCE_SERVICE_URL`, `AI_GATEWAY_URL`, `CONTENT_SERVICE_URL`, `CLASSIFIER_SERVICE_URL` | `http://127.0.0.1:8010/8011/8009/8008` | Servicios llamados. |
| `TP_GENERATOR_PROMPT_VERSION`, `TP_GENERATOR_DEFAULT_MODEL`, `TP_GENERATOR_MAX_TOKENS` | `v1.0.0`, `google/gemini-2.0-flash`, `32768` | Generador de TPs. |
| `EJERCICIO_GENERATOR_PROMPT_VERSION`, `_DEFAULT_MODEL`, `_MAX_TOKENS`, `_BUDGET_SECONDS` | `v1.0.0`, `google/gemini-2.0-flash`, `32768`, `240.0` | Generador de ejercicios. |
| `AI_GENERATION_MAX_CONCURRENCY` | `4` | Generaciones con IA simultáneas por proceso. |
| `AI_GENERATION_SEMAPHORE_WAIT_SECONDS` | `15` | Espera máxima por uno de esos lugares; pasada, 503 con `Retry-After: 30`. |
| `AI_GENERATION_QUOTA_MAX` | `10` | Generaciones con IA por usuario por ventana, sumando ejercicios y TPs. Cuenta el pedido, no cada intento. |
| `AI_GENERATION_QUOTA_WINDOW_SECONDS` | `3600` | Ventana de esa cuota. |

`REQUIRE_GATEWAY_SIGNATURE` sin declarar es automático (ANV5-AUTH-003): se exige la firma si el servicio tiene `GATEWAY_SHARED_SECRET` y `ENVIRONMENT` no es de desarrollo. Declarada (`true` o `false`), manda ella; `false` es la vía de escape.

## 6. Invariantes y gotchas

- **Identidad por headers**: `get_current_user` exige `X-User-Id`, `X-Tenant-Id` **y** `X-User-Email`; sin ellos responde 401. No valida JWT.
- **Con Clerk toda cuenta trae `estudiante,docente`**: el control real entre alumno y docente es por membresía (`assert_comision_member`), no por rol. El filtro de contenido sensible de `services/content_visibility.py` (tests ocultos, pistas, banco socrático) sigue la misma regla: `puede_ver_contenido_completo` deja pasar al staff vigente de la materia del ejercicio (HU-120) y a los roles de `FULL_CONTENT_ROLES`, que son solo supervisión (`superadmin`, `docente_admin`) y cuentas de servicio (`tutor_service`, `execution_service`). El rol `docente` no está en esa lista.
- **Bulk-import centralizado acá** ([ADR-029](../adr/029-bulk-import-inscripciones.md), [ADR-030](../adr/030-deprecate-enrollment-service.md)): una entidad nueva va a `SUPPORTED_ENTITIES` de `services/bulk_import.py` y a `_RESOURCE_BY_ENTITY` de `routes/bulk.py`.
- **CTR apunta a la instancia, nunca a la plantilla** ([ADR-016](../adr/016-tp-template-instance.md)): `Episode.problema_id = TareaPractica.id`. Editar una instancia que sale de una plantilla la marca `has_drift=true`.
- **El `invite_code` de una comisión lo ve su staff**: listados, detalle y edición de comisiones lo devuelven solo a quien tiene fila en `usuarios_comision` para esa comisión, o a supervisión (`_comisiones_con_codigo_visible` en `routes/comisiones.py`). Para el resto sale `null`. Con el código una cuenta se inscribe sola.
- **Versionado inmutable**: un TP `published` no se edita; se crea otra versión con `new-version`.
- **Casbin**: la fuente de verdad es [`seeds/casbin_policies.py`](../../apps/academic-service/src/academic_service/seeds/casbin_policies.py) (225 policies). Contarlas con `grep -c "^    (" apps/academic-service/src/academic_service/seeds/casbin_policies.py`. Después de `make seed-casbin` hay que **reiniciar** el servicio: el enforcer en memoria no se refresca, ni con `--reload`.
- **`IntegrityError` → 409**: un handler global en `main.py` traduce violaciones de unicidad.
- **HTML del docente**: `bienvenida_html` e `introduccion_html` se guardan tal cual y el frontend los muestra con `HtmlAislado` (HU-033).
- **Migraciones**: `alembic/env.py` usa `ACADEMIC_DB_URL` con default `academic_user`, que en el entorno local no es dueño de las tablas. Correr con un usuario dueño:
  `ACADEMIC_DB_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/academic_main uv run alembic -c apps/academic-service/alembic.ini upgrade head`.
- **`nota_final` de `inscripciones`** se serializa como string Decimal (las calificaciones de TP ya salen como `float`).

## 7. Correr y testear

```bash
# Desde la raíz del repo
ENVIRONMENT=development uv run uvicorn academic_service.main:app --host 127.0.0.1 --port 8002 --reload

uv run pytest apps/academic-service/tests/unit -v
uv run pytest apps/academic-service/tests/integration -v   # Postgres vía testcontainers
make seed-casbin
make check-rls
```

Tests: [`tests/unit/`](../../apps/academic-service/tests/unit/) (esquemas, generadores con IA, rate limit del join, declaraciones HU-085, salida de comisión HU-096, PSeInt) y [`tests/integration/`](../../apps/academic-service/tests/integration/) (matriz Casbin, RLS, CRUDs, campus HU-033/035/036, filtro de inscripciones, bulk-import).

## 8. Archivos clave

- [`apps/academic-service/src/academic_service/main.py`](../../apps/academic-service/src/academic_service/main.py): routers y handler de `IntegrityError`.
- [`apps/academic-service/src/academic_service/auth/dependencies.py`](../../apps/academic-service/src/academic_service/auth/dependencies.py): `get_current_user`, `require_permission`, `require_role`.
- [`apps/academic-service/src/academic_service/seeds/casbin_policies.py`](../../apps/academic-service/src/academic_service/seeds/casbin_policies.py): policies.
- [`apps/academic-service/src/academic_service/models/operacional.py`](../../apps/academic-service/src/academic_service/models/operacional.py): comisión, TP, plantilla, ejercicio, unidad.
- [`apps/academic-service/src/academic_service/services/comision_service.py`](../../apps/academic-service/src/academic_service/services/comision_service.py): membresía, join, inscripciones.
- [`apps/academic-service/src/academic_service/services/content_visibility.py`](../../apps/academic-service/src/academic_service/services/content_visibility.py): saneo del contenido para el alumno.
- [`apps/academic-service/src/academic_service/services/bulk_import.py`](../../apps/academic-service/src/academic_service/services/bulk_import.py): bulk-import.
- [`apps/academic-service/src/academic_service/services/plantilla_campus_service.py`](../../apps/academic-service/src/academic_service/services/plantilla_campus_service.py), [`unidad_service.py`](../../apps/academic-service/src/academic_service/services/unidad_service.py), [`declaracion_service.py`](../../apps/academic-service/src/academic_service/services/declaracion_service.py): campus.
- [`apps/academic-service/src/academic_service/routes/tareas_practicas.py`](../../apps/academic-service/src/academic_service/routes/tareas_practicas.py) y [`routes/ejercicios.py`](../../apps/academic-service/src/academic_service/routes/ejercicios.py): TPs, ejercicios y generación con IA.
