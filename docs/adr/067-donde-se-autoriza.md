# ADR-067 — Dónde se autoriza: el gateway autentica, cada servicio autoriza por membresía

- **Estado**: Aceptado
- **Fecha**: 2026-12-28
- **Deciders**: Alberto Cortez, director de tesis
- **Tags**: seguridad, auth, multi-tenancy, rls
- **Hallazgo**: ANV5-MT-001 (auditoría de seguridad de diciembre de 2026)

## Contexto y problema

El piloto corre con un solo tenant (ADR-056) y con Clerk como proveedor de
identidad. Con Clerk toda cuenta recibe los mismos roles base (`estudiante` y
`docente`), así que el rol del token no distingue a un alumno de un docente. Lo
que los distingue son datos de la plataforma: quién está asignado a una
comisión, quién está inscripto, quién es miembro de un estudio.

Durante 2026 esa regla se fue aplicando ruta por ruta, pero nunca quedó
escrita en un solo lugar. Tampoco estaba escrito qué significa `superadmin`
cuando haya más de un tenant. El código tenía las dos lecturas: en casi todos
los servicios `superadmin` ve todo **su** tenant, pero en el ctr-service podía
publicar eventos para cualquier `tenant_id`, y en el academic-service puede
leer, editar y borrar universidades de otros tenants.

Este ADR escribe la regla que el código ya sigue, cierra la ambigüedad sobre
`superadmin` y deja listado lo que falta migrar antes de sumar un segundo
tenant.

## Drivers de la decisión

- Una sola regla que se pueda comprobar con un test, no una convención.
- No cambiar el comportamiento del piloto, que tiene un tenant y está en uso.
- El aislamiento entre tenants no puede depender de un rol que hoy cualquier
  cuenta de administración del tenant tiene.
- No cambiar policies de la base de producción sin poder ensayarlo antes.

## Opciones consideradas

### Opción A: autorizar en el api-gateway
El gateway conoce la ruta y la identidad, y podría decidir todo. Pero no conoce
los datos: para saber si un docente es de una comisión tendría que consultar
`usuarios_comision` por cada pedido, y para rutas con el recurso en el cuerpo
tendría que entender cada cuerpo. Concentra la lógica de todos los servicios en
uno solo.

### Opción B: autorizar por el rol del token
Es lo que sugiere la matriz de Casbin original. Con Clerk no separa a nadie:
todas las cuentas traen los mismos roles.

### Opción C: el gateway autentica y cada servicio autoriza con sus datos
El gateway valida el token y fija la identidad. Cada servicio decide, con datos
que ya tiene o que puede leer, si esa identidad puede hacer lo que pide.

## Decisión

Opción elegida: **C**. Es lo que el código hace hoy.

### 1. El api-gateway autentica y fija la identidad

- Valida el JWT y escribe `X-User-Id`, `X-Tenant-Id`, `X-User-Email` y
  `X-User-Roles`. Descarta esos mismos headers, la firma del gateway y el token
  interno si vienen en el pedido del cliente
  (`apps/api-gateway/src/api_gateway/middleware/jwt_auth.py`,
  `routes/proxy.py`).
- El tenant lo fija el gateway. Hoy es un valor de configuración (ADR-056); con
  más de un tenant tiene que salir de un claim del token.
- Los servicios no vuelven a validar el JWT. Comprueban de dónde viene el
  pedido (ADR-068), no quién es.

### 2. Cada servicio autoriza por membresía, con datos propios

Una ruta que actúa sobre un recurso de una comisión, de un alumno o de un
estudio comprueba que quien pide tenga relación con ese recurso:

