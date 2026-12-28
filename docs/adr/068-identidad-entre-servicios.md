# ADR-068 — Identidad entre servicios: firma del gateway para usuarios, token interno para servicios

- **Estado**: Aceptado
- **Fecha**: 2026-12-28
- **Deciders**: Alberto Cortez, director de tesis
- **Tags**: seguridad, auth, servicios, multi-tenancy
- **Hallazgo**: ANV5-MT-001 (auditoría de seguridad de diciembre de 2026); relacionado con ANV5-AUTH-003 y ANV5-CTR-002

## Contexto y problema

Los servicios internos no validan el JWT: confían en los headers de identidad
(`X-User-Id`, `X-Tenant-Id`, `X-User-Email`, `X-User-Roles`). Eso vale solo si
pueden saber quién escribió esos headers. Hay dos emisores posibles:

1. El api-gateway, después de validar el token de una persona.
2. Otro servicio, que llama directo sin pasar por el gateway (el tutor al CTR,
   el classifier al CTR, el evaluation al execution, y así).

El mecanismo se armó por partes durante 2026 y nunca quedó escrito junto. Este
ADR describe lo que el código hace hoy, fija qué puede declarar cada emisor y
de dónde sale el tenant, y deja escrito hacia dónde va.

## Drivers de la decisión

- Un servicio expuesto por error en la red no debe aceptar headers escritos
  por un cliente.
- Una cuenta de servicio debe poder hacer solo lo que su servicio necesita.
- Con más de un tenant, ningún pedido entre servicios puede caer en un tenant
  "por defecto".
- No sumar infraestructura (malla de servicios, emisor de certificados) a un
  piloto sin administrador de sistemas dedicado.

## Opciones consideradas

### Opción A: mTLS entre servicios
Identidad fuerte por servicio, a nivel de transporte. Pide emitir y rotar
certificados y un proxy o malla que hoy no existe en el despliegue.

### Opción B: JWT de servicio de vida corta
Cada servicio obtiene un token firmado con su nombre y sus roles, que vence en
minutos. Pide un emisor y distribución de claves.

### Opción C: firma HMAC del gateway más un token interno compartido
Sin infraestructura nueva: dos secretos de entorno. El token interno prueba que
el pedido viene de adentro, pero no de qué servicio.

## Decisión

Opción elegida: **C como estado actual, con las reglas de abajo; A o B como
destino** cuando haya un segundo tenant o un despliegue con más de un host.

### 1. Pedidos de una persona: headers firmados por el gateway

- El gateway firma `user_id`, `tenant_id`, `roles` y un timestamp con
  HMAC-SHA256 (`X-Gateway-Signature`, `X-Gateway-Ts`), con el secreto
  `GATEWAY_SHARED_SECRET`. La firma vence a los 300 segundos
  (`platform_observability.gateway_trust`).
- Cada servicio la comprueba cuando `REQUIRE_GATEWAY_SIGNATURE` está prendido.
  Comprueba procedencia; no vuelve a validar identidad.
- El gateway descarta del pedido del cliente los headers de identidad, la
  firma y el token interno. Solo él los escribe.

### 2. Pedidos entre servicios: token interno

- Un servicio que llama directo a otro manda `X-Internal-Service-Token`
  (`INTERNAL_SERVICE_TOKEN`, hoy el mismo valor en todos los servicios) junto
  con los headers de identidad que declara.
- Quien recibe acepta la firma del gateway **o** el token interno.
- Hay rutas que solo aceptan el token: el proxy de LLM del ai-gateway
  (`/complete`, `/stream`, `/budget`) no acepta la firma del gateway
  (ANV5-AI-002).

### 3. Qué declara cada emisor

Un servicio declara una de dos identidades, y nada más:

- **La de la persona que originó el pedido**, reenviada tal cual. Es lo que
  corresponde cuando el otro servicio tiene que autorizar a esa persona.
- **Su propia cuenta de servicio**, con un `user_id` propio y un rol interno
  acotado. Es lo que corresponde cuando el servicio actúa por su cuenta.

