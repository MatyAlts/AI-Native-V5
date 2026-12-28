#!/bin/bash
# Ensayo de restauracion (ANV5-INFRA-003): comprueba que un backup de
# scripts/backup.sh se puede descifrar y restaurar, y que las bases restauradas
# quedan con los roles, permisos, RLS y triggers de siempre.
#
# Se corre cada tres meses y despues de cualquier cambio en backup.sh,
# restore.sh o roles-de-servicio.sql. Pasos y registro en
# docs/runbooks/backups-y-restauracion.md.
#
# Uso:
#   ./ensayo-restauracion.sh [backup_dir]
#
# Con backup_dir restaura ese backup (lo recomendado: uno real de produccion,
# que ademas prueba que la clave privada guardada sirve). Sin argumento, hace
# antes un backup nuevo con scripts/backup.sh en una carpeta temporal.
#
# SIEMPRE restaura en OTRO servidor Postgres, descartable y vacio, con la
# extension pgvector disponible (imagen pgvector/pgvector:pg16). Nunca en el
# de produccion: roles-de-servicio.sql vuelve a fijar las contrasenas de los
# roles `svc_*`, que son del servidor entero. El script se niega si el destino
# es el mismo host y puerto que el origen, y restore.sh se niega si el destino
# ya tiene tablas.
#
# Variables de entorno:
#   ENSAYO_PG_HOST, ENSAYO_PG_PORT (default 5432), ENSAYO_PG_ADMIN_USER
#     (default postgres), ENSAYO_PG_ADMIN_PASSWORD: el servidor descartable.
#   BACKUP_AGE_IDENTITY_FILE: identidad de age para descifrar.
#   Sin backup_dir, ademas, las de backup.sh: PG_HOST, PG_PORT, PG_BACKUP_USER,
#     PG_BACKUP_PASSWORD, BACKUP_AGE_RECIPIENT.
#   SVC_*_DB_PASSWORD: opcionales. Las que falten se generan al azar: valen
#     solo para el servidor descartable.
#   PYTHON_CMD: como en restore.sh.

set -euo pipefail
umask 077

AQUI="$(cd "$(dirname "$0")" && pwd)"

ENSAYO_PG_HOST="${ENSAYO_PG_HOST:?ENSAYO_PG_HOST es requerido (servidor descartable)}"
ENSAYO_PG_PORT="${ENSAYO_PG_PORT:-5432}"
ENSAYO_PG_ADMIN_USER="${ENSAYO_PG_ADMIN_USER:-postgres}"
ENSAYO_PG_ADMIN_PASSWORD="${ENSAYO_PG_ADMIN_PASSWORD:?ENSAYO_PG_ADMIN_PASSWORD es requerido}"

BACKUP_DIR="${1:-}"
TEMPORAL=""
trap '[ -z "$TEMPORAL" ] || rm -rf "$TEMPORAL"' EXIT

if [ -z "$BACKUP_DIR" ]; then
  ORIGEN_HOST="${PG_HOST:-postgres}"
  ORIGEN_PORT="${PG_PORT:-5432}"
  if [ "$ORIGEN_HOST" = "$ENSAYO_PG_HOST" ] && [ "$ORIGEN_PORT" = "$ENSAYO_PG_PORT" ]; then
    echo "ERROR: el destino del ensayo es el mismo servidor que el origen ($ORIGEN_HOST:$ORIGEN_PORT)." >&2
    echo "       El ensayo se hace en un Postgres descartable." >&2
    exit 2
  fi
  TEMPORAL="$(mktemp -d)"
  BACKUP_DIR="$TEMPORAL/backup"
  echo "== 1/3 Backup nuevo desde $ORIGEN_HOST:$ORIGEN_PORT =="
  # Sin copia remota: el backup del ensayo no reemplaza al diario.
  REMOTE_BACKUP_URL="" bash "$AQUI/backup.sh" "$BACKUP_DIR"
else
  echo "== 1/3 Se usa el backup existente: $BACKUP_DIR =="
fi

# Contrasenas de los roles de servicio para el servidor descartable.
for v in SVC_ACADEMIC_DB_PASSWORD SVC_EVALUATION_DB_PASSWORD SVC_CTR_DB_PASSWORD \
         SVC_CLASSIFIER_DB_PASSWORD SVC_CONTENT_DB_PASSWORD SVC_ANALYTICS_DB_PASSWORD \
         SVC_AIGATEWAY_DB_PASSWORD; do
  if [ -z "${!v:-}" ]; then
    export "$v=$(openssl rand -hex 24)"
  else
    export "${v?}"
  fi
done

export PG_HOST="$ENSAYO_PG_HOST" PG_PORT="$ENSAYO_PG_PORT"
export PG_ADMIN_USER="$ENSAYO_PG_ADMIN_USER" PG_ADMIN_PASSWORD="$ENSAYO_PG_ADMIN_PASSWORD"

echo
echo "== 2/3 Restauracion y chequeos en $PG_HOST:$PG_PORT =="
# Sin --sobre-datos a proposito: si el destino tiene tablas, no es descartable.
bash "$AQUI/restore.sh" "$BACKUP_DIR"

echo
echo "== 3/3 Comprobaciones del ensayo =="
export PGPASSWORD="$PG_ADMIN_PASSWORD"
psql_ensayo() {
  psql --host="$PG_HOST" --port="$PG_PORT" --username="$PG_ADMIN_USER" --no-psqlrc "$@"
}

# El trigger tiene que rechazar el TRUNCATE. Si no lo rechaza, el ROLLBACK lo
# deshace (y de todos modos es el servidor descartable).
if psql_ensayo -v ON_ERROR_STOP=1 --quiet --dbname=ctr_store \
  --command="BEGIN; TRUNCATE events; ROLLBACK;" >/dev/null 2>&1; then
  echo "[FAIL] TRUNCATE events no fue rechazado: los triggers append-only no estan." >&2
  exit 5
fi
echo "[OK] TRUNCATE events rechazado"

# Cantidades, para comparar a ojo con produccion y anotar en el registro.
echo "Filas restauradas (comparar con el origen):"
contar() {
  local n
  n="$(psql_ensayo -v ON_ERROR_STOP=1 --tuples-only --no-align --dbname="$1" \
    --command="SELECT count(*) FROM $2")"
  if [ "$n" = "0" ]; then
    echo "  [AVISO] $1.$2: 0 filas"
  else
    echo "  $1.$2: $n"
  fi
}
contar academic_main comisiones
contar academic_main inscripciones
contar ctr_store episodes
contar ctr_store events
contar classifier_db classifications
contar content_db materiales

echo
echo "[OK] Ensayo de restauracion completo."
echo "Anotar la fecha y las cantidades en docs/runbooks/backups-y-restauracion.md"
echo "y destruir el servidor descartable ($PG_HOST:$PG_PORT)."
