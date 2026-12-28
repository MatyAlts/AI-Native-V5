#!/bin/bash
# Restore de una o mas bases desde un backup de scripts/backup.sh, y reposicion
# de permisos, configuracion y chequeos (ANV5-INFRA-003).
#
# Uso:
#   ./restore.sh [--sobre-datos] <backup_dir> [database_name]
#
# Si se pasa database_name, solo restaura esa. Si no, restaura las 4 bases
# logicas que respalda backup.sh (ADR-003).
#
# Que hace, en orden. Todo lo que puede fallar sin tocar la base se comprueba
# ANTES de borrar nada:
#   1. Elige el volcado mas reciente de cada base y verifica su SHA-256 contra
#      el manifiesto del mismo backup.
#   2. Se niega a seguir si alguna base de destino ya tiene tablas, salvo que
#      se pase --sobre-datos. Esa es la confirmacion: no hay pregunta interactiva.
#   3. Descifra cada volcado `.age` con la identidad de BACKUP_AGE_IDENTITY_FILE
#      a una carpeta temporal que se borra al salir.
#   4. DROP DATABASE + CREATE DATABASE + pg_restore.
#   5. Repone la configuracion por base (ALTER DATABASE ... SET) guardada en el
#      backup.
#   6. Aplica infrastructure/postgres/roles-de-servicio.sql: roles `svc_*`, sus
#      permisos y los permisos por defecto.
#   7. Verifica: scripts/check-roles-de-servicio.py, scripts/check-rls.py
#      --runtime --strict (entrando con los roles `svc_*`) y los dos triggers
#      append-only de `events` en ctr_store. Si algo falla termina con exit 5.
#
# Duenos y permisos. Por default se restaura con --no-owner --no-privileges:
# todo queda a nombre de PG_ADMIN_USER, que tiene que ser el rol que migra (hoy
# `postgres`), y los permisos los da el paso 6. Los permisos de roles que no
# son de servicio (backup, lectores) y el `REVOKE CONNECT ... FROM PUBLIC` se
# reponen a mano: ver docs/runbooks/backups-y-restauracion.md.
# Con RESTORE_CONSERVAR_DUENOS=1 se restauran los duenos y permisos que lleva
# el volcado; sirve solo si todos esos roles ya existen en el servidor.
#
# Los dumps se llaman *.sql.gz pero son formato custom de pg_dump
# (backup.sh usa --format=custom --compress=9), no gzip: pg_restore los lee
# directo. Pasarlos por zcat los rompe ("not in gzip format").
#
# Variables de entorno:
#   PG_HOST, PG_PORT, PG_ADMIN_USER, PG_ADMIN_PASSWORD
#   BACKUP_AGE_IDENTITY_FILE  archivo con la identidad (clave privada) de age.
#                             Obligatoria si el backup esta cifrado. No se deja
#                             en el servidor: se trae para restaurar y se retira.
#   SVC_ACADEMIC_DB_PASSWORD, SVC_EVALUATION_DB_PASSWORD, SVC_CTR_DB_PASSWORD,
#   SVC_CLASSIFIER_DB_PASSWORD, SVC_CONTENT_DB_PASSWORD, SVC_ANALYTICS_DB_PASSWORD,
#   SVC_AIGATEWAY_DB_PASSWORD  las contrasenas de los roles de servicio (las
#                             mismas que usan los servicios; el paso 6 las fija).
#   RESTORE_CONSERVAR_DUENOS  ver arriba.
#   PYTHON_CMD                como correr los chequeos (default "uv run python").
#
# Codigos de salida: 2 uso o entorno incompleto, 3 checksum, 4 destino con
# datos sin --sobre-datos, 5 un chequeo posterior fallo, 1 otro error.

set -euo pipefail
umask 077

SOBRE_DATOS=0
POSICIONALES=()
for arg in "$@"; do
  case "$arg" in
    --sobre-datos) SOBRE_DATOS=1 ;;
    -*) echo "ERROR: opcion desconocida: $arg" >&2; exit 2 ;;
    *) POSICIONALES+=("$arg") ;;
  esac
done

USO="Uso: restore.sh [--sobre-datos] <backup_dir> [database_name]"
if [ "${#POSICIONALES[@]}" -lt 1 ] || [ "${#POSICIONALES[@]}" -gt 2 ]; then
  echo "$USO" >&2
  exit 2
