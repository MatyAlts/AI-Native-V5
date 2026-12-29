# api-gateway

## 1. Qué hace

Es la única puerta de entrada externa de la plataforma. Valida el token del usuario (Clerk o Keycloak, RS256 contra un JWKS), reescribe de forma autoritativa los headers de identidad `X-User-Id`, `X-Tenant-Id`, `X-User-Email`, `X-User-Roles` y `X-User-Realm`, los firma con HMAC si hay secreto compartido, aplica tres capas de rate limit, un tope de tamaño de cuerpo y reenvía cada request al servicio que corresponde según el prefijo del path.

Plano: **transversal**. Los servicios internos confían en los headers que pone el gateway y no vuelven a verificar el token. El viejo `identity-service` quedó deprecado por [ADR-041](../adr/041-deprecacion-identity-service.md): la autenticación vive acá y la autorización fina (Casbin, membresías) en cada servicio.

## 2. Puerto, base de datos y dependencias

| Ítem | Valor |
|---|---|
| Puerto | `8000` |
| Base de datos | Ninguna. Stateless. |
| Redis | DB 4 (`RATE_LIMIT_REDIS_URL`) para los contadores del rate limit por path. |
| Proveedor de identidad | JWKS de Clerk o de Keycloak (`JWT_JWKS_URI`). |
| Servicios destino | academic (8002), evaluation (8004), analytics (8005), tutor (8006), ctr (8007), classifier (8008), content (8009), ai-gateway (8011), execution (8013). |

Lo consumen los tres frontends ([web-admin](./web-admin.md), [web-teacher](./web-teacher.md), [web-student](./web-student.md)): en dev vía el proxy de Vite, en despliegue vía `:8000`.

## 3. Endpoints

### Propios

