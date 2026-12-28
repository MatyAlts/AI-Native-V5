# Runbook: un rol de base por servicio

Hallazgo: ANV5-DB-001. Decisión: [ADR-003](../adr/003-separacion-bases-logicas.md), update del 2026-12-27.

## Qué es

Cada servicio entra a Postgres con su propio rol (`svc_*`), que no es superusuario, no es dueño de ninguna tabla y no tiene `BYPASSRLS`. Así el aislamiento por tenant ([ADR-001](../adr/001-multi-tenancy-rls.md)) se le aplica siempre, y un servicio solo alcanza las tablas que usa.

| Rol | Servicio | Permisos |
|---|---|---|
| `svc_academic` | academic-service | Lee y escribe `academic_main` |
| `svc_evaluation` | evaluation-service | Lee y escribe `academic_main` |
| `svc_ctr` | ctr-service y sus 8 workers | Lee y escribe `ctr_store` (en `events` solo lee e inserta); lee `usuarios_comision` de `academic_main` |
| `svc_classifier` | classifier-service | Lee y escribe `classifier_db`; lee `usuarios_comision` de `academic_main` |
| `svc_content` | content-service | Lee y escribe `content_db` |
| `svc_analytics` | analytics-service | Solo lee `academic_main`, `ctr_store` y `classifier_db` |
| `svc_aigateway` | ai-gateway | Solo `byok_keys` y `byok_keys_usage` de `academic_main` |

Los crea [`infrastructure/postgres/roles-de-servicio.sql`](../../infrastructure/postgres/roles-de-servicio.sql) y los verifica [`scripts/check-roles-de-servicio.py`](../../scripts/check-roles-de-servicio.py). El smoke E2E del CI arranca todos los servicios con estos roles.

## Quién migra

Un rol de servicio no puede crear ni alterar tablas. Las migraciones usan otra credencial:

| Variable | La leen |
|---|---|
| `ACADEMIC_MIGRATION_DB_URL` | academic-service, evaluation-service |
| `CTR_MIGRATION_DB_URL` | ctr-service y sus workers |
| `CLASSIFIER_MIGRATION_DB_URL` | classifier-service |
| `CONTENT_MIGRATION_DB_URL` | content-service |