fi
BACKUP_DIR="${POSICIONALES[0]}"
TARGET_DB=""
if [ "${#POSICIONALES[@]}" -eq 2 ]; then TARGET_DB="${POSICIONALES[1]}"; fi

PG_HOST="${PG_HOST:-postgres}"
PG_PORT="${PG_PORT:-5432}"
PG_ADMIN_USER="${PG_ADMIN_USER:-postgres}"
PG_ADMIN_PASSWORD="${PG_ADMIN_PASSWORD:?PG_ADMIN_PASSWORD es requerido}"
BACKUP_AGE_IDENTITY_FILE="${BACKUP_AGE_IDENTITY_FILE:-}"
RESTORE_CONSERVAR_DUENOS="${RESTORE_CONSERVAR_DUENOS:-0}"
read -ra PYTHON <<< "${PYTHON_CMD:-uv run python}"

if [ ! -d "$BACKUP_DIR" ]; then
  echo "ERROR: backup_dir no existe: $BACKUP_DIR" >&2
  exit 2
fi
BACKUP_DIR="$(cd "$BACKUP_DIR" && pwd)"
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
ROLES_SQL="$RAIZ/infrastructure/postgres/roles-de-servicio.sql"

# Misma lista que scripts/backup.sh. identity_realms ya no existe (ADR-041).
BASES=(
  "academic_main"
  "ctr_store"
  "classifier_db"
  "content_db"
)

# Si el caller especifico una sola DB, filtrar
if [ -n "$TARGET_DB" ]; then
  found=0
  for b in "${BASES[@]}"; do
    if [ "$b" = "$TARGET_DB" ]; then found=1; break; fi
  done
  if [ $found -eq 0 ]; then
    echo "ERROR: $TARGET_DB no es una base valida ($(IFS=,; echo "${BASES[*]}"))" >&2
    exit 2
  fi
  BASES=("$TARGET_DB")
fi

# ── Entorno: se comprueba todo antes de tocar nada ──
faltan=()
for v in SVC_ACADEMIC_DB_PASSWORD SVC_EVALUATION_DB_PASSWORD SVC_CTR_DB_PASSWORD \
         SVC_CLASSIFIER_DB_PASSWORD SVC_CONTENT_DB_PASSWORD SVC_ANALYTICS_DB_PASSWORD \
         SVC_AIGATEWAY_DB_PASSWORD; do
  if [ -z "${!v:-}" ]; then faltan+=("$v"); fi
done
if [ "${#faltan[@]}" -gt 0 ]; then
  echo "ERROR: faltan las contrasenas de los roles de servicio: ${faltan[*]}" >&2
  echo "       Sin ellas no se pueden reponer los permisos. No se restauro nada." >&2
  exit 2
fi
for herramienta in psql pg_restore sha256sum; do
  if ! command -v "$herramienta" >/dev/null 2>&1; then
    echo "ERROR: falta '$herramienta' en el PATH. No se restauro nada." >&2
    exit 2
  fi
done
if [ ! -f "$ROLES_SQL" ]; then
  echo "ERROR: no esta $ROLES_SQL. Correr desde un checkout del repo." >&2
  exit 2
fi

# ── 1. Elegir los volcados y verificar checksums ──
# Las tres listas van en paralelo con BASES.
DUMPS=()
MARCAS=()
hay_cifrados=0
for base in "${BASES[@]}"; do
  # shellcheck disable=SC2012  # nombres generados por backup.sh, sin espacios
  dump="$(ls -t "$BACKUP_DIR"/"${base}"-*.sql.gz.age "$BACKUP_DIR"/"${base}"-*.sql.gz 2>/dev/null | head -n 1 || true)"
  if [ -z "$dump" ]; then
    echo "ERROR: no hay volcado de $base en $BACKUP_DIR. No se restauro nada." >&2
    exit 2
  fi
  nombre="$(basename "$dump")"
  marca="${nombre#"${base}"-}"
  marca="${marca%%.*}"
  case "$dump" in *.age) hay_cifrados=1 ;; esac

  manifest="$BACKUP_DIR/manifest-${marca}.txt"
  if [ -f "$manifest" ]; then
    esperado="$(awk -v n="$nombre" '$2 == n {print $1}' "$manifest")"
    if [ -z "$esperado" ]; then
      echo "ERROR: $nombre no figura en $(basename "$manifest")" >&2
      exit 3
    fi
    actual="$(sha256sum "$dump" | awk '{print $1}')"
    if [ "$esperado" != "$actual" ]; then
      echo "ERROR: checksum no coincide para $nombre" >&2
      echo "  esperado: $esperado" >&2
      echo "  actual:   $actual" >&2
      exit 3
    fi
    echo "[OK] checksum de $nombre"
  else
    echo "AVISO: no hay manifest-${marca}.txt: $nombre se restaura sin verificar checksum"
  fi
  DUMPS+=("$dump")
  MARCAS+=("$marca")
