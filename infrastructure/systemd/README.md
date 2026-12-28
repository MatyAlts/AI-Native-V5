# Units de systemd para el backup diario

`platform-backup.service` y `platform-backup.timer` programan
`scripts/backup.sh` en un host Linux con systemd: todos los días a las 03:00
(con hasta 5 minutos de demora aleatoria; si el host estaba apagado, corre al
volver), retención de 30 días y un tope de 30 minutos por corrida.

## Estado

Son plantillas. Nada en el repositorio indica que estén instaladas en el host
de producción: verificarlo con `systemctl list-timers platform-backup.timer`
antes de contar con el backup. Hay que ajustarlas antes de instalarlas:

- `WorkingDirectory` y `ExecStart` suponen el checkout del repo en
  `/opt/platform/ai-native-n4` (`scripts/backup.sh` en su raíz). Si está en
  otra ruta, cambiarlos.
- `User=ops` / `Group=ops`: el usuario tiene que existir y poder escribir en
  `/var/backups/platform` y leer `ATTESTATIONS_DIR`.
- `PG_HOST=127.0.0.1` supone que Postgres publica el puerto en el host. Si
  corre solo en la red interna de los contenedores, el unit no llega.
- La línea `Documentation=` apunta a una ruta del host que puede no existir;
  es solo informativa.

Para un despliegue en EasyPanel sin acceso al systemd del host, ver la
alternativa con contenedor al final.

El procedimiento completo (claves de cifrado, rol de backup, restauración y
ensayo trimestral) está en
[`docs/runbooks/backups-y-restauracion.md`](../../docs/runbooks/backups-y-restauracion.md).

## Qué respalda `scripts/backup.sh`

| Qué | Cómo | Requisito |
|---|---|---|
| `academic_main`, `ctr_store`, `classifier_db`, `content_db` | `pg_dump` formato custom, compresión 9 | Usuario `backup_user` con `BYPASSRLS` (abajo) y `PG_BACKUP_PASSWORD`. |
| Configuración por base | `ALTER DATABASE ... SET` leídos del catálogo | El mismo usuario. |
| Redis | `BGSAVE` y copia de `dump.rdb` | `REDIS_DUMP_PATH` apuntando al archivo; sin eso solo pide el snapshot. |
| MinIO | `mc mirror` de `MINIO_BUCKETS` y `tar` | Binario `mc` en el PATH y credenciales. El default de `MINIO_BUCKETS` es `materials,correcciones`, los buckets por default del content-service y del evaluation-service. |
| Attestations Ed25519 | `tar` de `attestations-*.jsonl` | `ATTESTATIONS_DIR` existente. Solo aplica si el servicio de attestation corre en el mismo host, cosa que el ADR-021 no prevé. |
| Manifiesto | SHA-256 de todo lo anterior, ya cifrado | — |
| Copia remota | `aws s3 sync` (`s3://...`) o `rclone copy`, solo los `.age` y el manifiesto | `REMOTE_BACKUP_URL` y la herramienta instalada. Si falta la herramienta, el script termina con exit 1 (el backup queda solo local) y systemd marca la corrida como fallida. |

Cada archivo se cifra con `age` antes de quedar en el destino y se llama
`<nombre>.age`. Hace falta el binario `age` en el host y `BACKUP_AGE_RECIPIENT`
(clave pública); sin alguno de los dos el script termina con error y no vuelca
nada. La clave privada no va en el host. Si `pg_dump` falla o el volcado sale
vacío, la corrida falla y no sube nada.

Los dumps descifrados se llaman `.sql.gz` pero son formato custom: se
restauran con `pg_restore`, sin `zcat`.

## Instalación

