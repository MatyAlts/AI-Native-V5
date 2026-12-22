#!/usr/bin/env bash
# Chequeo de despliegue: las contrasenas por defecto de las bases
# (<usuario>_pass, las de desarrollo) NO deben entrar en un entorno desplegado.
#
# Uso:
#   scripts/check-default-db-passwords.sh --static
#       Sin base: falla si init-dbs.sql vuelve a tener PASSWORD '<literal>'
#       (el literal solo se permite como fallback de dev via \set).
#   scripts/check-default-db-passwords.sh <host> [puerto]
#       Con base: intenta conectar con psql como cada usuario y la contrasena
#       historica. Sale con 0 solo si TODAS son rechazadas por autenticacion,
#       1 si alguna entra, 2 si no se pudo comprobar (host, puerto, red, etc.).
set -u

USUARIOS="academic classifier content ctr"
SQL="${INIT_DBS_SQL:-$(dirname "$0")/../infrastructure/postgres/init-dbs.sql}"

if [ "${1:-}" = "--static" ]; then
  if [ ! -f "$SQL" ]; then echo "[FAIL] no existe $SQL"; exit 2; fi
  # CREATE/ALTER USER|ROLE ... PASSWORD '<literal>' (en vez de :'var').
  if grep -Eiq "(CREATE|ALTER)[[:space:]]+(USER|ROLE)[^;]*PASSWORD[[:space:]]+'" "$SQL"; then
    echo "[FAIL] $SQL tiene una contrasena escrita en el archivo:"
    grep -Ein "(CREATE|ALTER)[[:space:]]+(USER|ROLE)[^;]*PASSWORD[[:space:]]+'" "$SQL" | sed 's/^/  /'
    exit 1
  fi
  echo "[OK] $SQL no tiene contrasenas literales en CREATE/ALTER USER"
  exit 0
fi

HOST="${1:-}"
PORT="${2:-5432}"
if [ -z "$HOST" ]; then
  echo "uso: $0 --static | $0 <host> [puerto]"; exit 2
fi
if ! command -v psql >/dev/null 2>&1; then echo "[FAIL] falta psql"; exit 2; fi

malas=0
sin_comprobar=0
for u in $USUARIOS; do
  if salida="$(LC_ALL=C PGPASSWORD="${u}_pass" PGCONNECT_TIMEOUT=5 psql -w -h "$HOST" -p "$PORT" \
       -U "${u}_user" -d postgres -Atc 'select 1' 2>&1)"; then
    echo "[FAIL] ${u}_user ENTRA con la contrasena por defecto"
    malas=$((malas + 1))
    continue
  fi
  case "$salida" in
    *"password authentication failed"*)
      echo "[OK] ${u}_user rechaza la contrasena por defecto" ;;
    *"permission denied for database"*)
      # La contrasena fue aceptada; solo falta CONNECT sobre la base.
      echo "[FAIL] ${u}_user ENTRA con la contrasena por defecto"
      malas=$((malas + 1)) ;;
    *)
      echo "[ERROR] ${u}_user: no se pudo comprobar"
      printf '%s\n' "$salida" | sed 's/^/  /'
      sin_comprobar=$((sin_comprobar + 1)) ;;
  esac
done
if [ "$malas" -gt 0 ]; then exit 1; fi
if [ "$sin_comprobar" -gt 0 ]; then exit 2; fi
exit 0
