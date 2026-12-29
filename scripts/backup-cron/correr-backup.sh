#!/bin/bash
# Una corrida: scripts/backup.sh + retencion + una linea final de resultado.
# La llama cron. A mano, en la consola del contenedor: correr-backup
#
# Sale con 0 solo si la copia esta completa. Otros codigos:
#   1, 2   fallo backup.sh (ver sus lineas ERROR)
#   3      las bases quedaron copiadas, pero falto MinIO o Redis
#   4      copia hecha, pero fallo la retencion en el remoto
#   75     ya habia otra corrida en curso; esta no hizo nada
#   124/137  se corto por tiempo (BACKUP_TIMEOUT_SEGUNDOS)
set -uo pipefail

# Un cron no garantiza pasar el entorno del contenedor: lo que falte se toma del
# proceso 1. Asi los secretos no se escriben en ningun archivo.
if [ -r /proc/1/environ ]; then
  while IFS= read -r -d '' par; do
    nombre="${par%%=*}"
    [[ "$nombre" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || continue
    # shellcheck disable=SC2163  # exporta el par NOMBRE=valor leido, a proposito
    [ -n "${!nombre+x}" ] || export "$par"
  done < /proc/1/environ
fi

BACKUP_DIR="${BACKUP_DIR:-/var/backups/platform}"
BACKUP_RETENCION="${BACKUP_RETENCION:-30}"
BACKUP_SH="${BACKUP_SH:-/opt/backup/backup.sh}"
BACKUP_LOCK="${BACKUP_LOCK:-/tmp/backup.lock}"

DIA="$(date +%Y-%m-%d)"
INICIO=$SECONDS

terminar() { # terminar <codigo> <texto>
  local linea estado=FALLO
  [ "$1" -eq 0 ] && estado=OK
  linea="[backup] RESULTADO $estado codigo=$1 $(date '+%Y-%m-%d %H:%M:%S') duracion=$((SECONDS - INICIO))s $2"
  echo "$linea"
  echo "$linea" > "$BACKUP_DIR/.ultimo-resultado"
  # Una corrida a mano tambien deja su resultado en el log del contenedor.
  if [ -w /proc/1/fd/1 ] && [ "$(readlink "/proc/$$/fd/1")" != "$(readlink /proc/1/fd/1)" ]; then
    echo "$linea (corrida manual)" > /proc/1/fd/1
  fi
  exit "$1"
}

exec 9> "$BACKUP_LOCK"
if ! flock -n 9; then
  echo "[backup] ERROR: ya hay una corrida en curso; esta no hizo ninguna copia."
  exit 75
fi

mkdir -p "$BACKUP_DIR"
SALIDA="$(mktemp)"
RDB="$(mktemp)"
trap 'rm -f "$SALIDA" "$RDB"' EXIT

echo "[backup] INICIO $(date '+%Y-%m-%d %H:%M:%S')"

# Redis: el snapshot se baja por la red (redis-cli --rdb), sin montar el volumen
# de Redis. Si falla, se saca REDIS_DUMP_PATH y abajo cuenta como faltante.
if [ -n "${REDIS_HOST:-}" ]; then
  if REDISCLI_AUTH="${REDIS_PASSWORD:-}" timeout -k 10 300 \
       redis-cli -h "$REDIS_HOST" -p "${REDIS_PORT:-6379}" --rdb "$RDB" >/dev/null 2>&1 9>&- \
     && [ "$(head -c 5 "$RDB")" = "REDIS" ]; then
    export REDIS_DUMP_PATH="$RDB"
  else
    echo "[backup] ERROR: no se pudo bajar el snapshot de Redis de $REDIS_HOST"
    unset REDIS_DUMP_PATH
  fi
fi

# MinIO responde 400 "invalid hostname" si el nombre del host lleva guion bajo, y
# los nombres internos de EasyPanel lo llevan (<proyecto>_<servicio>): se le
# habla por la IP. Se resuelve en cada corrida porque puede cambiar.
if [ -n "${MINIO_ACCESS_KEY:-}" ] && [[ "${MINIO_HOST:-}" == *_* ]]; then
  puerto=9000
  [[ "$MINIO_HOST" != *:* ]] || puerto="${MINIO_HOST##*:}"
  ip="$(getent hosts "${MINIO_HOST%%:*}" | awk 'NR == 1 { print $1 }')"
  if [ -n "$ip" ]; then
    export MINIO_HOST="$ip:$puerto"
  else
    echo "[backup] ERROR: no se pudo resolver el host de MinIO ${MINIO_HOST%%:*}"
  fi
fi

timeout -k 10 "${BACKUP_TIMEOUT_SEGUNDOS:-3600}" bash "$BACKUP_SH" "$BACKUP_DIR/$DIA" 2>&1 9>&- | tee "$SALIDA"
codigo=${PIPESTATUS[0]}
case "$codigo" in
  0) ;;
  124|137) terminar "$codigo" "se corto por tiempo (BACKUP_TIMEOUT_SEGUNDOS). No se borro ninguna copia vieja." ;;
  *) terminar "$codigo" "ver las lineas ERROR de arriba. No se borro ninguna copia vieja." ;;
