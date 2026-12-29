#!/bin/bash
# Arranque del contenedor de backup: comprueba la configuracion, programa la
# corrida diaria y deja a crond en primer plano. Si falta algo NO arranca: un
# contenedor en verde sin backup programado es peor que uno caido.
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-/var/backups/platform}"
BACKUP_CRON="${BACKUP_CRON:-0 3 * * *}"
BACKUP_RETENCION="${BACKUP_RETENCION:-30}"
CRONTAB="${CRONTAB:-/etc/crontabs/root}"

errores=()
for v in PG_HOST PG_BACKUP_PASSWORD BACKUP_AGE_RECIPIENT; do
  [ -n "${!v:-}" ] || errores+=("falta la variable obligatoria $v")
done

if [ -n "${BACKUP_AGE_RECIPIENT:-}" ]; then
  case "$BACKUP_AGE_RECIPIENT" in
    *AGE-SECRET-KEY*)
      errores+=("BACKUP_AGE_RECIPIENT tiene una clave PRIVADA. Va la publica (age1...). Dar esa clave por expuesta y generar otra") ;;
    *)
      args=(); read -ra destinatarios <<< "$BACKUP_AGE_RECIPIENT"
      for d in "${destinatarios[@]}"; do args+=(-r "$d"); done
      echo prueba | age "${args[@]}" >/dev/null 2>&1 \
        || errores+=("BACKUP_AGE_RECIPIENT no es una clave publica de age valida (age1...)") ;;
  esac
fi

if [ -z "${REMOTE_BACKUP_URL:-}" ]; then
  if [ "${BACKUP_SOLO_LOCAL:-}" != "si" ]; then
    errores+=("falta REMOTE_BACKUP_URL (rclone:<remoto>:<bucket>/<carpeta>). Para dejar la copia solo en este servidor: BACKUP_SOLO_LOCAL=si")
  fi
else
  case "$REMOTE_BACKUP_URL" in
    rclone:*:?*)
      remoto="${REMOTE_BACKUP_URL#rclone:}"; remoto="${remoto%%:*}"
      rclone listremotes 2>/dev/null | grep -qix "${remoto}:" \
        || errores+=("REMOTE_BACKUP_URL usa el remoto '$remoto' y faltan sus variables RCLONE_CONFIG_<REMOTO>_*") ;;
    *) errores+=("REMOTE_BACKUP_URL tiene que ser rclone:<remoto>:<bucket>/<carpeta>; esta imagen no trae aws-cli") ;;
  esac
fi

read -ra campos <<< "$BACKUP_CRON"
[ "${#campos[@]}" -eq 5 ] || errores+=("BACKUP_CRON tiene que tener 5 campos: '$BACKUP_CRON'")
[[ "$BACKUP_RETENCION" =~ ^[1-9][0-9]*$ ]] || errores+=("BACKUP_RETENCION tiene que ser un entero mayor que 0")

if [ "${#errores[@]}" -gt 0 ]; then
  for e in "${errores[@]}"; do echo "[backup] ERROR DE CONFIGURACION: $e" >&2; done
  echo "[backup] El contenedor no arranca: NO hay backup programado." >&2
  exit 2
fi

mkdir -p "$BACKUP_DIR"
# backup.sh borra su carpeta de trabajo al salir, pero no si el contenedor murio
# de golpe (redespliegue, falta de memoria). Ahi hay volcados EN CLARO y el
# volumen es persistente: se borran al arrancar.
for resto in "$BACKUP_DIR"/*/.trabajo.*; do
  [ -d "$resto" ] || continue
  rm -rf "$resto"
  echo "[backup] AVISO: se borro $resto, de una corrida interrumpida."
done

# La salida va al log del contenedor (salida estandar del proceso 1).
echo "$BACKUP_CRON /usr/local/bin/correr-backup > /proc/1/fd/1 2>&1" > "$CRONTAB"

echo "[backup] programado: '$BACKUP_CRON' (${TZ:-UTC}, ahora $(date '+%Y-%m-%d %H:%M')). Retencion: $BACKUP_RETENCION copias."
echo "[backup] destino local $BACKUP_DIR, remoto ${REMOTE_BACKUP_URL:-NINGUNO (solo este servidor)}"
echo "[backup] ultima corrida: $(cat "$BACKUP_DIR/.ultimo-resultado" 2>/dev/null || echo 'ninguna registrada')"
exec crond -f -l 8
