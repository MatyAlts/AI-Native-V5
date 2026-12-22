#!/usr/bin/env bash
# Rotacion de las contrasenas de los 4 roles de servicio.
#
# Se corre UNA vez, en la consola del servicio Postgres de EasyPanel (bash),
# como superusuario local. NO imprime ninguna contrasena: las escribe en un
# archivo del contenedor con permisos 600, con las URLs ya armadas.
#
# Esas URLs solo se usan en servicios que ya conecten con estos usuarios y cuyo
# usuario tenga permisos sobre las tablas. No cambian con que usuario conecta un
# servicio ni otorgan permisos. Rotar sin cambiar URLs no afecta a los servicios
# que conectan con otro usuario.
#
# Uso:
#   scripts/rotate-db-passwords.sh <host-postgres-interno>          # simula, no cambia nada
#   scripts/rotate-db-passwords.sh <host-postgres-interno> --apply  # aplica
#
# <host-postgres-interno> es el nombre con el que los demas servicios ven a
# Postgres en la red de EasyPanel (el que ya figura en sus URLs de base).
#
# Despues de rotar, actualizar la URL (y reiniciar) solo de los servicios que ya
# conectan con alguno de estos usuarios (ver abajo).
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

# usuario | base | variables de URL que leen los servicios (separadas por espacio)
FILAS="academic_user|academic_main|ACADEMIC_DB_URL
ctr_user|ctr_store|CTR_STORE_URL CTR_DB_URL
classifier_user|classifier_db|CLASSIFIER_DB_URL
content_user|content_db|CONTENT_DB_URL"

echo "Modo: $MODO"
echo "Roles a rotar:"
echo "$FILAS" | cut -d'|' -f1 | sed 's/^/  - /'

USUARIOS="$(echo "$FILAS" | cut -d'|' -f1 | tr '\n' ' ')"

# Primero la conexion: un error de autenticacion o de red no es un rol faltante.
if ! error="$(psql -U "$PGUSER_ADMIN" -Atc 'select 1' postgres 2>&1 >/dev/null)"; then
  echo "[FAIL] no se pudo conectar como $PGUSER_ADMIN: no se hace nada"
  echo "  $error"
  exit 1
fi

for u in $USUARIOS; do
  if ! existe="$(psql -U "$PGUSER_ADMIN" -Atc "SELECT 1 FROM pg_roles WHERE rolname='$u'" postgres)"; then
    echo "[FAIL] no se pudo consultar el rol $u: no se hace nada"; exit 1
  fi
  if [ "$existe" != "1" ]; then
    echo "[FAIL] el rol $u no existe: no se hace nada"; exit 1
  fi
done

if [ "$MODO" != "--apply" ]; then
  echo "[SIMULACION] no se cambio nada. Para aplicar: $0 $HOST --apply"
  exit 0
fi

: > "$SALIDA"
chmod 600 "$SALIDA"
{
  echo "# Usar solo en servicios que ya conecten con estos usuarios y tengan permisos."
  echo "# Borrar este archivo al terminar."
} >> "$SALIDA"

# Que la sentencia ALTER ROLE no quede en los logs ni en las estadisticas del
# servidor. Requiere superusuario; si no se puede, se avisa y se sigue.
sin_log="-c log_statement=none -c log_min_duration_statement=-1 -c log_min_duration_sample=-1"
sin_log="$sin_log -c log_transaction_sample_rate=0 -c log_min_error_statement=panic"
sin_log="$sin_log -c pg_stat_statements.track_utility=off"
opciones="${PGOPTIONS:-}"
if PGOPTIONS="$opciones $sin_log" psql -U "$PGUSER_ADMIN" -Atc 'select 1' postgres >/dev/null 2>&1; then
  opciones="$opciones $sin_log"
else
  echo "[WARN] no se pudo desactivar el log de sentencias en la sesion: revisar log_statement"
fi

rotados=""
completo=0
resumen() {
  if [ "$completo" -eq 1 ]; then return; fi
  pendientes=""
  for u in $USUARIOS; do
    case " $rotados " in *" $u "*) ;; *) pendientes="$pendientes $u" ;; esac
  done
  echo
  echo "[FAIL] la rotacion no se completo"
  echo "  Rotados:${rotados:- ninguno}"
  echo "  Sin rotar o sin confirmar:${pendientes:- ninguno}"
  echo "  URLs de los rotados: $SALIDA"
  echo "  Se puede corregir la causa y volver a ejecutar (genera contrasenas nuevas para todos)."
}
trap resumen EXIT

while IFS='|' read -r usuario base variables; do
  # hex: sin caracteres que haya que escapar en una URL
  clave="$(openssl rand -hex 24)"
  # la clave viaja por entorno (no por argv) para que no aparezca en `ps`
  if ! PGOPTIONS="$opciones" ROTAR_PW="$clave" \
       psql -U "$PGUSER_ADMIN" -v ON_ERROR_STOP=1 -v rol="$usuario" postgres >/dev/null <<'SQL'
\getenv pw ROTAR_PW
ALTER ROLE :"rol" WITH PASSWORD :'pw';
SQL
  then
    echo "[FAIL] no se pudo rotar la contrasena de $usuario"
    exit 1
  fi
  rotados="$rotados $usuario"
  for variable in $variables; do
    printf '%s=postgresql+asyncpg://%s:%s@%s:%s/%s\n' "$variable" "$usuario" "$clave" "$HOST" "$PORT" "$base" >> "$SALIDA"
  done
  echo "[OK] rotada la contrasena de $usuario"
done <<EOF
$FILAS
EOF
completo=1

echo
echo "Listo. Las nuevas URLs estan en: $SALIDA (permisos 600)"
echo "Esas URLs solo se usan en servicios que YA conectan con estos usuarios y cuyo"
echo "usuario tiene permisos sobre las tablas: actualizar su URL y reiniciarlos"
echo "(incluidos los workers CTR). Antes de cambiar una URL, comprobar con que"
echo "usuario conecta hoy el servicio. Un servicio que conecta con otro usuario no se"
echo "ve afectado por la rotacion: no hay que cambiarle nada."
echo "Al terminar, borrar el archivo:"
echo "  shred -u $SALIDA   (o rm -f si no hay shred)"
echo "Verificar que las contrasenas viejas ya no entran:"
echo "  scripts/check-default-db-passwords.sh $HOST $PORT"
