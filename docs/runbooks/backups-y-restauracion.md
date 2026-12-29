# Runbook: backups cifrados, restauración y ensayo trimestral

Hallazgo: ANV5-INFRA-003. Scripts: [`scripts/backup.sh`](../../scripts/backup.sh), [`scripts/restore.sh`](../../scripts/restore.sh), [`scripts/ensayo-restauracion.sh`](../../scripts/ensayo-restauracion.sh).

## Estado

En producción **no hay backup configurado** al 2026-12-28. Este runbook y los scripts dejan todo listo; activarlo lo hace quien opera el servidor (sección "Activar el backup"). Un backup que nunca se restauró no cuenta: el primer ensayo (sección "Ensayo trimestral") es parte de la activación.

```mermaid
flowchart LR
    A[pg_dump con backup_user] --> B[age cifra con clave publica]
    B --> C[destino local: .age y manifiesto]
    C --> D[copia remota]
    D --> E[restore.sh: checksum y descifrado]
    E --> F[pg_restore]
    F --> G[config por base y roles-de-servicio.sql]
    G --> H[check-roles, check-rls, triggers de events]
```

## Qué garantiza cada script

`backup.sh`:

- Cifra cada archivo con `age` antes de dejarlo en el destino y de subirlo. Lo que está en claro vive en una carpeta de trabajo que se borra al salir, también si falla.
- Sin `BACKUP_AGE_RECIPIENT` o sin el binario `age` termina con error (exit 2) antes de volcar nada.
- Si `pg_dump` falla, el volcado sale vacío o no es un archivo custom de `pg_dump`, termina con error y no sube nada.
- A la copia remota solo viajan los `.age` y los manifiestos.
- Guarda, además de las cuatro bases, la configuración por base (`ALTER DATABASE ... SET`), que `pg_dump` no incluye.
- `BACKUP_SIN_CIFRAR=solo-desarrollo-local` es la única forma de pedir un backup en claro. Avisa por stderr y es incompatible con `REMOTE_BACKUP_URL`.

`restore.sh`:

- Comprueba variables, herramientas y checksums antes de borrar nada.
- No restaura encima de una base con tablas sin `--sobre-datos` (exit 4).
- Después de restaurar repone la configuración por base, aplica `infrastructure/postgres/roles-de-servicio.sql` y corre `check-roles-de-servicio.py`, `check-rls.py --runtime --strict` y la verificación de los triggers de `events`. Si alguno falla termina con exit 5.

## Las claves de age

`age` cifra con clave pública: el servidor conoce solo el destinatario y no puede descifrar sus propios backups.

1. En una máquina de quien custodia la clave (no en el servidor): `age-keygen -o backup-identidad.txt`. El comando imprime la clave pública (`age1...`).
2. El archivo `backup-identidad.txt` es la clave privada. Va al gestor de secretos y a una segunda copia fuera de línea. **Perderla es perder todos los backups.**
3. La clave pública va a `BACKUP_AGE_RECIPIENT` en el servidor. Admite varias separadas por espacio: conviene un segundo custodio con su propio par.
4. Para rotar: generar otro par y cambiar `BACKUP_AGE_RECIPIENT`. Los backups viejos siguen necesitando la clave vieja hasta que venza su retención.

## El rol de backup

Las tablas con `tenant_id` tienen RLS forzado. `pg_dump` desactiva `row_security` para no volcar de menos, y Postgres le responde con error a un rol que no puede saltear el RLS. Por eso `pg_read_all_data` solo no alcanza: el rol necesita `BYPASSRLS`.

```sql
CREATE ROLE backup_user LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE BYPASSRLS PASSWORD '<clave>';
GRANT CONNECT ON DATABASE academic_main, ctr_store, classifier_db, content_db TO backup_user;
GRANT pg_read_all_data TO backup_user;
```

- `backup_user` lee los datos de todos los tenants. Su contraseña se custodia como la de `postgres`: gestor de secretos, archivo de entorno con modo 600, nunca en el repo.
- No es un rol de servicio: ningún servicio entra con él.
- `backup.sh` comprueba el atributo al empezar y corta con un mensaje claro si falta.
- Probado el 2026-12-29 en local, con datos de prueba: con `BYPASSRLS` vuelca todas las filas; sin él, `backup.sh` corta. Falta confirmarlo con un backup de producción, que es el primer ensayo del registro.

## Activar el backup

1. Instalar `age` donde corre el script (paquete `age` en Debian, Ubuntu y Alpine) y `aws` o `rclone` para la copia remota.
2. Crear el rol de backup (arriba) y generar las claves de age.
3. Cargar las variables: `PG_HOST`, `PG_PORT`, `PG_BACKUP_USER`, `PG_BACKUP_PASSWORD`, `BACKUP_AGE_RECIPIENT`, `REMOTE_BACKUP_URL`, y las de Redis, MinIO y attestations que correspondan.
4. Programarlo: en EasyPanel, con el contenedor de la sección siguiente. En un host con systemd, con las units de [`infrastructure/systemd/README.md`](../../infrastructure/systemd/README.md).
5. Correrlo una vez a mano y hacer el primer ensayo de restauración.