| Emisor | Cuenta de servicio y rol interno | Para qué | Cuándo reenvía a la persona |
|---|---|---|---|
| tutor-service | `TUTOR_SERVICE_USER_ID`, rol `tutor_service` | Publicar eventos al CTR, leer TP y ejercicios, pedir retrieval y LLM | Al CTR va siempre con el rol `tutor_service`; en los eventos que origina el alumno el `X-User-Id` es el del alumno. La consulta de declaración pendiente al evaluation va con la identidad del alumno |
| classifier-service | `BARRIDO_SERVICE_USER_ID` y `ESTUDIO_LECTOR_SERVICE_USER_ID`, rol `classifier_worker` | Leer el CTR en el barrido y en el estudio de codificación | Clasificación al cierre: reenvía la identidad de quien pidió |
| execution-service | `EXECUTION_SERVICE_USER_ID`, rol `execution_service` | Leer el ejercicio completo, con los casos ocultos | Avisos al tutor con la identidad del alumno |
| evaluation-service | No tiene cuenta propia; agrega el rol interno `correccion_ia` a los roles de quien pide | Pedir al execution el cupo de la corrección con IA | Siempre |
| academic-service | Rol `academic_service` | Retrieval y LLM para los generadores | Nunca en esas llamadas |
| content-service | No tiene | | Siempre: consulta las comisiones de quien pide |

Reglas:

- Un rol interno no se puede obtener desde afuera: el gateway pisa
  `X-User-Roles` con los roles del token.
- Un rol interno habilita solo lo que su servicio necesita. No es un rol de
  supervisión del tenant (ADR-067).
- Un servicio nuevo que necesite una cuenta define un `user_id` y un rol
  propios. No reusa los de otro.
- Las rutas que solo usan servicios (`POST /api/v1/events` del CTR,
  `/api/v1/retrieve` del content) no están en el `ROUTE_MAP` del gateway.

### 4. De dónde sale el tenant

El tenant de un pedido entre servicios es el del pedido que lo originó. Nunca
un valor por defecto.

| Quién llama | De dónde toma el tenant |
|---|---|
| Un servicio dentro de un pedido de usuario | De la identidad de ese pedido (`user.tenant_id`) |
| Workers del tutor (abandono, distracción) | Del estado de sesión del episodio, que lo guardó al abrirlo |
| Worker de particiones del CTR | Del episodio guardado. El tenant del mensaje solo vale para el primer evento, que funda el episodio; después, un mensaje con otro tenant se rechaza (ANV5-CTR-002) |
| Worker de exports del analytics | Del job, que lo guardó al encolarlo |
| Reconciliador del evaluation | De las filas `correcciones_ia` pendientes |
| Barrido del classifier | De `BARRIDO_TENANT_IDS` y de los tenants que hicieron un pedido en el proceso |
| `integrity_checker` del CTR | De `--tenant-ids` |

El único tenant de configuración es el del api-gateway (ADR-056), y es el que
hay que reemplazar por un claim del token antes del segundo tenant.

Quien recibe compara: si un pedido trae un `tenant_id` en el cuerpo o en la
ruta, tiene que coincidir con el de la identidad, sin excepción por rol.
`POST /api/v1/events` del ctr-service ya no exceptúa a `superadmin`.

```mermaid
flowchart LR
    P[Persona] -->|JWT| G[api-gateway]
    G -->|headers de identidad + firma HMAC| S1[Servicio A]
    S1 -->|identidad reenviada o cuenta de servicio + token interno| S2[Servicio B]
    S2 -->|tenant de la identidad| DB[(Base con RLS)]
```

### 5. Camino futuro

En este orden, y cada paso con su propio cambio:

1. **Token por servicio.** Un secreto distinto por emisor. Quien recibe sabe
   qué servicio llama y acepta solo los roles internos que ese emisor puede
   declarar: el token del tutor no sirve para declarar `classifier_worker`.
2. **Tenant atado al pedido.** El pedido entre servicios lleva una prueba del
   tenant original (la firma del gateway reenviada, o un token derivado), para
   que un servicio comprometido no pueda elegir el tenant.
