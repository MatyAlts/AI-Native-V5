# Contenedor de backup diario: cron + scripts/backup.sh + retencion.
# Contexto de build: la RAIZ del repo. Vive en scripts/ y no en infrastructure/
# porque el .dockerignore saca infrastructure/* del contexto.
# Puesta en marcha: docs/runbooks/backups-y-restauracion.md.
#
# Corre como root: crond lo necesita, y las corridas leen el entorno del proceso
# 1. No publica puertos ni recibe pedidos.
FROM postgres:16-alpine

# El cliente de Postgres 16 ya viene en la imagen. minio-client instala `mcli` y
# backup.sh lo busca como `mc`; redis trae redis-cli; crond es el de BusyBox.
# coreutils por su `timeout`, que corta al grupo entero: el de BusyBox mata solo
# a backup.sh y deja a rclone colgado con el lock tomado.
RUN apk add --no-cache bash age rclone minio-client redis tzdata tini flock coreutils \
 && ln -s /usr/bin/mcli /usr/local/bin/mc \
 && mkdir -p /root/.config/rclone && touch /root/.config/rclone/rclone.conf \
 && mc --version && age --version && rclone version && redis-cli --version && pg_dump --version

COPY scripts/backup.sh scripts/backup-cron/entrypoint.sh scripts/backup-cron/correr-backup.sh /opt/backup/
RUN chmod 755 /opt/backup/*.sh \
 && ln -s /opt/backup/correr-backup.sh /usr/local/bin/correr-backup

ENV TZ=America/Argentina/Buenos_Aires \
    BACKUP_CRON="0 3 * * *" \
    BACKUP_RETENCION=30 \
    BACKUP_DIR=/var/backups/platform \
    RCLONE_CONTIMEOUT=15s \
    RCLONE_TIMEOUT=60s \
    RCLONE_LOW_LEVEL_RETRIES=3

ENTRYPOINT ["/sbin/tini", "--", "/opt/backup/entrypoint.sh"]