Verificación después de activarlo:

- Sin `BACKUP_AGE_RECIPIENT`, `bash scripts/backup.sh` termina con exit 2 y no aparece ningún archivo nuevo en el destino remoto.
- Con la variable cargada, en el destino remoto hay solo archivos `.age` y `manifest-*.txt`, y `age -d -i backup-identidad.txt <archivo>.age` hecho en la máquina del custodio devuelve un archivo que empieza con `PGDMP`.

## El contenedor diario (EasyPanel)

[`scripts/backup-cron/`](../../scripts/backup-cron/) arma una imagen con cron, `backup.sh` y la retención. Todos los días a las 03:00 (hora de Buenos Aires) hace una corrida y escribe en el log una línea de resultado.

### Crear el servicio

1. App nueva desde el repo. Contexto de build: la raíz. Dockerfile: `scripts/backup-cron/Dockerfile`. **Una sola réplica**, sin dominio ni puerto.
2. Volumen persistente montado en `/var/backups/platform`.
3. Variables:

| Variable | Valor |
|---|---|
| `PG_HOST`, `PG_BACKUP_PASSWORD` | Host interno de Postgres y contraseña de `backup_user`. Obligatorias. |
| `BACKUP_AGE_RECIPIENT` | Clave **pública** (`age1...`). Obligatoria. |
| `REMOTE_BACKUP_URL` | `rclone:r2:<bucket>/<carpeta>`. Sin copia remota hay que pedirlo: `BACKUP_SOLO_LOCAL=si`. |
| `RCLONE_CONFIG_R2_*` | Para Cloudflare R2: `TYPE=s3`, `PROVIDER=Cloudflare`, `ACCESS_KEY_ID`, `SECRET_ACCESS_KEY`, `ENDPOINT=https://<cuenta>.r2.cloudflarestorage.com`, `REGION=auto`, `NO_CHECK_BUCKET=true` (sin esto último, un bucket mal escrito se crea solo). |
| `MINIO_HOST`, `MINIO_ACCESS_KEY`, `MINIO_SECRET_KEY` | `host:puerto`, sin `http://`. Sin las claves no se copia MinIO. `MINIO_BUCKETS` si no son los default. |
| `REDIS_HOST`, `REDIS_PASSWORD` | Sin `REDIS_HOST` no se copia Redis. No hace falta montar su volumen: el snapshot se baja por la red. |
| `BACKUP_CRON`, `BACKUP_RETENCION`, `TZ`, `BACKUP_TIMEOUT_SEGUNDOS` | Opcionales. Default: `0 3 * * *`, 30 copias, `America/Argentina/Buenos_Aires`, 3600. |

El token de R2 tiene que estar limitado a ese bucket y poder leer, escribir, listar y borrar: la retención borra.

Si falta algo, el contenedor no arranca y el log dice qué. Si arranca bien, muestra `[backup] programado: ...`.

### Comprobar que funciona

1. En la consola del servicio: `correr-backup`. Tiene que terminar en `[backup] RESULTADO OK codigo=0 ... incluye=bases+minio+redis ... remotas=1`.
2. En el bucket, dentro de `<carpeta>/<fecha>/`, hay solo archivos `.age` y `manifest-*.txt`.
3. Al día siguiente, buscar en el log otra línea `RESULTADO OK` a las 03:00.
4. Hacer el ensayo de restauración con esa copia.

### Qué dice cada resultado

| Código | Significado |
|---|---|
| 0 | Copia completa. |
| 1 o 2 | Falló `backup.sh`: ver las líneas `ERROR` de arriba. Si lo que falló fue la subida, la copia local está. |
| 3 | Las bases quedaron copiadas (y subidas), pero falta MinIO o Redis. |
| 4 | La copia se hizo, pero falló el borrado de las viejas en el remoto. |
| 75 | Ya había otra corrida en curso; esta no hizo nada. |
| 124 o 137 | Se cortó por tiempo. |

La retención corre solo después de una copia completa y guarda las últimas `BACKUP_RETENCION` que tienen manifiesto, en el servidor y en el remoto. Los días fallidos no cuentan.

### Límites

- **Nadie recibe un aviso si falla**: hay que mirar el log.
- Si el contenedor está apagado a la hora programada, esa corrida se pierde.
- Con `BACKUP_SOLO_LOCAL=si` la copia se pierde junto con el servidor. Sirve solo mientras no hay destino remoto.
- El servidor guarda las mismas copias que el remoto: calcular el disco antes de subir `BACKUP_RETENCION`.
- Probado en local contra Postgres, Redis y MinIO reales, con otro MinIO como destino remoto. Contra R2 y en EasyPanel falta probarlo.

## Restaurar

Hace falta un checkout del repo (el script aplica `roles-de-servicio.sql` y corre los chequeos con `uv`), `psql`, `pg_restore`, `age` y la identidad.

