# Runbook: un usuario de Redis por servicio

Hallazgo: ANV5-CTR-002. **Estado: propuesto, sin aplicar.** Este documento es el inventario y la plantilla; ningún servicio cambió su conexión y los comandos de abajo no se probaron contra un Redis real. Hay que validarlos en un entorno de prueba antes de producción.

## Por qué

Hoy Redis tiene una sola contraseña (`REDIS_PASSWORD`) y ninguna ACL. Cualquier proceso que la tenga puede escribir en `ctr.p*` (eventos del CTR), en `attestation.requests` (pedidos de firma) y en las claves de sesión del tutor. El MAC de los pedidos de attestation y el cotejo del tenant en el worker acotan el daño; la ACL lo corta antes, en el bus.

Una ACL de Redis limita comandos y patrones de clave. **No limita la base lógica**: los patrones valen igual en la base 0 que en la 4. Por eso el aislamiento se apoya en los prefijos de las claves y no en el número de base.

## Inventario (recorrido del código, 2026-12-28)

| Servicio | Variable de conexión | Claves y streams | Operaciones |
|---|---|---|---|
| ctr-service (HTTP) | `REDIS_URL` | `ctr.p0` … `ctr.p7` | `XADD` (`services/producer.py`) |
| | | `ctr:worker:heartbeat:*` | `MGET` (`routes/health.py`) |
| ctr-worker-0..7 | `REDIS_URL` | `ctr.p0` … `ctr.p7` | `XGROUP CREATE`, `XREADGROUP`, `XAUTOCLAIM`, `XACK`, `XPENDING` |
| | | `ctr.dead` | `XADD` |
| | | `attestation.requests` | `XADD` (`services/attestation_producer.py`) |
| | | `ctr:worker:heartbeat:*` | `SET` con TTL |
| | | `tutor:seq:*` | `SET` con TTL (repone el contador tras una DLQ) |
| | | `tutor:session:*` | `DEL` (solo si no pudo reponer el contador) |
| integrity-attestation-service (consumer) | `REDIS_URL` | `attestation.requests` | `XGROUP CREATE`, `XREADGROUP`, `XACK`, `XPENDING` |
| | | `attestation.dead` | `XADD` |
| tutor-service | `REDIS_URL` | `tutor:session:*`, `tutor:seq:*`, `tutor:seen:*`, `tutor:abandono:*`, `tutor:distraction:*` | `GET`, `SET`, `SETEX`, `DEL`, `INCR`, `DECR`, `EXPIRE`, `HGET`, `HSET`, `SCAN`, `WATCH`/`MULTI`/`EXEC` (`services/session.py`) |
| | | `tutor:overuse:*` | `ZADD`, `ZRANGEBYSCORE`, `EXPIRE` (`services/guardrails.py`) |
| | | `tutor:msg_rate:*` | `INCR`, `EXPIRE` (`routes/episodes.py`) |
| ai-gateway | `REDIS_URL` | `aigw:budget:*` | `GET`, `SET`, `EXISTS`, `INCRBYFLOAT`, `EXPIRE` |
| | | `aigw:cache:*` | `GET`, `SETEX` |
| api-gateway | `RATE_LIMIT_REDIS_URL` | `ratelimit:*` | `INCR`, `EXPIRE`, `TTL` |
| academic-service | `RATE_LIMIT_REDIS_URL` | `ratelimit:invite_join:*` | `INCR`, `GET`, `EXPIRE`, `TTL` |
| | | `academic:gen-ia:*` | `INCR`, `DECR`, `EXPIRE`, `TTL`, `MULTI`/`EXEC` |
| execution-service | `REDIS_URL` | `exec:run:*` | `GET`, `SET` con TTL |
| | | `exec:quota:*`, `exec:quota-correccion:*`, `exec:activas:*`, `exec:activas-correccion:*` | `INCR`, `INCRBY`, `DECR`, `EXPIRE`, `DEL`, `MULTI`/`EXEC` |
| classifier-service | `REDIS_URL` | ninguna | solo `PING` del health |
| evaluation-service, analytics-service, content-service, governance-service | no usan Redis | | |

Notas del recorrido:

- **El tutor-service no escribe en `ctr.p*`**: manda los eventos por HTTP al ctr-service, que es el único que hace `XADD` en esos streams. Los workers solo los leen.
- El ctr-service HTTP y los workers hoy comparten imagen y `REDIS_URL`. Para separarlos hay que darles URLs distintas en el despliegue (la ACL de abajo los trata como dos usuarios).
- Los workers escriben dos claves que son del tutor (`tutor:seq:*` y `tutor:session:*`). Es deliberado y está documentado en `partition_worker.py`.
- `infrastructure/docker-compose.prod.yml` no declara `REDIS_URL` para execution-service ni `RATE_LIMIT_REDIS_URL` para academic-service. Antes de aplicar la ACL hay que confirmar de dónde toman la conexión en producción.
- Todos los servicios hacen `PING` (health y `health_check_interval`), y el cliente manda `AUTH`, `SELECT` y `CLIENT SETINFO` al conectar.