esac

# backup.sh sale con 0 aunque un bucket o Redis hayan fallado: aca cuenta.
faltantes=()
incluye="bases"
if [ -n "${MINIO_ACCESS_KEY:-}" ]; then
  incluye="$incluye+minio"
  if grep -Eq 'WARN: (bucket|MinIO)' "$SALIDA"; then faltantes+=(MinIO); fi
fi
if [ -n "${REDIS_HOST:-}" ]; then
  incluye="$incluye+redis"
  if grep -Eq 'ERROR: redis-cli|WARN: REDIS_DUMP_PATH' "$SALIDA"; then faltantes+=(Redis); fi
fi
[ "${#faltantes[@]}" -eq 0 ] \
  || terminar 3 "las bases quedaron copiadas, pero falto: ${faltantes[*]}. No se borro ninguna copia vieja."

# ── Retencion ──
# Corre solo despues de una copia completa y guarda las N copias COMPLETAS mas
# nuevas (las que tienen manifiesto, que backup.sh escribe al final). Contar
# carpetas a secas haria que una racha de dias fallidos empuje afuera a las
# copias buenas.
fechas() { grep -E '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' | sort -ru; }
# vencidas <completas> <todas>: imprime las carpetas mas viejas que la N-esima completa.
vencidas() {
  local corte
  corte="$(fechas <<< "$1" | sed -n "${BACKUP_RETENCION}p")"
  [ -n "$corte" ] || return 0
  fechas <<< "$2" | while read -r d; do
    if [[ "$d" < "$corte" ]]; then echo "$d"; fi
  done
}

borradas=0
completas="$(cd "$BACKUP_DIR" && ls -1d */manifest-*.txt 2>/dev/null | cut -d/ -f1)"
while read -r d; do
  [ -n "$d" ] || continue
  rm -rf "${BACKUP_DIR:?}/$d" && borradas=$((borradas + 1))
done < <(vencidas "$completas" "$(ls -1 "$BACKUP_DIR")")
locales="$(cd "$BACKUP_DIR" && ls -1d */manifest-*.txt | cut -d/ -f1 | sort -u | wc -l | tr -d ' ')"

remotas="sin-copia-remota"
if [ -n "${REMOTE_BACKUP_URL:-}" ]; then
  destino="${REMOTE_BACKUP_URL#rclone:}"
  if ! todas="$(rclone lsf --dirs-only "$destino")" \
     || ! completas="$(rclone lsf -R --files-only --include '/*/manifest-*.txt' "$destino")"; then
    terminar 4 "copia subida, pero no se pudo listar $destino para la retencion."
  fi
  completas="$(cut -d/ -f1 <<< "$completas" | sort -u)"
  cuantas="$(fechas <<< "$completas" | wc -l | tr -d ' ')"
  while read -r d; do
    [ -n "$d" ] || continue
    rclone purge "$destino/$d" \
      || terminar 4 "copia subida, pero no se pudo borrar la vieja $d en $destino."
    borradas=$((borradas + 1))
  done < <(vencidas "$completas" "$(tr -d / <<< "$todas")")
  [ "$cuantas" -le "$BACKUP_RETENCION" ] || cuantas="$BACKUP_RETENCION"
  remotas="remotas=$cuantas"
fi
terminar 0 "incluye=$incluye locales=$locales $remotas borradas=$borradas ocupado=$(du -sh "$BACKUP_DIR" | cut -f1)"
