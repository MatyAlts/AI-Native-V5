#!/bin/bash
# Prepara, sobre un Postgres descartable, las cuatro bases logicas y un rol de
# aplicacion SIN privilegios por base, para correr las verificaciones de
# aislamiento por tenant (scripts/check-rls.py y scripts/test-aislamiento-cruzado.py).
#
# Pasos (cada uno se puede repetir sobre un servidor limpio):
#   1. crea las bases y el helper apply_tenant_rls (infrastructure/postgres/init-dbs.sql);
#   2. migra las cuatro bases con el usuario administrador (las migraciones
#      necesitan superusuario: crean extensiones y definen parametros de sesion);
#   3. crea un rol por base (NOSUPERUSER NOBYPASSRLS, sin CREATE) con los permisos
#      de uso sobre las tablas ya migradas, y no deja conectar a PUBLIC.
#
# Entorno requerido:
#   PGHOST, PGPORT, PGUSER, PGPASSWORD     administrador del servidor descartable
#   RLS_PWD_ACADEMIC, RLS_PWD_CTR, RLS_PWD_CLASSIFIER, RLS_PWD_CONTENT
#                                          contrasenas de los roles de aplicacion
#                                          (generadas por quien llama; este script
#                                          no define ninguna)
# Opcional:
#   INIT_SQL    ruta del SQL de arranque (default infrastructure/postgres/init-dbs.sql)
#   SIN_MIGRAR  si vale 1, omite el paso 2 (cuando ya se migro)
#
# Salida: imprime en stdout las URLs de aplicacion como lineas KEY=VALUE.
set -euo pipefail

for v in PGHOST PGPORT PGUSER PGPASSWORD RLS_PWD_ACADEMIC RLS_PWD_CTR RLS_PWD_CLASSIFIER RLS_PWD_CONTENT; do
  if [ -z "${!v:-}" ]; then echo "ERROR: falta la variable $v" >&2; exit 3; fi
done

cd "$(dirname "$0")/.."
INIT_SQL="${INIT_SQL:-infrastructure/postgres/init-dbs.sql}"

# base:rol:variable-de-contrasena
BASES="academic_main:rls_academic:RLS_PWD_ACADEMIC ctr_store:rls_ctr:RLS_PWD_CTR classifier_db:rls_classifier:RLS_PWD_CLASSIFIER content_db:rls_content:RLS_PWD_CONTENT"

# El servidor es descartable: los usuarios duenos pueden quedar con las
# contrasenas de desarrollo (init-dbs.sql avisa). Exportar *_DB_PASSWORD o
# ENVIRONMENT para cambiarlo.
ENVIRONMENT="${ENVIRONMENT:-test}" psql -v ON_ERROR_STOP=1 -q -f "$INIT_SQL" >&2

if [ "${SIN_MIGRAR:-0}" != "1" ]; then
  url_admin() { echo "postgresql+asyncpg://${PGUSER}:${PGPASSWORD}@${PGHOST}:${PGPORT}/$1"; }
  ACADEMIC_DB_URL="$(url_admin academic_main)" CTR_DB_URL="$(url_admin ctr_store)" \
  CLASSIFIER_DB_URL="$(url_admin classifier_db)" CONTENT_DB_URL="$(url_admin content_db)" \
    bash scripts/migrate-all.sh >&2
fi

for entrada in $BASES; do
  IFS=: read -r base rol var <<< "$entrada"
  pwd_rol="${!var}"
  psql -v ON_ERROR_STOP=1 -q -d postgres >&2 <<SQL
DO \$\$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '${rol}') THEN
    CREATE ROLE ${rol} LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
  END IF;
END \$\$;
ALTER ROLE ${rol} PASSWORD '${pwd_rol}';
REVOKE CONNECT ON DATABASE ${base} FROM PUBLIC;
GRANT CONNECT ON DATABASE ${base} TO ${rol};
SQL
  psql -v ON_ERROR_STOP=1 -q -d "$base" >&2 <<SQL
GRANT USAGE ON SCHEMA public TO ${rol};
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO ${rol};
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO ${rol};
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO ${rol};
SQL
done

echo "ACADEMIC_DB_URL=postgresql+asyncpg://rls_academic:${RLS_PWD_ACADEMIC}@${PGHOST}:${PGPORT}/academic_main"
echo "CTR_DB_URL=postgresql+asyncpg://rls_ctr:${RLS_PWD_CTR}@${PGHOST}:${PGPORT}/ctr_store"
echo "CLASSIFIER_DB_URL=postgresql+asyncpg://rls_classifier:${RLS_PWD_CLASSIFIER}@${PGHOST}:${PGPORT}/classifier_db"
echo "CONTENT_DB_URL=postgresql+asyncpg://rls_content:${RLS_PWD_CONTENT}@${PGHOST}:${PGPORT}/content_db"