```bash
export PG_HOST=... PG_PORT=5432 PG_ADMIN_USER=postgres PG_ADMIN_PASSWORD=...
export BACKUP_AGE_IDENTITY_FILE=/ruta/a/backup-identidad.txt
export SVC_ACADEMIC_DB_PASSWORD=... SVC_EVALUATION_DB_PASSWORD=... SVC_CTR_DB_PASSWORD=... \
       SVC_CLASSIFIER_DB_PASSWORD=... SVC_CONTENT_DB_PASSWORD=... SVC_ANALYTICS_DB_PASSWORD=... \
       SVC_AIGATEWAY_DB_PASSWORD=...
bash scripts/restore.sh /ruta/al/backup                 # las cuatro bases
bash scripts/restore.sh --sobre-datos /ruta/al/backup   # si el destino ya tiene tablas
```

- `PG_ADMIN_USER` tiene que ser el rol que migra (hoy `postgres`): con `--no-owner` todas las tablas quedan a su nombre, que es como están en producción.
- Las `SVC_*_DB_PASSWORD` son las mismas que usan los servicios. El script las vuelve a fijar.
- Restaurar una sola base (`restore.sh <dir> ctr_store`) exige que las otras tres existan: los permisos y los chequeos miran las cuatro.
- Traer la identidad al servidor solo para restaurar y borrarla al terminar.

Lo que el script **no** repone y hay que hacer a mano después:

1. `REVOKE CONNECT ON DATABASE ... FROM PUBLIC`, si ya se había aplicado (paso 4 de [roles-de-base-por-servicio.md](roles-de-base-por-servicio.md)). Una base recreada vuelve a aceptar a `PUBLIC`.
2. Permisos de roles que no son de servicio: `backup_user` (`GRANT CONNECT`), lectores del estudio y, si algún servicio todavía entra con un usuario anterior (`academic_user`, `ctr_user`, ...), los suyos. El volcado los lleva anotados: `pg_restore --list <volcado descifrado> | grep ACL`.
3. Redis, MinIO y attestations: descifrar con `age -d -i <identidad> -o <salida> <archivo>.age` y reponer cada uno por su procedimiento.

`RESTORE_CONSERVAR_DUENOS=1` restaura los dueños y permisos tal como están en el volcado. Sirve cuando todos esos roles ya existen en el servidor de destino; si falta uno, `pg_restore` corta.

Antes de poner los servicios a andar: el script tiene que haber terminado en "Restore completado y verificado.".

## Ensayo trimestral

Cada tres meses, y después de cualquier cambio en `backup.sh`, `restore.sh` o `roles-de-servicio.sql`.

Se restaura en **otro** servidor Postgres, descartable y vacío, con pgvector. Nunca en el de producción: `roles-de-servicio.sql` vuelve a fijar las contraseñas de los roles `svc_*`, que son del servidor entero.

1. Levantar el Postgres descartable. Por ejemplo, en la máquina de quien hace el ensayo:
   `docker run --rm -d --name ensayo-pg -e POSTGRES_PASSWORD=<clave> -p 55432:5432 pgvector/pgvector:pg16`
2. Traer el backup más reciente de producción desde la copia remota con `rclone copy`, que conserva las fechas de los archivos: si en la carpeta hay más de una corrida, `restore.sh` elige por fecha de modificación.
3. Correr:

```bash
export ENSAYO_PG_HOST=127.0.0.1 ENSAYO_PG_PORT=55432 ENSAYO_PG_ADMIN_PASSWORD=<clave>
export BACKUP_AGE_IDENTITY_FILE=/ruta/a/backup-identidad.txt
make ensayo-restauracion DIR=/ruta/al/backup
```

   Sin `DIR`, el script hace primero un backup nuevo (necesita las variables de `backup.sh`). Usar un backup real de la copia remota prueba además que la subida y la clave guardada sirven.
4. El ensayo pasa si termina en `[OK] Ensayo de restauracion completo.`. Comparar las cantidades de filas que imprime con las de producción a la hora del backup.
5. Destruir el servidor descartable y borrar el backup descifrado, si quedó alguno.
6. Anotar la corrida en el registro.

### Registro

| Fecha | Quién | Backup usado | Resultado | Notas |
|---|---|---|---|---|
| (pendiente) | | | | Primer ensayo: confirma además que `backup_user` con `BYPASSRLS` vuelca las tablas con RLS. |

## Lo que queda fuera

- Las attestations Ed25519 viven en la infraestructura institucional (ADR-021): su respaldo es de esa infraestructura, salvo que el servicio corra en el mismo host.
- El manifiesto no va cifrado: lleva nombres de archivo, host de la base y SHA-256.
- `age` con clave pública da confidencialidad, no autoría: cualquiera con el destinatario puede crear un archivo válido. La integridad de la copia remota depende de quién puede escribir en ese destino.
- `ops/k8s/backup-cronjob.yaml` es una plantilla de referencia que no se usa: si se adopta, necesita `age` en la imagen y `BACKUP_AGE_RECIPIENT`.