| Método | Ruta | Auth | Qué hace |
|---|---|---|---|
| `GET` | `/` | Exento | Estado trivial (`service`, `version`, `status`). |
| `GET` | `/health`, `/health/ready` | Exento | Readiness: chequea el JWKS (crítico) y `academic-service /health/live` (no crítico). 200 `ready`/`degraded`, 503 `error`. |
| `GET` | `/health/live` | Exento | Liveness, siempre 200. |
| `GET` | `/api/v1/health` | Exento | Liveness JSON mínimo para el KPI del web-admin (en despliegues con nginx, `/health` puede caer al SPA). |
| `POST` | `/api/v1/avisos-csp` | Exento, solo `POST` y solo esta ruta exacta | Recibe los avisos de la política de contenido, les saca los datos del alumno y los reenvía a Sentry. 204 siempre, salvo 413 si el cuerpo pasa de 16 KiB. Ver «Avisos de la política de contenido». |
| `GET POST PATCH PUT DELETE` | `/api/{path}` | Token + rate limit | Proxy según `ROUTE_MAP`. Prefijo desconocido: 404 genérico `Not Found` (el path solo va al log). Path con un segmento `.` o `..`, `//` o `\`: 400 `Bad Request`, sin llegar a ningún servicio. |

`/docs`, `/redoc` y `/openapi.json` existen solo con `ENABLE_DOCS=true`.

### ROUTE_MAP

Definido en [`routes/proxy.py`](../../apps/api-gateway/src/api_gateway/routes/proxy.py). El prefijo se compara **por segmento** (`path == prefijo` o `path.startswith(prefijo + "/")`): `/api/v1/audit` cubre `/api/v1/audit/x` y no `/api/v1/auditoria`. Por eso cada recurso tiene su entrada, también `/api/v1/tareas-practicas-templates`.

Antes de elegir destino, `path_es_seguro` rechaza con 400 todo path que tenga un segmento `.` o `..`, un segmento vacío en el medio o una barra invertida, también si aparece recién al decodificarlo de nuevo (`%252e%252e`). El motivo: el cliente HTTP resuelve los `..` al reenviar, así que `/api/v1/audit/../events` entraba por el prefijo `audit` y llegaba al servicio como `/api/v1/events`. El proxy de borde normaliza `../` y `%2e%2e/`, pero deja pasar la barra codificada (`%2E%2E%2F`). Lo cubre `tests/unit/test_proxy_path_traversal.py`.

| Prefijo | Destino |
|---|---|
| `/api/v1/universidades`, `/facultades`, `/carreras`, `/planes`, `/materias`, `/comisiones`, `/users`, `/periodos`, `/tareas-practicas` (incluye `-templates`), `/ejercicios`, `/unidades`, `/plantillas-campus`, `/bulk`, `/instrumentos` | [academic-service](./academic-service.md) |
| `/api/v1/entregas`, `/calificaciones`, `/activeia`, `/pedidos-ayuda` | [evaluation-service](./evaluation-service.md) |
| `/api/v1/materiales` | [content-service](./content-service.md) |
| `/api/v1/episodes` | [tutor-service](./tutor-service.md) |
| `/api/v1/classify_episode`, `/classifications`, `/interrater` | [classifier-service](./classifier-service.md) |
| `/api/v1/analytics`, `/export` | [analytics-service](./analytics-service.md) |
| `/api/v1/audit` | [ctr-service](./ctr-service.md) (aliases de auditoría, [ADR-031](../adr/031-audit-aliases-ctr.md)) |
| `/api/v1/byok` | [ai-gateway](./ai-gateway.md) (solo BYOK, [ADR-038](../adr/038-byok-aes-gcm-master-key-env.md)/[039](../adr/039-byok-resolver-jerarquico.md)) |
| `/api/v1/executions` | [execution-service](./execution-service.md) ([ADR-060](../adr/060-ejecucion-java-docker-directo-sin-judge0.md)) |

Notas:

- `/api/v1/calificaciones` está mapeado pero ningún router del evaluation-service lo sirve: responde 404 del servicio. La calificación se opera por `/api/v1/entregas/{id}/calificacion`.
- **No expuestos a propósito**: `governance-service` (prompts, incluido `/api/v1/active_configs`), `integrity-attestation-service`, el proxy LLM del ai-gateway (`/api/v1/complete`), los endpoints genéricos del CTR y `/api/v1/retrieve` del content-service (el tutor lo llama directo).
- Sin entrada en el `ROUTE_MAP`, un endpoint nuevo queda **inalcanzable desde los frontends**.

### Avisos de la política de contenido

Cuando una página intenta cargar algo que la política (CSP) no permite, el navegador manda un aviso con la dirección completa de la página, que puede llevar el `studentId`. No pasa por el filtro del SDK de Sentry de los frontends. Por eso el `report-uri` que arma `scripts/generar-csp.sh` apunta a esta ruta y no a Sentry.

- **Qué sale** ([`services/avisos_csp.py`](../../apps/api-gateway/src/api_gateway/services/avisos_csp.py)): el aviso se arma de nuevo con una lista de campos permitidos. Las direcciones propias van sin query ni fragmento y con los UUID como `:id`; de las externas queda el origen y de las que no son http(s), el esquema. No salen cookies, `Referer`, encabezados `X-*` ni la IP. Un campo nuevo del navegador no sale hasta que se agregue a la lista.
- **Sin sesión**: el navegador no agrega el Bearer a los avisos. La excepción es `es_aviso_csp` (`POST` a la ruta exacta), no `EXEMPT_PATHS`, que no mira el método. En nginx tiene su propia `location =`, sin Basic Auth y sin logs, que guardarían el `Referer`.
- **Topes**: un aviso igual a otro sale una vez por hora y entre todos salen hasta `CSP_AVISOS_MAX_POR_MINUTO`. La cantidad de eventos en Sentry no mide cuántas veces pasó. No la cuentan los dos límites por usuario; el límite por IP, sí.
- **Fallos**: si Redis o Sentry no responden, el aviso se descarta y se responde 204. El log dice `aviso_csp_no_reenviado`, sin el contenido.

### Timeouts y streaming

- Un único `httpx.AsyncClient` compartido (creado en el `lifespan`) con timeout `PROXY_CLIENT_TIMEOUT_SECONDS` (120 s).
- `LONG_RUNNING_ROUTES`: `/api/v1/ejercicios/generate` usa `PROXY_LONG_RUNNING_TIMEOUT_SECONDS` (270 s). Cascada que se mueve junta: cliente 300 s > gateway 270 s > academic-service → ai-gateway 240 s.
- Respuestas `text/event-stream` (el chat SSE del tutor) se reenvían chunk a chunk; el resto se bufferea completo. Los headers hop-by-hop (`content-length`, `transfer-encoding`, `connection`) no se propagan.
- Los query params repetidos se preservan (`multi_items()`).

### Tope de cuerpo

El proxy no reenvía un cuerpo de más de `PROXY_MAX_BODY_BYTES` (64 MiB): responde 413. El default queda por encima del mayor cuerpo legítimo, que es la subida de un material (50 MiB en el content-service más el envoltorio multipart; el nginx de `frontends` ya corta en 50 MiB). Con `Content-Length` se decide sin leer nada; sin él (cuerpo chunked) `leer_cuerpo_con_tope` lee de a bloques y corta apenas lo acumulado pasa del tope, así que el gateway nunca tiene en memoria más que el tope y un bloque. Si un servicio sube su límite por encima de 64 MiB hay que subir también esta variable.

## 4. Autenticación y headers

Flujo de [`middleware/jwt_auth.py`](../../apps/api-gateway/src/api_gateway/middleware/jwt_auth.py) por request:

1. Paths exentos (`/`, `/health*`, `/api/v1/health`, `/metrics`, `/docs`, `/openapi.json`, `/redoc`) y `POST /api/v1/avisos-csp` pasan directo.
2. Con `Authorization: Bearer ...` y validador configurado: valida el token. Si falla, 401 con mensaje genérico (el detalle va al log).
3. Sin token válido y con `DEV_TRUST_HEADERS=true`: si llegan `X-User-Id` + `X-Tenant-Id` los acepta tal cual; si no, inyecta la identidad demo (`DEMO_*`).
4. En cualquier otro caso: 401 `Autenticación requerida`.

Con token válido, el gateway **borra** los `X-User-*`, `X-Gateway-Signature` y `X-Gateway-Ts` que mandó el cliente y escribe los suyos. `X-User-Roles` va como CSV ordenado. Agrega `X-Request-Id` si no venía.

Validadores ([`services/jwt_validator.py`](../../apps/api-gateway/src/api_gateway/services/jwt_validator.py)):

| `AUTH_PROVIDER` | Validador | Identidad resultante |
|---|---|---|
| `""` o `keycloak` | `JWTValidator` | Verifica `iss`, `aud`, `exp`, `iat`, firma RS256. `user_id = sub`, roles de `realm_access.roles`, `tenant_id` del claim custom (obligatorio). |
| `clerk` | `ClerkJWTValidator` | No verifica `aud`. `user_id = uuid5(namespace fijo, sub)` (mismo namespace que `web-student/src/auth.ts`), `tenant_id = DEMO_TENANT_ID`, roles = `CLERK_BASE_ROLES` (+ `superadmin,docente_admin` si el email está en `CLERK_ADMIN_EMAILS` **y está verificado**). Con `DOCENTE_POR_MEMBRESIA=true`, `docente` no es rol base: ver «Rol `docente` por membresía». Exige claim `email`. |

El validador solo se construye si `JWT_ISSUER` no está vacío. JWKS en memoria con TTL `JWT_JWKS_CACHE_TTL`.

**Refresco del JWKS** (`JWKSCache`, ANV5-GW-002). Un `kid` que no está en memoria puede ser una llave nueva (el proveedor rotó) o un valor inventado, así que el refresco está acotado:

- El JWKS se pide al proveedor como mucho una vez cada `JWT_JWKS_MIN_REFRESH_INTERVAL` segundos (30), haya salido bien o mal el pedido anterior. Dentro del intervalo, un `kid` ausente se rechaza con 401 sin pedir nada.
- Un `kid` que un JWKS recién pedido confirmó ausente queda anotado `JWT_JWKS_UNKNOWN_KID_TTL` segundos (60) y mientras tanto no dispara refrescos. La lista guarda hasta `JWT_JWKS_UNKNOWN_KID_MAX` entradas (1024) y descarta la más vieja. Un rechazo por intervalo no se anota.
- Los pedidos al proveedor van de a uno (lock): muchos tokens simultáneos con `kid` desconocido producen un solo fetch.
- Rotación: el primer token con la llave nueva dispara el refresco si ya pasó el intervalo y valida. Si llega antes, da 401 hasta que pase el intervalo (30 s como mucho).
- Si el proveedor no responde, se sigue validando con el JWKS anterior aunque haya vencido el TTL. Un `kid` que tampoco está ahí da 503 `Servicio de autenticación no disponible` (antes 500).

**Email verificado** (ANV5-AUTH-002): el email del token se usa para vincular asignaciones docentes y membresías del estudio, y para el allowlist de admins, así que solo vale si está verificado. El validador lee el claim booleano `JWT_EMAIL_VERIFIED_CLAIM` (default `email_verified`) y resuelve un resultado:

| Claim | `EMAIL_VERIFIED_REQUIRED=false` (default) | `EMAIL_VERIFIED_REQUIRED=true` |
|---|---|---|
| presente y verdadero | verificado | verificado |
| presente y falso | no verificado | no verificado |
| ausente | verificado, como antes del cambio, con un WARNING (al arrancar y una vez más con el primer token sin el claim) | no verificado |

Con `EMAIL_VERIFIED_REQUIRED=true`, además, un token cuyo email no queda verificado **no entra**: 401, con un WARNING en el log.

Con el setting apagado y el claim en falso, la cuenta entra pero no recibe `superadmin`/`docente_admin` por el allowlist y los servicios no vinculan nada por su email. El resultado viaja en `X-User-Email-Verified` (`true`/`false`), que el gateway pisa siempre: el cliente no puede declararse verificado.

Para que el claim exista con Clerk hay que agregarlo a mano: Clerk Dashboard → Sessions → Customize session token, sumar `"email_verified": "{{user.email_verified}}"` junto al `email` que ya está. Recién cuando los tokens lo traen se prende `EMAIL_VERIFIED_REQUIRED=true`. Si se prende antes, todos reciben 401. El claim de Clerk está documentado como «el usuario tiene una dirección verificada», no necesariamente la que viaja en `email`. Paso a paso: [`runbooks/activar-email-verificado-y-firma-v2.md`](../runbooks/activar-email-verificado-y-firma-v2.md).

**Firma HMAC de headers** (defensa en profundidad): si `GATEWAY_SHARED_SECRET` está seteado, el gateway agrega `X-Gateway-Ts` y dos firmas. `X-Gateway-Signature-V2` es la versión 2 (ANV5-AUTH-002): HMAC-SHA256 de `"v2\n{user_id}\n{tenant_id}\n{roles}\n{ts}\n{email}\n{verificado}"` (`verificado` es `1` o `0`). Cubre también `X-User-Email` y `X-User-Email-Verified`, así que cambiarlos después del gateway invalida la firma. `X-Gateway-Signature` sigue llevando la firma vieja (`"{user_id}\n{tenant_id}\n{roles}\n{ts}"`), igual que antes, mientras `GATEWAY_EMIT_LEGACY_SIGNATURE=true` (default): así un servicio que todavía corre el verificador viejo no rechaza los pedidos. El verificador nuevo: si viene la versión 2, manda ella, y si es inválida rechaza aunque la vieja sea válida; si no viene, acepta la vieja solo con `GATEWAY_SIGNATURE_ACCEPT_LEGACY=true`, con el email como no cubierto (los servicios no vinculan por él; en desarrollo, sin exigir firma, el email vale como siempre). Los servicios la exigen cuando tienen `GATEWAY_SHARED_SECRET` y no corren en desarrollo, o con su propio `REQUIRE_GATEWAY_SIGNATURE=true` (ventana anti-replay de 300 s; ver «Identidad entre servicios» más abajo). Implementación compartida en [`platform_observability/gateway_trust.py`](../../packages/observability/src/platform_observability/gateway_trust.py). Orden seguro de activación: primero el secreto en el gateway, después el flag en los servicios. En el camino `DEV_TRUST_HEADERS` **no se firma**. El proxy descarta un `X-Internal-Service-Token` o un `X-Internal-Service-Name` que mande el cliente: esos headers solo los ponen los servicios en sus llamadas directas.

Despliegue del cambio de versión: el orden entre gateway y servicios no importa, porque el gateway manda las dos firmas y los servicios aceptan las dos. Cierre de la transición, cuando todo está desplegado: primero `GATEWAY_SIGNATURE_ACCEPT_LEGACY=false` en cada servicio (deja de aceptar la vieja sola) y después `GATEWAY_EMIT_LEGACY_SIGNATURE=false` en el gateway (deja de mandarla). Mientras el gateway anterior siga arriba, un servicio nuevo con `GATEWAY_SHARED_SECRET` no vincula por email (la firma vieja no lo cubre): quien entra por primera vez en esa ventana queda vinculado al volver a entrar con el gateway nuevo. Un servicio sin `GATEWAY_SHARED_SECRET` y sin `REQUIRE_GATEWAY_SIGNATURE` no puede comprobar nada: usa el email como antes del cambio y deja un WARNING al arrancar. Para que el email quede comprobado hay que cargarle el secreto.

### Identidad entre servicios (ANV5-AUTH-003)

Esto no lo hace el gateway sino los servicios que están detrás, pero se explica acá porque es la otra mitad de la firma. La lógica es una sola, en [`platform_observability/identidad_servicios.py`](../../packages/observability/src/platform_observability/identidad_servicios.py); el contexto está en el [ADR-068](../adr/068-identidad-entre-servicios.md).

**Cuándo exige un servicio la firma del gateway.** `REQUIRE_GATEWAY_SIGNATURE` ya no vale `false` por defecto. Sin declararla es automático: el servicio exige procedencia cuando tiene `GATEWAY_SHARED_SECRET` y `ENVIRONMENT` no es de desarrollo. Declarada, manda ella: `true` exige siempre y `false` no exige nunca (la vía de escape). La variable vacía o con el valor `auto` también es automático. En desarrollo nada cambia: el stack local, los tests y el smoke siguen entrando por headers `X-*`.

Un servicio fuera de desarrollo sin `GATEWAY_SHARED_SECRET` arranca igual, con un WARNING que dice que no puede comprobar la procedencia de los pedidos. Con `GATEWAY_SIGNATURE_STRICT_STARTUP=true` no arranca.

**Quién llama cuando el pedido no pasa por el gateway.** Un pedido directo entre servicios no trae la firma: trae `X-Internal-Service-Token`. Hasta ahora había un solo token (`INTERNAL_SERVICE_TOKEN`) para todos. Ahora cada servicio que llama a otro puede tener el suyo:

| Emisor | Variable | A quién llama |
|---|---|---|
| academic-service | `INTERNAL_SERVICE_TOKEN_ACADEMIC` | ai-gateway, classifier, content, governance |
| classifier-service | `INTERNAL_SERVICE_TOKEN_CLASSIFIER` | ai-gateway, ctr, y a sí mismo (`reclassify_all`) |
| content-service | `INTERNAL_SERVICE_TOKEN_CONTENT` | academic |
| evaluation-service | `INTERNAL_SERVICE_TOKEN_EVALUATION` | ai-gateway, execution, governance |
| execution-service | `INTERNAL_SERVICE_TOKEN_EXECUTION` | academic, tutor |
| tutor-service | `INTERNAL_SERVICE_TOKEN_TUTOR` | academic, ai-gateway, content, ctr, evaluation, governance |

El emisor que tiene su token cargado lo manda junto con `X-Internal-Service-Name` (su nombre corto: `tutor`, `classifier`, etc.). Si no lo tiene, manda el compartido como antes.

El receptor:

- Si el pedido trae nombre y el receptor tiene cargado el token de ese emisor, compara contra **ese** token, en tiempo constante. El token de otro emisor o el compartido no sirven para ese nombre. Si coincide, aplica la tabla `EMISORES_ACEPTADOS`, que está escrita en código: qué emisores acepta cada receptor y qué roles puede declarar cada uno. Un rol fuera de la tabla, o un emisor que ese receptor no espera, da 403.
- Si el pedido no trae nombre, o el receptor no tiene cargado el token de ese emisor, vale el token compartido como antes. Mientras eso siga así, el servicio deja un WARNING al arrancar.
- Con `INTERNAL_TOKEN_SOLO_POR_SERVICIO=true` el token compartido deja de valer.

Lo que puede declarar cada emisor (roles internos, y si además reenvía la identidad de una persona con sus roles de usuario):

| Receptor | Emisor | Roles internos | Reenvía usuario |
|---|---|---|---|
| academic | tutor | `tutor_service` | sí |
| academic | execution | `execution_service` | sí |
| academic | content | ninguno | sí |
| ai-gateway | academic, classifier, evaluation, tutor | ninguno (el proxy de LLM no mira roles) | no |
| classifier | academic | ninguno | no |
| classifier | classifier | `classifier_worker` | no |
| content | academic | `academic_service` | no |
| content | tutor | `tutor_service` | no |
| ctr | tutor | `tutor_service` | no |
| ctr | classifier | `classifier_worker` | sí |
| evaluation | tutor | ninguno | sí |
| execution | evaluation | `correccion_ia` | sí |
| governance | academic, evaluation, tutor | ninguno | no |
| tutor | execution | ninguno | sí |
| analytics, integrity-attestation | nadie | | |

Un emisor nuevo, o una llamada nueva de un emisor que ya existe, se agrega en esa tabla y en `EMISORES`; si no, con tokens por servicio el pedido da 403.

**Plan de activación.** Cada paso es reversible y ninguno hace falta para desplegar el código: sin variables nuevas todo sigue como estaba, salvo la firma, que pasa a exigirse donde ya hay secreto (paso 1).

1. *Antes de desplegar este cambio.* Por cada servicio que tenga `GATEWAY_SHARED_SECRET` cargado y no tenga `REQUIRE_GATEWAY_SIGNATURE` declarada, la firma se empieza a exigir al desplegar. Comprobar tres cosas: que el secreto sea el mismo que el del api-gateway (comparar huellas, por ejemplo `printenv GATEWAY_SHARED_SECRET | sha256sum | cut -c1-12` en cada contenedor, sin imprimir el valor); que ese servicio tenga `INTERNAL_SERVICE_TOKEN`; y que los servicios que lo llaman directo (tabla de arriba) tengan el mismo `INTERNAL_SERVICE_TOKEN`. Si algo de eso no se puede confirmar para un servicio, declararle `REQUIRE_GATEWAY_SIGNATURE=false` antes de desplegar y sacarla cuando esté confirmado.
2. *Desplegar.* Mirar el log de arranque de cada servicio: los WARNING dicen si le falta el secreto, si la firma quedó apagada a mano, si sigue activo el token compartido o si exige firma sin tener ningún token interno. Entrar a los tres frontends, abrir un episodio, mandar un mensaje al tutor y cerrar el episodio (eso ejercita tutor → governance, content, ai-gateway, ctr y academic).
3. *Tokens por servicio, de a un emisor.* Generar un valor (`openssl rand -base64 32`) para un emisor, por ejemplo el tutor. Cargar `INTERNAL_SERVICE_TOKEN_TUTOR` **primero en todos los servicios que el tutor llama** y redesplegarlos; **después** en el tutor y redesplegarlo. Al revés, el tutor manda un token que los receptores todavía no conocen y sus llamadas dan 401. Verificar el flujo del paso 2 y repetir con el siguiente emisor.
4. *Apagar el token compartido.* Con los seis emisores cargados, poner `INTERNAL_TOKEN_SOLO_POR_SERVICIO=true` servicio por servicio. El WARNING de arranque nombra los tokens de emisor que le falten a ese servicio. Con todos en `true` se puede vaciar `INTERNAL_SERVICE_TOKEN`. Ojo: los comandos `make kappa`, `make progression` y `make export-academic` y `scripts/reclassify-legacy-106.py` entran con el token compartido y dejan de funcionar contra un servicio en este modo; el paso 6 de `scripts/verificar-despliegue-ejecucion.sh` compara solo el token compartido.
5. *Secreto obligatorio.* Con `GATEWAY_SHARED_SECRET` confirmado en todos, poner `GATEWAY_SIGNATURE_STRICT_STARTUP=true`: un servicio al que se le borre el secreto deja de arrancar en vez de aceptar cualquier header.

Verificación del resultado: un pedido directo al puerto de un servicio con headers `X-User-Id`, `X-Tenant-Id` y `X-User-Roles` y sin firma ni token responde 401; el mismo pedido con el token de un emisor y un rol que ese emisor no puede declarar responde 403; el uso normal por los frontends sigue funcionando.

Vuelta atrás: `REQUIRE_GATEWAY_SIGNATURE=false` en el servicio afectado para la firma; `INTERNAL_TOKEN_SOLO_POR_SERVICIO=false` para volver a aceptar el compartido; vaciar `INTERNAL_SERVICE_TOKEN_<EMISOR>` en el emisor para que vuelva a mandar el compartido.

Qué no cubre: un servicio comprometido sigue pudiendo reenviar la identidad de cualquier usuario y elegir el tenant ante los receptores donde su emisor reenvía usuarios, y los servicios que tienen `GATEWAY_SHARED_SECRET` pueden firmar como el gateway. mTLS o un JWT de servicio de vida corta quedan como camino futuro (ADR-068).

### Rol `docente` por membresía (ANV5-AUTH-001)

Con `DOCENTE_POR_MEMBRESIA=false` (default) nada cambia: toda cuenta de Clerk recibe los roles de `CLERK_BASE_ROLES`.

Con `DOCENTE_POR_MEMBRESIA=true`:

- El gateway emite los roles de `CLERK_BASE_ROLES` **sin** `docente`, y agrega `docente` solo si la cuenta tiene al menos una asignación vigente en `usuarios_comision` (cualquier rol de staff: `titular`, `adjunto`, `jtp`, `ayudante`, `corrector`). El rol que viaja es siempre `docente`.
- `superadmin` y `docente_admin` salen del allowlist `CLERK_ADMIN_EMAILS`, como siempre. Un admin sin asignación no recibe `docente` y no lo necesita: `docente_admin` tiene cada policy de `docente` (lo fija `test_docente_admin_cubre_todas_las_policies_de_docente` del academic-service) y ningún control de rol acepta `docente` sin aceptar a la supervisión.
- La membresía se la pregunta al academic-service: `GET {ACADEMIC_SERVICE_URL}/api/v1/interno/staff-vigente?user_id=`, con `X-Tenant-Id` y `X-Internal-Service-Token`. Esa ruta no está en el `ROUTE_MAP` y exige el token interno.
- La respuesta se guarda por usuario `DOCENTE_MEMBRESIA_CACHE_TTL` segundos (el «no» también). Varios pedidos a la vez del mismo usuario comparten una consulta.
- **Falla cerrado**: si el academic-service no responde (error, timeout, respuesta rara), el pedido sigue pero sin `docente`. Si hay una respuesta guardada que venció hace menos de `DOCENTE_MEMBRESIA_STALE` segundos, se usa. Después de un fallo no se vuelve a preguntar durante `DOCENTE_MEMBRESIA_PAUSA_TRAS_FALLO` segundos. Cada caso deja un WARNING (`Membresia docente sin respuesta`).
- Quien pierde su asignación deja de recibir `docente` cuando vence la caché (hasta 60 s). El control por comisión de cada servicio es inmediato igual.
- **Docente recién invitado**: el admin lo asigna por email y la fila queda sin `user_id`. Los frontends hacen `POST /api/v1/users/me/profile` al cargar, antes de cualquier otra consulta; ese pedido llega sin `docente` (la ruta no pide rol) y el academic-service ata la asignación. Cuando ese `POST` responde bien, el gateway descarta lo guardado para el usuario, así que el pedido siguiente ya trae `docente`. Solo los pedidos lanzados en paralelo con ese primer `POST` pueden salir sin el rol. Si el email no es confiable (ANV5-AUTH-002) la asignación no se ata y la cuenta no recibe `docente`.
- Con Keycloak el flag no tiene efecto (los roles salen del token) y deja un WARNING al arrancar.

#### Plan de activación

Se despliega apagado. Lo prende una persona, después de verificar.

**1. Antes de prender**

- Desplegados con este cambio: academic-service (ruta interna), classifier-service, ctr-service y analytics-service. Los tres últimos son los que un alumno deja de poder usar si llega solo con `estudiante` y la versión anterior:
  - classifier-service: `POST /api/v1/classify_episode/{id}` (la clasificación al cerrar un episodio) pedía un rol que `estudiante` no tenía. Sin el cambio da 403 y el episodio queda sin clasificar.
  - ctr-service: `GET /api/v1/episodes/{id}` y `/api/v1/audit/episodes/{id}[/verify]` cortaban al dueño por rol antes de mirar de quién es el episodio. El classifier reenvía la identidad del alumno a esa ruta.
  - analytics-service: `GET /api/v1/analytics/student/{id}/alerts|episodes|cii-evolution-longitudinal` ahora exige, además de pedir el propio pseudónimo, estar inscripto en la comisión pedida. Sin el cambio un alumno podría leer las estadísticas de la cohorte de otra comisión.
- `INTERNAL_SERVICE_TOKEN` cargado en el api-gateway, con el mismo valor que en el academic-service. Sin él el gateway no arranca con el flag prendido, y si el del academic-service está vacío o es otro, nadie recibe `docente`.
- `ACADEMIC_SERVICE_URL` del gateway apunta al academic-service por la red interna.
- Asignaciones sin atar: en `academic_main`, `SELECT count(*) FROM usuarios_comision WHERE user_id IS NULL AND deleted_at IS NULL`. Cada una es un docente que todavía no entró (o cuyo email no se pudo comprobar): va a recibir `docente` recién después de su primer ingreso.
- Verificación de ctr-service, execution-service y los tres frontends con una cuenta que solo trae `estudiante` (la hace el otro carril).
- Probar la ruta interna desde la red del gateway: con el token responde `{"es_staff": true}` para el `user_id` de un docente; sin el token, 401.

**2. Qué cambia para cada quién**

| Quién | Qué cambia |
|---|---|
| Alumno | Deja de traer `docente`. No pierde nada de lo que usa (con los tres servicios de arriba desplegados). Los rechazos a rutas docentes salen por rol antes que por membresía. |
| Docente con asignación vigente | Nada. Recibe `docente` igual que hoy. |
| Cuenta sin asignación vigente (vencida, borrada o nunca asignada) | Deja de ser docente por rol: es el objetivo. Pierde las lecturas que solo miran el rol (`GET /facultades`, `/planes`, `/periodos`), `/api/v1/activeia/credenciales` y las rutas viejas `/api/v1/interrater/sample`, `/ratings`, `/my-progress`. El panel docente ya la mandaba al inicio por no tener comisiones. |
| Miembro de un estudio de codificación sin comisiones | Nada. El modo restringido del panel y las rutas `/api/v1/interrater/estudios/*` se deciden por membresía del estudio, no por rol. |
| Admin del allowlist | Conserva `superadmin` y `docente_admin`. Solo recibe `docente` si además tiene una asignación. |
| Docente recién invitado | Recibe `docente` a partir del pedido siguiente a su primer `POST /users/me/profile`. |

**3. Prender**

`DOCENTE_POR_MEMBRESIA=true` en el api-gateway y reiniciarlo. En el log de arranque: `DOCENTE_POR_MEMBRESIA prendida`.

**4. Recorrido**

- Docente real: entra al panel, ve sus comisiones, abre el selector de contexto (facultades, planes, períodos), edita un TP en borrador, abre una entrega y la corrige, edita el campus.
- Alumno: entra, abre un TP, trabaja un ejercicio con el tutor, cierra el episodio y ve la pantalla de cierre con su clasificación, entrega, mira «Mi progreso» y «Mis notas».
- Una cuenta sin asignación: una escritura docente (por ejemplo `POST /api/v1/ejercicios`) responde 403.
- En el log del gateway no tiene que haber `Membresia docente sin respuesta` sostenido.

**5. Volver atrás**

`DOCENTE_POR_MEMBRESIA=false` y reiniciar el api-gateway. Los roles vuelven a salir de `CLERK_BASE_ROLES`. No hay datos que deshacer: los cambios de classifier, ctr y analytics valen con el flag en cualquier posición.

## 5. Rate limit

Tres capas independientes. De afuera hacia adentro: por IP, validación del token, por usuario, por principal + path. Las dos últimas cuentan por el usuario del token y no ven los pedidos que terminan en 401.

| Capa | Archivo | Storage | Regla |
|---|---|---|---|
| Por IP, antes del token | [`middleware/ip_rate_limit.py`](../../apps/api-gateway/src/api_gateway/middleware/ip_rate_limit.py) | Redis, mismo `RateLimiter`, key `ratelimit-ip:ip:{ip}:{ventana}` | `RATE_LIMIT_IP_PER_MINUTE` (3000/min) por IP, para todo pedido salvo `/`, `/health*`, `/metrics` y docs. Cuenta también los que terminan en 401. **Fail-open** si Redis falla. `0` la apaga. |
| Por principal + path | [`services/rate_limit.py`](../../apps/api-gateway/src/api_gateway/services/rate_limit.py), [`middleware/rate_limit.py`](../../apps/api-gateway/src/api_gateway/middleware/rate_limit.py) | Redis, ventana fija de 60 s, key `ratelimit:{principal}:{ventana}` | `/api/v1/episodes`, `/api/v1/retrieve`, `/api/v1/classify_episode`: 1000/min. Resto: 300/min. Anónimo (principal `ip:`): 30/min. **Fail-open** si Redis falla. |
| Por usuario | [`middleware/user_rate_limit.py`](../../apps/api-gateway/src/api_gateway/middleware/user_rate_limit.py) | slowapi en memoria del proceso | `RATE_LIMIT_DEFAULT` (100/minute) por `X-User-Id` o IP, solo `/api/v1/*`. Apagable con `RATE_LIMIT_ENABLED=false`. |

El principal es `u:{user_id}` > `t:{tenant_id}` > `ip:{host}`. Respuesta 429 con `Retry-After`.

**IP del cliente en el límite por IP.** El tope es alto a propósito: un aula entera sale por la misma IP de la facultad. La IP se saca de `X-Forwarded-For` según `TRUSTED_PROXY_COUNT`, la cantidad de proxies propios que hay delante del gateway: se toma la entrada N contando desde la derecha, que es la que anotó el proxy más externo. Lo que quede más a la izquierda lo escribe el cliente y no se usa.

| Despliegue | `TRUSTED_PROXY_COUNT` |
|---|---|
| Proxy de borde + nginx de `frontends` + gateway (`VITE_API_URL` vacía) | `2` (default) |
| Proxy de borde + gateway (gateway con dominio propio) | `1` |
| Sin proxy (dev local) | `0`; con el default también anda, porque sin `X-Forwarded-For` se usa la IP de la conexión |

Si el valor es **menor** que la cantidad real de proxies, todos los usuarios caen en el contador de un proxy y comparten los 3000 por minuto. Si es **mayor**, se toma la entrada más a la izquierda del header, que puede escribir el cliente, y el gateway lo avisa una vez en el log (`X-Forwarded-For trae ... entradas`). Cada corte se registra como `ip_rate_limit_excedido ip=...`: sirve para comprobar que la IP que se cuenta es la del cliente y no la de un proxy.

## 6. Configuración

Variables de [`config.py`](../../apps/api-gateway/src/api_gateway/config.py) (`pydantic_settings`, lee `.env` del CWD).

| Variable | Default | Para qué |
|---|---|---|
| `SERVICE_PORT` | `8000` | Puerto declarado (el Dockerfile fija 8000). |
| `ENVIRONMENT` | `production` | Fuera de `development`, `dev`, `test` y `testing` el gateway no arranca con `DEV_TRUST_HEADERS=true`, sin `JWT_ISSUER` o sin `GATEWAY_SHARED_SECRET`; el error nombra la variable. En local hay que declarar `ENVIRONMENT=development`. |
| `LOG_LEVEL`, `LOG_FORMAT` | `info`, `json` | Logging. |
| `CORS_ORIGINS` | `http://localhost:5173,5174,5175` | CSV (o array JSON) de orígenes permitidos. |
| `OTEL_ENDPOINT`, `SENTRY_DSN` | `http://127.0.0.1:4317`, vacío | Observabilidad. |
| `CSP_AVISOS_SENTRY_DSN` | vacío | Destino de los avisos de la política de contenido: el mismo valor que `VITE_SENTRY_DSN`, no el `SENTRY_DSN` del gateway. Vacía: se responde 204 y no se reenvía. |
| `CSP_AVISOS_MAX_POR_MINUTO` | `60` | Avisos que se reenvían por minuto entre todos. |
| `KEYCLOAK_URL`, `KEYCLOAK_REALM` | `http://127.0.0.1:8180`, `demo_uni` | Se usan para armar la URL del JWKS del health check si `JWT_JWKS_URI` está vacío. |
| `ACADEMIC_SERVICE_URL` … `EXECUTION_SERVICE_URL` | `http://127.0.0.1:<puerto>` | Destinos del proxy (academic 8002, evaluation 8004, analytics 8005, tutor 8006, ctr 8007, classifier 8008, content 8009, governance 8010, ai-gateway 8011, execution 8013). |
| `PROXY_CLIENT_TIMEOUT_SECONDS` | `120.0` | Timeout por request del proxy. |
| `PROXY_LONG_RUNNING_TIMEOUT_SECONDS` | `270.0` | Timeout de `LONG_RUNNING_ROUTES`. |
| `PROXY_MAX_KEEPALIVE_CONNECTIONS`, `PROXY_MAX_CONNECTIONS` | `100`, `200` | Pool del client compartido. |
| `RATE_LIMIT_REDIS_URL` | `redis://127.0.0.1:6379/4` | Rate limit por path. |
| `RATE_LIMIT_REDIS_TIMEOUT_SECONDS` | `1.0` | Espera por intento contra ese Redis. |
| `RATE_LIMIT_REDIS_PAUSA_TRAS_FALLO_SECONDS` | `5.0` | Si Redis no responde, cuánto se deja de consultarlo. Mientras tanto los límites por IP y por path dejan pasar, y el de usuario cuenta en memoria. |
| `RATE_LIMIT_DEFAULT`, `RATE_LIMIT_ENABLED` | `100/minute`, `true` | Rate limit por usuario (slowapi). |
| `RATE_LIMIT_IP_PER_MINUTE` | `3000` | Pedidos por minuto por IP, antes de validar el token. `0` lo apaga. |
| `TRUSTED_PROXY_COUNT` | `2` | Proxies propios delante del gateway, para leer la IP del cliente de `X-Forwarded-For` (ver §5). |
| `PROXY_MAX_BODY_BYTES` | `67108864` | Tope del cuerpo de un pedido al proxy (413). |
| `JWT_ISSUER` | vacío | Sin issuer no hay validador: solo funciona el modo `DEV_TRUST_HEADERS`. |
| `JWT_AUDIENCE` | `platform-backend` | Audience (solo Keycloak). |
| `JWT_JWKS_URI`, `JWT_JWKS_CACHE_TTL` | vacío, `300` | JWKS y su cache en segundos. |
| `JWT_JWKS_MIN_REFRESH_INTERVAL` | `30` | Segundos mínimos entre dos pedidos del JWKS al proveedor. |
| `JWT_JWKS_UNKNOWN_KID_TTL`, `JWT_JWKS_UNKNOWN_KID_MAX` | `60`, `1024` | Cuánto se recuerda un `kid` confirmado ausente y cuántos se guardan. |
| `AUTH_PROVIDER` | vacío | `clerk` activa `ClerkJWTValidator`; vacío o `keycloak`, el validador Keycloak. |
| `CLERK_BASE_ROLES` | `estudiante,docente` | Roles que recibe toda cuenta Clerk. |
| `DOCENTE_POR_MEMBRESIA` | `false` | ANV5-AUTH-001. `true`: `docente` deja de ser rol base y lo recibe solo quien tiene una asignación vigente en `usuarios_comision`. Solo con `AUTH_PROVIDER=clerk`. Prender siguiendo el plan de §4. |
| `INTERNAL_SERVICE_TOKEN` | vacío | Token de plataforma con el que el gateway le pregunta la membresía al academic-service. El mismo valor que en el academic-service. Fuera de desarrollo, obligatorio si `DOCENTE_POR_MEMBRESIA=true` (el gateway no arranca sin él). |
| `DOCENTE_MEMBRESIA_CACHE_TTL` | `60` | Segundos que vale la respuesta guardada por usuario. |
| `DOCENTE_MEMBRESIA_STALE` | `120` | Segundos, pasado el vencimiento, en que una respuesta guardada se puede usar si el academic-service no contesta. `0`: nunca. |
| `DOCENTE_MEMBRESIA_CACHE_MAX` | `20000` | Entradas de la caché (descarta la más vieja). |
| `DOCENTE_MEMBRESIA_TIMEOUT` | `2.0` | Timeout del pedido al academic-service, en segundos. |
| `DOCENTE_MEMBRESIA_PAUSA_TRAS_FALLO` | `5.0` | Segundos sin volver a preguntar después de un fallo. |
| `CLERK_ADMIN_EMAILS` | vacío | CSV de emails que suman `superadmin,docente_admin`, si el email está verificado. |
| `JWT_EMAIL_VERIFIED_CLAIM` | `email_verified` | Nombre del claim booleano que dice si el email del token está verificado. |
| `EMAIL_VERIFIED_REQUIRED` | `false` | Qué pasa si el claim falta: `false`, el email vale como antes (con WARNING); `true`, el token sin email verificado recibe 401. Prender después de agregar el claim en Clerk. |
| `DEV_TRUST_HEADERS` | `false` | Acepta `X-*` sin token. **Nunca en producción**: habilita impersonación. |
| `ENABLE_DOCS` | `false` | Expone `/docs`, `/redoc`, `/openapi.json`. |
| `GATEWAY_SHARED_SECRET` | vacío | Secreto HMAC para firmar los headers de identidad. |
| `GATEWAY_EMIT_LEGACY_SIGNATURE` | `true` | Transición de la firma: además de la versión 2 (`X-Gateway-Signature-V2`) manda la vieja en `X-Gateway-Signature`. Se apaga al final, después de `GATEWAY_SIGNATURE_ACCEPT_LEGACY=false` en los servicios. |
| `DEMO_USER_ID`, `DEMO_TENANT_ID`, `DEMO_USER_EMAIL`, `DEMO_USER_ROLES`, `DEMO_USER_REALM` | estudiante 1 del seed, tenant `aaaaaaaa-…`, `alumno@demo-uni.edu`, `estudiante`, `demo_uni` | Identidad de respaldo en modo `DEV_TRUST_HEADERS` (en Clerk, `DEMO_TENANT_ID` es además el tenant fijo). |

## 7. Invariantes y gotchas

- **Único source of truth de identidad**: los servicios internos leen `X-Tenant-Id`, `X-User-Id`, `X-User-Roles` (plural) y no re-verifican el token. El `X-Tenant-Id` es el que cada servicio usa para `SET LOCAL app.current_tenant` (RLS, [ADR-001](../adr/001-multi-tenancy-rls.md)).
- **Con Clerk toda cuenta trae `estudiante,docente`**: el rol no distingue alumno de docente. Esa distinción la hacen los servicios por membresía (`usuarios_comision`, `inscripciones`). No agregues permisos que dependan solo del rol `docente`. Con `DOCENTE_POR_MEMBRESIA=true` el rol `docente` pasa a significar «tiene alguna asignación vigente»: sigue sin decir de qué comisión, así que la regla no cambia.
- **`DEV_TRUST_HEADERS` viene apagado**: en dev local sin proveedor de identidad hay que prenderlo a mano o todo request sin Bearer da 401, incluida la suite smoke.
- **`127.0.0.1` explícito** en las URLs de servicios (no `localhost`): en Windows `localhost` resuelve primero a IPv6 y puede caer en un contenedor ajeno.
- **Sin circuit breaker ni retry**: si un servicio cae, el error se propaga tal cual.
- **El rate limit por usuario es en memoria**: con varias réplicas, cada una cuenta por separado.

## 8. Correr y testear

```bash
# Desde la raíz del repo (pydantic_settings lee .env del CWD)
ENVIRONMENT=development DEV_TRUST_HEADERS=true uv run uvicorn api_gateway.main:app --host 127.0.0.1 --port 8000 --reload
curl http://127.0.0.1:8000/health/live

uv run pytest apps/api-gateway/tests -v
```

Tests en [`tests/unit/`](../../apps/api-gateway/tests/unit/): validadores JWT (`test_jwt_validator.py`, `test_clerk_roles_de_produccion.py`), refresco acotado del JWKS, límite por IP y tope de cuerpo (`test_anv5_gw_002.py`), firma HMAC (`test_jwt_middleware_signature.py`), rate limit, streaming SSE del proxy (`test_proxy_streaming.py`), readiness y presencia de prefijos en el `ROUTE_MAP`.

## 9. Archivos clave

- [`apps/api-gateway/src/api_gateway/main.py`](../../apps/api-gateway/src/api_gateway/main.py): ensamblado de middlewares y routers.
- [`apps/api-gateway/src/api_gateway/config.py`](../../apps/api-gateway/src/api_gateway/config.py): settings.
- [`apps/api-gateway/src/api_gateway/routes/proxy.py`](../../apps/api-gateway/src/api_gateway/routes/proxy.py): `ROUTE_MAP`, `LONG_RUNNING_ROUTES`, proxy.
- [`apps/api-gateway/src/api_gateway/middleware/jwt_auth.py`](../../apps/api-gateway/src/api_gateway/middleware/jwt_auth.py): reescritura y firma de headers.
- [`apps/api-gateway/src/api_gateway/services/jwt_validator.py`](../../apps/api-gateway/src/api_gateway/services/jwt_validator.py): validadores Keycloak y Clerk.
- [`apps/api-gateway/src/api_gateway/services/membresia_docente.py`](../../apps/api-gateway/src/api_gateway/services/membresia_docente.py): consulta y caché de la membresía docente (`DOCENTE_POR_MEMBRESIA`).
- [`apps/api-gateway/src/api_gateway/services/rate_limit.py`](../../apps/api-gateway/src/api_gateway/services/rate_limit.py) y [`middleware/user_rate_limit.py`](../../apps/api-gateway/src/api_gateway/middleware/user_rate_limit.py): rate limit.
- [`apps/api-gateway/src/api_gateway/routes/health.py`](../../apps/api-gateway/src/api_gateway/routes/health.py): health.