| Relación | Dónde está el dato | Helpers que la comprueban |
|---|---|---|
| Docente de una comisión | `usuarios_comision` (`academic_main`), solo asignaciones vigentes | `assert_comision_member` (academic, analytics, ctr), `assert_docente_de_comision` (classifier), `_assert_docente_de_comision` (evaluation), `_assert_acceso_a_la_comision` (tutor) |
| Staff de una materia | `usuarios_comision` de las comisiones de la materia | `assert_staff_de_materia` (academic, content) |
| Alumno de una comisión | `inscripciones` (`academic_main`) | `assert_comision_access` (academic), `_esta_inscripto` (evaluation) |
| Dueño del recurso | El propio recurso (`student_pseudonym`, `requested_by_user_id`, `owner_id`) | Comparación contra `X-User-Id`: `assert_puede_leer_episodio` (ctr), `sesion_del_emisor` (tutor), `_job_del_que_llama` (analytics) |
| Miembro de un estudio de codificación | Tablas `estudio_*` (`classifier_db`), ADR-063 | `require_membresia` (classifier), atada al `X-User-Id` en el primer uso |

La lista completa de helpers que cada servicio reconoce está en `REGLAS` de su
`test_arquitectura_rutas_mutantes.py`.

El rol `docente` solo no habilita nada sobre una comisión.

### 3. El rol solo distingue administración

Los únicos roles de usuario que cambian una decisión son `superadmin` y
`docente_admin`: supervisión del tenant. Los demás roles que aparecen en
`X-User-Roles` son roles internos de cuentas de servicio (ADR-068).

### 4. `superadmin` es de un tenant

`superadmin` administra el tenant de su identidad, el que fijó el gateway. No
es un rol global de la plataforma: no lee ni escribe datos de otro tenant. Dar
de alta un tenant es una operación de plataforma (`platform_ops.tenant_onboarding`
y las migraciones), no una acción de un `superadmin`.

Consecuencia en código, en este cambio: `POST /api/v1/events` del ctr-service
ya no exceptúa a `superadmin` de la comparación entre el `tenant_id` del evento
y el de la identidad.

### 5. El control automático

- **Rutas de escritura**: `tests/unit/test_arquitectura_rutas_mutantes.py` de
  academic, ai-gateway, analytics, classifier, content, evaluation y tutor
  recorre las rutas `POST`, `PUT`, `PATCH` y `DELETE` y falla si una no declara
  el control que la protege, o si el control declarado ya no está en el código
  (motor en `platform_test_utils.rutas_mutantes`). Una ruta de escritura nueva
  se declara ahí.
- **Vigencia**: toda consulta que use `usuarios_comision` para autorizar arma
  su `WHERE` con `platform_contracts.academic.membresia`, y
  `test_consultas_de_membresia_miran_la_vigencia` de cada servicio falla si
  aparece una que no.
- **Aislamiento entre tenants**: `test_aislamiento_entre_tenants.py` de ctr,
  analytics y execution (unitarios, dos tenants sintéticos), y
  `scripts/test-aislamiento-cruzado.py` en el job `rls-cuatro-bases` del CI
  (base real, roles sin privilegios).

## Lo que queda pendiente antes de un segundo tenant

Nada de esto tiene efecto con un solo tenant. Cada punto es un cambio aparte,
con su ensayo, y ninguno se hace en el mismo PR que este ADR.

### Policies de RLS que se abren con una variable de sesión

Las tres están declaradas en `POLITICAS_ADICIONALES` de `scripts/check-rls.py`.
Son permisivas, o sea que se suman con `OR` a la policy de tenant.