En `infrastructure/docker-compose.prod.yml` las cuatro apuntan al usuario `postgres` (`POSTGRES_PASSWORD`), y las URLs de cada servicio a su rol con `SVC_*_DB_PASSWORD`. Qué variable lleva cada servicio: [EASYPANEL-DEPLOY.md, §5.9](../EASYPANEL-DEPLOY.md#59-base-de-datos-un-rol-por-servicio).

Si la variable no está, la migración usa la URL del servicio (`ACADEMIC_DB_URL`, `CTR_DB_URL`, etc.), como antes. Los cinco servicios migran al arrancar: **un servicio que ya entra con su rol `svc_*` necesita la variable de migración**, o la próxima migración falla por falta de permisos. Con la base ya al día, `alembic upgrade head` solo lee y pasa igual.

## Despliegue

Cada paso se puede hacer por separado y volver atrás.

### 1. Crear los roles

No cambia nada para los servicios en marcha: siguen entrando con su URL de siempre.

1. Backup verificado.
2. Generar siete contraseñas (`openssl rand -hex 24`) y guardarlas en el gestor de secretos.
3. Como el rol que migra, con las cuatro bases ya migradas:

```bash
SVC_ACADEMIC_DB_PASSWORD=... SVC_EVALUATION_DB_PASSWORD=... SVC_CTR_DB_PASSWORD=... \
SVC_CLASSIFIER_DB_PASSWORD=... SVC_CONTENT_DB_PASSWORD=... SVC_ANALYTICS_DB_PASSWORD=... \
SVC_AIGATEWAY_DB_PASSWORD=... \
  psql -v ON_ERROR_STOP=1 -U postgres -f infrastructure/postgres/roles-de-servicio.sql
```

   Sin las siete variables el script corta con error antes de tocar nada. Se puede volver a correr: vuelve a fijar contraseñas y permisos. Las contraseñas viajan dentro de un `ALTER ROLE`: con `log_statement` en `ddl` o `all` quedan en el log de Postgres.

4. Verificar:

```bash
uv run python scripts/check-roles-de-servicio.py --dsn postgresql://postgres:<clave>@<host>:5432
```

   Tiene que terminar en `[OK]`.

### 2. Cargar la URL de migración

En cada servicio que migra, cargar su `*_MIGRATION_DB_URL` con la credencial que migra hoy. No cambia el comportamiento hasta el paso 3.

### 3. Cambiar un servicio por vez

Orden sugerido, de menor a mayor riesgo: analytics (solo lee), ai-gateway, content, classifier, evaluation, academic, y el ctr-service con sus workers al final.

Para cada uno:

1. Cambiar sus URLs de base al rol `svc_*` que le toca (misma base, otro usuario y contraseña).
2. Desplegar y mirar el log de arranque.
3. Probar lo que ese servicio hace. Buscar `permission denied` en su log: es una tabla que le falta en `roles-de-servicio.sql`.
4. En la base, confirmar con qué rol entra:

```sql
SELECT datname, usename, count(*) FROM pg_stat_activity
WHERE datname IS NOT NULL GROUP BY 1, 2 ORDER BY 1, 2;
```

**Volver atrás:** restaurar la URL anterior y desplegar. Los roles nuevos pueden quedar creados.

### 4. Cerrar la entrada por defecto

Recién cuando todos los servicios entran con su rol, y sabiendo qué otros roles se conectan (backups, lectores). Las consultas están en [Pendiente de cierre en producción](#pendiente-de-cierre-en-producción), paso 1.

## Pendiente de cierre en producción

Al 2026-12-28 los siete servicios de producción entran con su rol `svc_*` y migran con otra credencial. Quedan cuatro pasos. Los hace la persona, en este orden, como el rol administrador de la base. Ninguno necesita desplegar.

### 1. Cerrar `CONNECT` de `PUBLIC` en las cuatro bases

Hoy cualquier rol con login entra a cualquiera de las cuatro bases, porque Postgres le da `CONNECT` a `PUBLIC` por defecto. Adentro no puede leer nada sin permisos, pero un rol de servicio no tiene por qué llegar a una base que no usa.

a. Quién tiene `CONNECT` hoy, base por base (`PUBLIC` incluido):

```sql
SELECT d.datname AS base,
       CASE WHEN a.grantee = 0 THEN 'PUBLIC' ELSE pg_get_userbyid(a.grantee) END AS rol
FROM pg_database d
CROSS JOIN LATERAL aclexplode(coalesce(d.datacl, acldefault('d', d.datdba))) a
WHERE d.datname IN ('academic_main', 'ctr_store', 'classifier_db', 'content_db')
  AND a.privilege_type = 'CONNECT'
ORDER BY 1, 2;
```

b. Qué roles con login entran **solo** por `PUBLIC`, o sea, los que pierden la entrada con el `REVOKE` (los superusuarios no figuran: entran siempre):

```sql
SELECT d.datname AS base, r.rolname AS rol
FROM pg_database d
CROSS JOIN pg_roles r
WHERE d.datname IN ('academic_main', 'ctr_store', 'classifier_db', 'content_db')
  AND r.rolcanlogin
  AND NOT r.rolsuper
  AND NOT EXISTS (
      SELECT 1
      FROM aclexplode(coalesce(d.datacl, acldefault('d', d.datdba))) a
      WHERE a.privilege_type = 'CONNECT'
        AND a.grantee <> 0
        AND pg_has_role(r.oid, a.grantee, 'USAGE')
  )
ORDER BY 1, 2;
```

   Es esperable que aparezcan roles `svc_*` en bases que no les tocan (por ejemplo `svc_aigateway` en `content_db`) y los usuarios por base en las bases ajenas: esos tienen que perder la entrada. Para cualquier otro (el rol de backups, un lector de investigación), decidir fila por fila.

c. Quién está conectado ahora, para no dejar afuera a alguien que no se esperaba:

```sql
SELECT datname, usename, count(*) FROM pg_stat_activity
WHERE datname IS NOT NULL GROUP BY 1, 2 ORDER BY 1, 2;
```

d. Dar `CONNECT` explícito a cada rol de la consulta b que lo necesite, una línea por base y rol:

```sql
GRANT CONNECT ON DATABASE <base> TO <rol>;
```

e. Cerrar:

```sql
REVOKE CONNECT ON DATABASE academic_main, ctr_store, classifier_db, content_db FROM PUBLIC;
```

   No corta las sesiones abiertas: vale para las conexiones nuevas.

f. Verificar. La consulta a ya no muestra `PUBLIC`, y esta devuelve exactamente once filas, las de la tabla de arriba (`academic_main` seis, `ctr_store` dos, `classifier_db` dos, `content_db` una):

```sql
SELECT d.datname AS base, r.rolname AS rol
FROM pg_database d
CROSS JOIN pg_roles r
WHERE d.datname IN ('academic_main', 'ctr_store', 'classifier_db', 'content_db')
  AND r.rolname LIKE 'svc\_%'
  AND has_database_privilege(r.rolname, d.datname, 'CONNECT')
ORDER BY 1, 2;
```

   Después, mirar que los servicios sigan `ready` (`GET /health/ready`) y que no aparezca `permission denied for database` en sus logs.

**Volver atrás:**

```sql
GRANT CONNECT ON DATABASE academic_main, ctr_store, classifier_db, content_db TO PUBLIC;
```

### 2. Quitar las líneas de respaldo de los Environment

En el Environment de cada uno de los siete servicios quedaron, comentadas, las URLs anteriores (`#ROLLBACK_<VARIABLE>=...`) y en el classifier la variable retirada (`#RETIRADA_CTR_STORE_URL=...`). No entran al contenedor, pero conservan en el panel la credencial del administrador. Cuando haya pasado un tiempo sin problemas con los roles nuevos, borrarlas y guardar. Guardar no despliega.

Desde ese momento volver atrás deja de ser copiar una línea: es cargar de nuevo la URL anterior a mano.

### 3. Borrar la copia temporal del contenedor de Postgres

Antes del cambio se dejó en `/tmp/pre-db001/`, dentro del contenedor de Postgres, una copia de esquemas y datos y el archivo con las siete contraseñas de los roles. No es un backup: se pierde si el contenedor se recrea, y mientras exista es una copia sin cifrar de las bases.

Borrarla recién cuando se cumplan las dos cosas:

- las siete contraseñas están en el gestor de secretos;
- hay un backup real, cifrado y con restauración ensayada ([backups-y-restauracion.md](backups-y-restauracion.md)).

```bash
rm -rf /tmp/pre-db001
```

### 4. Correr el chequeo de roles contra producción

Hasta ahora los permisos de producción se verificaron con consultas equivalentes a mano. Falta correr el chequeo del repo, que es de solo lectura. Desde un lugar con red a la base, con la contraseña del administrador en el entorno y no en la línea de comandos:

```bash
read -rs PGPASSWORD && export PGPASSWORD
uv run python scripts/check-roles-de-servicio.py --dsn postgresql://postgres@<host>:5432
unset PGPASSWORD
```

Tiene que terminar en `[OK] 7 roles de servicio, <n> pares rol-tabla revisados`, con código de salida 0. Si lista diferencias, no corregir a mano: volver a correr `roles-de-servicio.sql` (paso 1 de Despliegue) y repetir el chequeo. El chequeo mira el `CONNECT` dado a cada rol, no el de `PUBLIC`: pasa igual antes y después del paso 1.

## Después de una restauración

`scripts/restore.sh` vuelve a aplicar `roles-de-servicio.sql` y corre este chequeo. El `REVOKE CONNECT ... FROM PUBLIC` (paso 1 de la sección anterior) y los permisos de roles que no son de servicio hay que repetirlos a mano: ver [backups-y-restauracion.md](backups-y-restauracion.md).

## Tablas nuevas

`roles-de-servicio.sql` deja permisos por defecto sobre las tablas que cree después **el rol que corrió el script**. Si una migración la corre otro rol, hay que volver a correr el script.

Un servicio que lee una tabla puntual de otra base (`usuarios_comision`, `byok_keys`) no recibe nada por defecto: si empieza a leer otra, se agrega a mano en `roles-de-servicio.sql` y en la tabla `ESPERADO` de `scripts/check-roles-de-servicio.py`, en el mismo cambio.

## Desarrollo local

Nada cambia por defecto: `scripts/dev-start-all.sh` usa las URLs del entorno. Para correr como el CI, crear los roles con el SQL de arriba y arrancar con `ROLES_DE_SERVICIO=1` y las siete `SVC_*_DB_PASSWORD` exportadas.
