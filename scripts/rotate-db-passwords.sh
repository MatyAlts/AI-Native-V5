#!/usr/bin/env bash
# Rotacion de las contrasenas de los 4 roles de servicio.
#
# Se corre UNA vez, en la consola del servicio Postgres de EasyPanel (bash),
# como superusuario local. NO imprime ninguna contrasena: las escribe en un
# archivo del contenedor con permisos 600, con las URLs ya armadas para
# pegarlas en el Environment de cada servicio.
#
# Uso:
#   scripts/rotate-db-passwords.sh <host-postgres-interno>          # simula, no cambia nada
#   scripts/rotate-db-passwords.sh <host-postgres-interno> --apply  # aplica
#
# <host-postgres-interno> es el nombre con el que los demas servicios ven a
# Postgres en la red de EasyPanel (el que ya figura en sus URLs de base).
#
# Despues de rotar, actualizar las URLs de cada servicio y reiniciarlo (ver abajo).
set -eu
umask 077

HOST="${1:-}"
MODO="${2:-simulacion}"
PGUSER_ADMIN="${PGUSER_ADMIN:-postgres}"
PORT="${PGPORT_SERVICIOS:-5432}"
SALIDA="${SALIDA:-/root/rotacion-db-$(date +%Y%m%d-%H%M%S).env}"

if [ -z "$HOST" ]; then
  echo "uso: $0 <host-postgres-interno> [--apply]"; exit 2
fi
if ! command -v openssl >/dev/null 2>&1; then echo "[FAIL] falta openssl"; exit 2; fi
if ! command -v psql >/dev/null 2>&1; then echo "[FAIL] falta psql"; exit 2; fi

# usuario | base | variable de URL que usa el servicio
FILAS="academic_user|academic_main|ACADEMIC_DB_URL
ctr_user|ctr_store|CTR_STORE_URL
classifier_user|classifier_db|CLASSIFIER_DB_URL
content_user|content_db|CONTENT_DB_URL"

echo "Modo: $MODO"
echo "Roles a rotar:"
echo "$FILAS" | cut -d'|' -f1 | sed 's/^/  - /'

for u in $(echo "$FILAS" | cut -d'|' -f1); do
  if ! psql -U "$PGUSER_ADMIN" -Atc "SELECT 1 FROM pg_roles WHERE rolname='$u'" postgres 2>/dev/null | grep -q 1; then
    echo "[FAIL] el rol $u no existe: no se hace nada"; exit 1
  fi
done

if [ "$MODO" != "--apply" ]; then
  echo "[SIMULACION] no se cambio nada. Para aplicar: $0 $HOST --apply"
  exit 0
fi

: > "$SALIDA"
chmod 600 "$SALIDA"
echo "# Pegar cada linea en el Environment del servicio indicado. Borrar este archivo al terminar." >> "$SALIDA"

echo "$FILAS" | while IFS='|' read -r usuario base variable; do
  # hex: sin caracteres que haya que escapar en una URL
  clave="$(openssl rand -hex 24)"
  # la clave viaja por entorno (no por argv) para que no aparezca en `ps`
  ROTAR_PW="$clave" psql -U "$PGUSER_ADMIN" -v ON_ERROR_STOP=1 -v rol="$usuario" postgres >/dev/null <<'SQL'
\getenv pw ROTAR_PW
ALTER ROLE :"rol" WITH PASSWORD :'pw';
SQL
  printf '%s=postgresql+asyncpg://%s:%s@%s:%s/%s\n' "$variable" "$usuario" "$clave" "$HOST" "$PORT" "$base" >> "$SALIDA"
  echo "[OK] rotada la contrasena de $usuario"
done

echo
echo "Listo. Las nuevas URLs estan en: $SALIDA (permisos 600)"
echo "Siguiente: pegar cada URL en el Environment del servicio correspondiente,"
echo "reiniciar esos servicios y los workers CTR, y despues borrar el archivo:"
echo "  shred -u $SALIDA   (o rm -f si no hay shred)"
echo "Verificar que las contrasenas viejas ya no entran:"
echo "  scripts/check-default-db-passwords.sh $HOST $PORT"