| Policy o función | Dónde se creó | Qué abre | Por qué hoy es inofensiva | Qué migración hace falta |
|---|---|---|---|---|
| `superadmin_view_all` sobre `universidades` | academic `20260514_0004` | `SELECT` de todas las universidades a cualquier sesión que fije `app.user_roles` con un texto que contenga `superadmin`. La fija `UniversidadService.list()` | Con un tenant hay una sola universidad que proteger, y es la del propio usuario | `DROP POLICY superadmin_view_all`. `list()` para `superadmin` devuelve la universidad de su tenant. Quitar la entrada de `check-rls.py` y de `TABLAS_ABIERTAS_POR_VARIABLE` |
| `universidades_for_user(uuid)` | academic `20260515_0002` | Función `SECURITY DEFINER` sin `REVOKE EXECUTE ... FROM PUBLIC`: cualquier rol de la base la llama con el `user_id` que quiera y obtiene en qué universidades tiene asignación o inscripción ese usuario, sin RLS | Con un tenant la respuesta es siempre la misma universidad | `REVOKE EXECUTE ON FUNCTION universidades_for_user(uuid) FROM PUBLIC` y `GRANT EXECUTE` solo al rol del academic-service. Cuando el tenant salga del token, decidir si `/universidades/mine` sigue cruzando tenants |
| `correcciones_ia_reconciliador_lectura` sobre `correcciones_ia` | evaluation `20260827_0001` | `SELECT` de las filas de todos los tenants a cualquier sesión que fije `app.reconciliador = 'on'`. La fija `tenants_con_running()`, que solo lee `tenant_id` | Con un tenant no hay filas ajenas. La policy es `FOR SELECT`: no abre escritura | Reemplazarla por una función acotada que devuelva solo los `tenant_id` con correcciones en curso, con `EXECUTE` solo para el rol del evaluation-service, y borrar la policy. Otra salida: que el reconciliador recorra una lista de tenants de configuración, como hace el barrido del classifier con `BARRIDO_TENANT_IDS` |

Por qué no se migran ahora: cambiar policies en la base de producción sin
poder ensayarlo ahí es más riesgo que beneficio mientras haya un solo tenant.
Un error en una policy deja a todos los usuarios sin ver sus datos, o al
reconciliador sin ver nada, y falla en silencio.

Cualquier rol con `SELECT` sobre la tabla puede fijar la variable. Los roles
`svc_*` (ANV5-DB-001) no reducen eso: `svc_academic`, `svc_evaluation` y
`svc_analytics` leen las dos tablas.

### Código del academic-service que trata a `superadmin` como global

Contradice el punto 4 y hay que cambiarlo junto con la policy
`superadmin_view_all`:

- `UniversidadService.get`, `update` y `soft_delete`
  (`services/universidad_service.py`): para `superadmin` fijan
  `app.current_tenant` con el id de la universidad pedida, que puede ser de
  otro tenant.
- `UniversidadService.create`: un `superadmin` crea una universidad con
  `tenant_id = id`, o sea, da de alta un tenant.
- `FacultadService.create` y `CarreraService.create`: exceptúan a `superadmin`
  de la comparación de tenant.
- `casbin_rules` es un único conjunto para toda la plataforma, con dominio `*`.
  Alcanza mientras todos los tenants tengan la misma matriz de roles.

### Estado fuera de la base

| Dónde | Clave | Lleva tenant | Qué separa hoy a los tenants | Decisión |
|---|---|---|---|---|
| execution-service | `exec:quota:*`, `exec:activas:*` | Sí | La clave | Nada que hacer |
| execution-service | `exec:run:<execution_id>` | No | La entrada guarda `owner_id` y `tenant_id`, y el `GET` compara los dos | Se deja: comprobar al leer alcanza y hay corridas en curso al desplegar |
| analytics-service | Jobs de export (memoria) | En el job | Las rutas comparan tenant y usuario contra el job | Nada que hacer |
| analytics-service | Caches de `progression` y `alerts-summary` (memoria) | Sí | La clave | Nada que hacer |
| tutor-service | `tutor:session:`, `tutor:seq:`, `tutor:seen:`, `tutor:abandono:`, `tutor:distraction:`, `tutor:overuse:` + `episode_id` | No | El `episode_id` es un UUID al azar; el estado de sesión guarda `tenant_id` y dueño, y cada emisión comprueba el dueño | **No se cambia**: son sesiones y contadores de `seq` vivos. Cambiar el formato al desplegar deja episodios abiertos sin sesión y sin contador, y un `seq` repetido marca el episodio `integrity_compromised` |
| tutor-service | `tutor:msg_rate:<user_id>` | No | El `user_id` es de un solo tenant | Se deja. Revisar si un mismo `user_id` pudiera existir en dos tenants |
| api-gateway, academic-service | `ratelimit:*` por usuario o IP | No | El `user_id` | Se deja |
| ctr-service | Streams `ctr.p0` a `ctr.p7`, `ctr.dead`, `attestation.requests` | En el mensaje | Para un episodio que ya existe manda el tenant guardado: un mensaje con otro tenant va a la DLQ sin tocar el episodio (ANV5-CTR-002). En el primer evento de un episodio, el tenant del mensaje es el que lo funda | Queda abierto el primer evento (ADR-068) |
| ai-gateway | Caché de respuestas (`aigw:cache:...`) | Sí | La clave (ANV5-CRYPTO-001) | Nada que hacer |
| governance-service | Prompts en memoria | No | Son globales por diseño: no hay prompts por tenant | Nada que hacer |