done

if [ "$hay_cifrados" -eq 1 ]; then
  if [ -z "$BACKUP_AGE_IDENTITY_FILE" ] || [ ! -r "$BACKUP_AGE_IDENTITY_FILE" ]; then
    echo "ERROR: el backup esta cifrado y BACKUP_AGE_IDENTITY_FILE no apunta a un archivo legible." >&2
    echo "       No se restauro nada." >&2
    exit 2
  fi
  if ! command -v age >/dev/null 2>&1; then
    echo "ERROR: el backup esta cifrado y no esta el binario 'age' en el PATH." >&2
    exit 2
  fi
fi

export PGPASSWORD="$PG_ADMIN_PASSWORD"

psql_admin() {
  psql --host="$PG_HOST" --port="$PG_PORT" --username="$PG_ADMIN_USER" \
    --no-psqlrc -v ON_ERROR_STOP=1 "$@"
}
# consulta <base> <sql>: una sola columna, sin adornos.
consulta() {
  psql_admin --tuples-only --no-align --dbname="$1" --command="$2"
}

# ── 2. No pisar una base con datos sin confirmacion explicita ──
con_datos=()
for base in "${BASES[@]}"; do
  existe="$(consulta postgres "SELECT count(*) FROM pg_database WHERE datname = '$base'")"
  if [ "$existe" != "0" ]; then
    tablas="$(consulta "$base" "SELECT count(*) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema')")"
    if [ "$tablas" != "0" ]; then con_datos+=("$base ($tablas tablas)"); fi
  fi
done
if [ "${#con_datos[@]}" -gt 0 ]; then
  if [ "$SOBRE_DATOS" -ne 1 ]; then
    echo "ERROR: estas bases ya tienen tablas en $PG_HOST:$PG_PORT y se BORRARIAN:" >&2
    for linea in "${con_datos[@]}"; do echo "  - $linea" >&2; done
    echo "       Para restaurar encima, repetir con --sobre-datos. No se toco nada." >&2
    exit 4
  fi
  echo "AVISO: --sobre-datos. Se borran y se restauran en $PG_HOST:$PG_PORT:"
  for linea in "${con_datos[@]}"; do echo "  - $linea"; done
fi

# ── 3. Carpeta temporal para lo descifrado ──
TRABAJO="$(mktemp -d)"
trap 'rm -rf "$TRABAJO"' EXIT

# en_claro <archivo>: imprime la ruta del archivo listo para leer.
en_claro() {
  local origen="$1" destino
  case "$origen" in
    *.age)
      destino="$TRABAJO/$(basename "${origen%.age}")"
      age -d -i "$BACKUP_AGE_IDENTITY_FILE" -o "$destino" "$origen"
      echo "$destino"
      ;;
    *) echo "$origen" ;;
  esac
}

# ── 4. Restaurar ──
opciones_restore=(--exit-on-error)
if [ "$RESTORE_CONSERVAR_DUENOS" != "1" ]; then
  opciones_restore+=(--no-owner --no-privileges)
fi

i=0
for base in "${BASES[@]}"; do
  dump="${DUMPS[$i]}"
  i=$((i + 1))
  echo
  echo "Restaurando $base <- $(basename "$dump")"
  claro="$(en_claro "$dump")"

  psql_admin --quiet --dbname=postgres --command="DROP DATABASE IF EXISTS $base WITH (FORCE);"
  psql_admin --quiet --dbname=postgres --command="CREATE DATABASE $base;"
  pg_restore \
    --host="$PG_HOST" --port="$PG_PORT" --username="$PG_ADMIN_USER" \
    --dbname="$base" \
    "${opciones_restore[@]}" \
    "$claro"
  case "$dump" in *.age) rm -f "$claro" ;; esac
  echo "  [OK] $base restaurada"
done