```bash
# 1. Copiar y ajustar las rutas (ver "Estado")
sudo cp infrastructure/systemd/platform-backup.{service,timer} /etc/systemd/system/

# 2. Secretos, modo 600
sudo mkdir -p /etc/platform
sudo tee /etc/platform/backup.env >/dev/null <<'EOF'
PG_BACKUP_PASSWORD=<password-de-backup_user>
BACKUP_AGE_RECIPIENT=<clave publica age1... del custodio>
REMOTE_BACKUP_URL=<s3://bucket/prefijo o rclone:remoto:bucket/prefijo>
EOF
sudo chmod 600 /etc/platform/backup.env

# 3. Usuario de backup en Postgres (no lo crea init-dbs.sql)
psql -h <host-postgres> -U postgres <<'SQL'
CREATE ROLE backup_user LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE BYPASSRLS PASSWORD '<password-de-backup_user>';
GRANT CONNECT ON DATABASE academic_main, ctr_store, classifier_db, content_db TO backup_user;
GRANT pg_read_all_data TO backup_user;
SQL

# 4. Activar
sudo systemctl daemon-reload
sudo systemctl enable --now platform-backup.timer
sudo systemctl list-timers platform-backup.timer
```

`pg_read_all_data` es un rol predefinido de Postgres 14 o posterior y vale
para todas las bases del clúster. Solo no alcanza: las tablas con `tenant_id`
tienen RLS forzado y `pg_dump` falla con un rol que no puede saltearlo, por
eso el `BYPASSRLS`. Este usuario lee los datos de todos los tenants: su
contraseña y `/etc/platform/backup.env` se custodian como la contraseña de
`postgres`. Antes del paso 4 hay que instalar `age` en el host.

## Operación

```bash
sudo systemctl start platform-backup.service       # correrlo ahora
sudo journalctl -u platform-backup.service -n 100  # logs
ls -lh /var/backups/platform/$(date +%Y-%m-%d)/    # resultado del día
cat /var/backups/platform/$(date +%Y-%m-%d)/manifest-*.txt
```

El unit no tiene `OnFailure=`: una corrida fallida queda en el journal y nadie
se entera. Revisarlo a diario o agregar un aviso.

## Restauración y ensayo

Se restaura con `scripts/restore.sh [--sobre-datos] <dir> [base]`, que
descifra, restaura, repone los permisos de los roles de servicio y verifica.
Un `pg_restore` a mano deja las bases sin esos permisos.

Antes del primer día del piloto, y después cada tres meses, hacer el ensayo
de restauración en un Postgres descartable (`make ensayo-restauracion`). Los
pasos y el registro están en
[`docs/runbooks/backups-y-restauracion.md`](../../docs/runbooks/backups-y-restauracion.md).

## Alternativa sin systemd: contenedor con cron

Si no hay acceso al systemd del host, el script puede correr en un contenedor
con cron dentro de la red de la plataforma. Esta plantilla **no está probada**
ni incluida en ningún compose:

```yaml
backup:
  image: postgres:16-alpine
  restart: unless-stopped
  command: >
    sh -c "apk add --no-cache bash redis dcron age &&
           echo '0 3 * * * /bin/bash /opt/scripts/backup.sh' > /etc/crontabs/root &&
           crond -f"
  environment:
    PG_HOST: postgres
    PG_BACKUP_PASSWORD: ${PG_BACKUP_PASSWORD:?}
    BACKUP_AGE_RECIPIENT: ${BACKUP_AGE_RECIPIENT:?}
    REDIS_HOST: redis
    REDIS_PASSWORD: ${REDIS_PASSWORD:?}
    REDIS_DUMP_PATH: /backup-src/redis/dump.rdb
  volumes:
    - ./scripts:/opt/scripts:ro
    - redis_data:/backup-src/redis:ro
    - /var/backups/platform:/var/backups/platform
```

Para respaldar MinIO hace falta además el cliente `mc` de MinIO en el
contenedor (el paquete de Alpine no garantiza instalarlo con ese nombre), y
para la copia remota, `aws` o `rclone`. Comprobar con una corrida manual
(`docker exec <contenedor> bash /opt/scripts/backup.sh`) antes de confiar en
el cron.