### Lista para dar de alta un segundo tenant

1. Derivar el tenant de un claim del token y quitar el tenant fijo del gateway
   (ADR-056).
2. Servicios en producción con sus roles `svc_*`, sin superusuario
   (ANV5-DB-001), y verificar el RLS en producción con `check-rls.py --runtime`.
3. Las tres migraciones de la tabla de policies de arriba, ensayadas en una
   copia de la base.
4. Quitar el trato global de `superadmin` en el academic-service y mover el
   alta de universidades a una operación de plataforma.
5. Identidad entre servicios acotada por emisor (ADR-068).
6. Ancla externa por institución (ADR-069).
7. Sumar el tenant nuevo a `BARRIDO_TENANT_IDS` del classifier y a
   `--tenant-ids` del `integrity_checker`.
8. Suite de aislamiento con dos tenants contra el stack levantado, que es el
   paso que el ADR-056 dejó pedido.

## Consecuencias

### Positivas
- La regla queda escrita y tiene tests que la sostienen.
- `superadmin` deja de tener dos significados. El único camino de escritura
  que lo trataba como global en el CTR queda cerrado.
- Lo que falta antes de un segundo tenant está listado con su migración.

### Negativas / trade-offs
- Cada servicio repite la consulta de membresía. Se acepta: el criterio de
  vigencia vive en un solo módulo y un test por servicio lo vigila.
- El ctr-service, el execution-service y el governance-service no tienen
  todavía el test de arquitectura de rutas de escritura.
- Las tres policies por variable siguen en la base hasta que se migren.

### Neutras
- Con un solo tenant el comportamiento no cambia: ningún pedido legítimo de
  hoy trae un `tenant_id` distinto del de su identidad.

## Referencias

- ADR-001 (RLS), ADR-003 y su update de 2026-12-27 (roles por servicio),
  ADR-056 (tenant fijo), ADR-063 (membresía de estudio).
- `scripts/check-rls.py`, `scripts/test-aislamiento-cruzado.py`.
- `packages/contracts/src/platform_contracts/academic/membresia.py`.
- `docs/runbooks/roles-de-base-por-servicio.md`.

## Update 2026-12-28 — el rol `docente` puede salir de la membresía (ANV5-AUTH-001)

La decisión no cambia: el gateway autentica y cada servicio autoriza por
membresía. Lo que cambia es de dónde sale el rol `docente` cuando el flag
`DOCENTE_POR_MEMBRESIA` del api-gateway está prendido (default apagado): deja
de ser un rol base de toda cuenta de Clerk y lo recibe solo quien tiene una
asignación vigente en `usuarios_comision`.

- El gateway no pasa a autorizar (no es la opción A). Le hace al
  academic-service una sola pregunta por usuario, con caché: si tiene alguna
  asignación vigente. No mira la ruta ni el recurso.
- El punto 2 sigue igual: el rol `docente` solo no habilita nada sobre una
  comisión. Con el flag prendido el rol dice «es staff de alguna comisión», no
  de cuál.
- Las rutas que usa el alumno aceptan `estudiante` en su control de rol y
  deciden por dueño o inscripción: la clasificación al cierre (classifier), la
  lectura del propio episodio (ctr) y el progreso propio (analytics, que suma
  la inscripción en la comisión pedida).
- Una suite por servicio
  (`test_auth001_solo_estudiante_no_escribe_como_docente.py`, motor en
  `platform_test_utils.solo_estudiante`) pide cada ruta de escritura con solo
  `estudiante` y exige 403 o 404, salvo las declaradas como no docentes.

El plan para prenderlo está en `docs/servicios/api-gateway.md`.