# ── 5. Configuracion por base ──
# Del archivo guardado solo se ejecutan las lineas `ALTER DATABASE <base> SET`
# de las bases que se restauraron: cualquier otra cosa se ignora.
echo
echo "Configuracion por base"
# shellcheck disable=SC2012
config="$(ls -t "$BACKUP_DIR"/config-bases-"${MARCAS[0]}".sql.age "$BACKUP_DIR"/config-bases-"${MARCAS[0]}".sql 2>/dev/null | head -n 1 || true)"
config_sql="$TRABAJO/config-a-aplicar.sql"
: > "$config_sql"
if [ -n "$config" ]; then
  config_claro="$(en_claro "$config")"
  for base in "${BASES[@]}"; do
    grep -E "^ALTER DATABASE \"?${base}\"? SET " "$config_claro" >> "$config_sql" || true
  done
else
  echo "  AVISO: el backup no trae config-bases-${MARCAS[0]}.sql; se aplica la conocida."
  for base in "${BASES[@]}"; do
    # La fija la migracion 20260721_0002 del ctr-service.
    if [ "$base" = "ctr_store" ]; then
      echo "ALTER DATABASE ctr_store SET app.current_tenant = '';" >> "$config_sql"
    fi
  done
fi
if [ -s "$config_sql" ]; then
  psql_admin --quiet --dbname=postgres --file="$config_sql"
  echo "  [OK] $(wc -l < "$config_sql" | tr -d ' ') parametro(s) repuestos"
else
  echo "  [OK] nada que reponer"
fi

# ── 6. Roles de servicio y permisos ──
echo
echo "Roles de servicio y permisos (roles-de-servicio.sql)"
psql_admin --quiet --dbname=postgres --file="$ROLES_SQL" >/dev/null
echo "  [OK] aplicado"

# ── 7. Chequeos ──
echo
echo "Chequeos posteriores"
fallos=()
cd "$RAIZ"

if "${PYTHON[@]}" scripts/check-roles-de-servicio.py \
  --dsn "postgresql://${PG_ADMIN_USER}@${PG_HOST}:${PG_PORT}"; then
  echo "  [OK] check-roles-de-servicio"
else
  fallos+=("check-roles-de-servicio.py")
fi

# check-rls entra con los roles de servicio: asi comprueba, ademas de las
# policies, que el rol con el que corre cada servicio no saltea el RLS.
codificar() {
  printf '%s' "$1" | "${PYTHON[@]}" -c \
    'import sys, urllib.parse; print(urllib.parse.quote(sys.stdin.read(), safe=""))'
}
url_servicio() {
  echo "postgresql+asyncpg://$1:$(codificar "$2")@${PG_HOST}:${PG_PORT}/$3"
}
if ACADEMIC_DB_URL="$(url_servicio svc_academic "$SVC_ACADEMIC_DB_PASSWORD" academic_main)" \
   CTR_DB_URL="$(url_servicio svc_ctr "$SVC_CTR_DB_PASSWORD" ctr_store)" \
   CLASSIFIER_DB_URL="$(url_servicio svc_classifier "$SVC_CLASSIFIER_DB_PASSWORD" classifier_db)" \
   CONTENT_DB_URL="$(url_servicio svc_content "$SVC_CONTENT_DB_PASSWORD" content_db)" \
   "${PYTHON[@]}" scripts/check-rls.py --runtime --strict; then
  echo "  [OK] check-rls"
else
  fallos+=("check-rls.py")
fi

# Triggers append-only de `events` (ADR-010, runbook ctr-events-append-only).
triggers="$(consulta ctr_store "SELECT count(*) FROM pg_trigger WHERE tgrelid = 'events'::regclass AND NOT tgisinternal AND tgenabled = 'O' AND tgname IN ('trg_events_no_update_delete', 'trg_events_no_truncate')" || echo "error")"
if [ "$triggers" = "2" ]; then
  echo "  [OK] triggers append-only de events"
else
  echo "  [FAIL] triggers append-only de events: se esperaban 2 activos, hay $triggers" >&2
  fallos+=("triggers de events")
fi

echo
if [ "${#fallos[@]}" -gt 0 ]; then
  echo "ERROR: la restauracion termino pero fallaron chequeos: ${fallos[*]}" >&2
  echo "       No poner los servicios a andar contra estas bases hasta resolverlo." >&2
  exit 5
fi
echo "Restore completado y verificado."