## Usuarios propuestos

Sin contraseñas: cada usuario toma la suya de la variable indicada, que no se escribe en ningún archivo del repo. `CONEXION` abrevia los comandos que necesita cualquier cliente.

```
# CONEXION = +auth +hello +select +ping +client|setinfo +client|setname

ACL SETUSER ctr-http on >$CTR_HTTP_REDIS_PASSWORD resetkeys -@all CONEXION \
    %W~ctr.p* %R~ctr:worker:heartbeat:* +xadd +mget

ACL SETUSER ctr-worker on >$CTR_WORKER_REDIS_PASSWORD resetkeys -@all CONEXION \
    ~ctr.p* %W~ctr.dead %W~attestation.requests %W~ctr:worker:heartbeat:* \
    %W~tutor:seq:* %W~tutor:session:* \
    +xgroup|create +xreadgroup +xautoclaim +xack +xpending +xadd +set +del

ACL SETUSER attestation on >$ATTESTATION_REDIS_PASSWORD resetkeys -@all CONEXION \
    ~attestation.requests %W~attestation.dead \
    +xgroup|create +xreadgroup +xack +xpending +xadd

ACL SETUSER tutor on >$TUTOR_REDIS_PASSWORD resetkeys -@all CONEXION \
    ~tutor:* +get +set +setex +del +incr +decr +expire +hget +hset +scan \
    +zadd +zrangebyscore +watch +unwatch +multi +exec +discard

ACL SETUSER ai-gateway on >$AIGW_REDIS_PASSWORD resetkeys -@all CONEXION \
    ~aigw:* +get +set +setex +exists +incrbyfloat +expire

ACL SETUSER api-gateway on >$API_GATEWAY_REDIS_PASSWORD resetkeys -@all CONEXION \
    ~ratelimit:* +incr +expire +ttl

ACL SETUSER academic on >$ACADEMIC_REDIS_PASSWORD resetkeys -@all CONEXION \
    ~ratelimit:invite_join:* ~academic:gen-ia:* \
    +incr +decr +get +expire +ttl +multi +exec +discard

ACL SETUSER execution on >$EXECUTION_REDIS_PASSWORD resetkeys -@all CONEXION \
    ~exec:* +get +set +del +incr +incrby +decr +expire +multi +exec +discard

ACL SETUSER classifier on >$CLASSIFIER_REDIS_PASSWORD resetkeys -@all CONEXION

ACL SETUSER default off
```

Lo que consigue: solo `ctr-http` escribe en `ctr.p*`, solo `ctr-worker` escribe en `attestation.requests`, solo `attestation` lo consume, y ningún otro servicio alcanza las claves `tutor:*`.

Lo que no consigue: `api-gateway` y `academic` comparten el prefijo `ratelimit:` (el del academic es `ratelimit:invite_join:`), así que el api-gateway puede tocar los contadores de canje de código. Separarlo pide renombrar un prefijo, que es un cambio de código aparte. `SCAN` no se filtra por patrón de clave: el tutor ve los nombres de todas las claves, no su contenido.

## Variables nuevas (por nombre)

`CTR_HTTP_REDIS_PASSWORD`, `CTR_WORKER_REDIS_PASSWORD`, `ATTESTATION_REDIS_PASSWORD`, `TUTOR_REDIS_PASSWORD`, `AIGW_REDIS_PASSWORD`, `API_GATEWAY_REDIS_PASSWORD`, `ACADEMIC_REDIS_PASSWORD`, `EXECUTION_REDIS_PASSWORD`, `CLASSIFIER_REDIS_PASSWORD`. Cada `REDIS_URL` pasa de `redis://:<clave>@host:6379/N` a `redis://<usuario>:<clave>@host:6379/N`. No hace falta tocar código: los servicios ya toman la URL entera de su variable.

## Cómo aplicarlo (pendiente)

1. Probar los comandos en un Redis 7 de prueba: levantar cada servicio con su usuario y correr su suite y el smoke. Un comando que falte aparece como `NOPERM` en el log del servicio; `ACL LOG` en Redis dice cuál.
2. Cargar los usuarios en producción con `default` todavía activo (los servicios siguen entrando con la contraseña de siempre). Persistirlos con un `aclfile` montado en el contenedor de Redis, fuera del repositorio.
3. Cambiar la URL de un servicio por vez y reiniciarlo, empezando por el consumer de attestation y los `ctr-worker-*`. Mirar `ACL LOG` después de cada uno.
4. Cuando todos entren con su usuario, `ACL SETUSER default off` y rotar `REDIS_PASSWORD`.
5. Vuelta atrás: `ACL SETUSER default on` y restaurar la URL anterior del servicio afectado.