3. **mTLS o JWT de servicio de vida corta**, cuando el despliegue tenga más de
   un host o un emisor de identidades.

## Consecuencias

### Positivas
- Queda escrito qué headers puede confiar un servicio y por qué.
- Cada cuenta de servicio tiene un rol que no sirve para otra cosa.
- El tenant de un pedido interno tiene un origen declarado en cada caso.

### Negativas / trade-offs
- El token interno es uno solo: quien lo tiene puede declarar cualquier
  identidad, cualquier rol interno y cualquier tenant (ANV5-AUTH-003). Con un
  tenant el daño queda dentro de la institución; con dos, cruza. Por eso el
  paso 1 del camino futuro es requisito del segundo tenant.
- En el primer evento de un episodio el worker del CTR todavía toma el tenant
  del mensaje de Redis: quien escribe en el bus elige en qué tenant nace un
  episodio nuevo. Para un episodio que ya existe eso quedó cerrado
  (ANV5-CTR-002).
- La comprobación de la firma depende de `REQUIRE_GATEWAY_SIGNATURE`, que es
  una variable por servicio.
- El barrido del classifier necesita que alguien agregue el tenant nuevo a
  `BARRIDO_TENANT_IDS`.

### Neutras
- El estado de sesión del tutor compara el dueño del episodio y no el tenant,
  porque un `user_id` pertenece a un solo tenant. Si eso dejara de ser cierto,
  hay que comparar también el tenant.

## Referencias

- `packages/observability/src/platform_observability/gateway_trust.py`.
- `apps/api-gateway/src/api_gateway/middleware/jwt_auth.py` y `routes/proxy.py`.
- ADR-056 (tenant fijo), ADR-067 (dónde se autoriza), ADR-069 (ancla externa).

## Actualización 2026-12-28: token por servicio y firma exigida por defecto (ANV5-AUTH-003)

Se implementó el paso 1 del camino futuro y se cambió el valor por defecto de
la comprobación de la firma. El resto del ADR sigue vigente; cambian estos
puntos:

- **Token por servicio emisor.** Cada servicio que llama a otro puede tener su
  token (`INTERNAL_SERVICE_TOKEN_<EMISOR>`: academic, classifier, content,
  evaluation, execution, tutor) y manda su nombre en
  `X-Internal-Service-Name`. Quien recibe compara contra el token de ese
  emisor y aplica una tabla escrita en código
  (`platform_observability.identidad_servicios.EMISORES_ACEPTADOS`), que es la
  tabla de la sección 3 vuelta control: qué emisores acepta cada servicio y qué
  roles puede declarar cada uno. Un rol fuera de la tabla da 403. El token del
  tutor ya no sirve para declarar `classifier_worker`.
- **Compatibilidad.** Sin tokens por servicio todo se compara contra
  `INTERNAL_SERVICE_TOKEN`, como antes, y el servicio deja un WARNING al
  arrancar. `INTERNAL_TOKEN_SOLO_POR_SERVICIO=true` deja de aceptar el token
  compartido. Mientras esté en `false`, lo que dice la sección «Negativas»
  sobre el token único sigue siendo cierto.
- **Firma del gateway.** `REQUIRE_GATEWAY_SIGNATURE` sin declarar es
  automático: se exige cuando el servicio tiene `GATEWAY_SHARED_SECRET` y el
  entorno no es de desarrollo. Declarada, manda ella. Un servicio fuera de
  desarrollo sin el secreto arranca con un WARNING, o no arranca con
  `GATEWAY_SIGNATURE_STRICT_STARTUP=true`.
- **Qué sigue abierto.** Un emisor que reenvía usuarios puede declarar la
  identidad de cualquier persona y elegir el tenant ante sus receptores (paso
  2 del camino futuro). Los servicios que tienen `GATEWAY_SHARED_SECRET` pueden
  firmar como el gateway; el classifier lo hace para leer el CTR. La
  comprobación de roles no mira el `user_id` declarado. mTLS o JWT de servicio
  de vida corta (paso 3) no se implementaron.

El plan de activación está en `docs/servicios/api-gateway.md`, sección
«Identidad entre servicios».
