#!/bin/bash
# Backup completo del piloto: 4 bases Postgres + Redis (CTR streams + sessions)
# + MinIO (materiales RAG + archive CTR) + attestations Ed25519 (ADR-021).
#
# Uso:
#   ./backup.sh [target_dir]
#
# Por default guarda en /var/backups/platform/{YYYY-MM-DD}/
#
# CIFRADO (ANV5-INFRA-003). Cada archivo se cifra con `age` ANTES de quedar en
# el destino y de subirse. Se cifra con clave publica: el servidor solo tiene
# el destinatario (`age1...`), la clave privada vive fuera y hace falta recien
# para restaurar (scripts/restore.sh). Sin destinatario o sin el binario `age`
# el script termina con error antes de volcar nada: no existe el backup en
# claro "por las dudas". Lo unico que queda sin cifrar es el manifiesto, que
# lleva nombres de archivo y sus SHA-256.
#
# Variables de entorno (sobrescribir si hace falta):
#   BACKUP_AGE_RECIPIENT (obligatoria): destinatario publico de age. Admite
#     varios separados por espacio (por ejemplo, dos custodios).
#   BACKUP_SIN_CIFRAR: solo para desarrollo local. Con el valor exacto
#     "solo-desarrollo-local" deja los archivos en claro y avisa. No se puede
#     combinar con BACKUP_AGE_RECIPIENT ni con REMOTE_BACKUP_URL: en claro no
#     se sube nada.
#   PG_HOST, PG_PORT, PG_BACKUP_USER, PG_BACKUP_PASSWORD
#     El rol de backup necesita BYPASSRLS (o ser superusuario): las tablas con
#     tenant_id tienen RLS forzado y `pg_dump`, que desactiva row_security para
#     no volcar de menos, falla si el rol no puede saltearlo. Ese rol lee todos
#     los tenants: su contrasena se custodia como la de `postgres`. Ver
#     docs/runbooks/backups-y-restauracion.md.
#   REDIS_HOST (default redis), REDIS_PORT (default 6379), REDIS_PASSWORD (opcional)
#   MINIO_HOST (default minio:9000), MINIO_ACCESS_KEY, MINIO_SECRET_KEY,
#     MINIO_BUCKETS (CSV; default "materials,correcciones": los buckets que usan
#     content-service (S3_BUCKET_MATERIALS) y evaluation-service
#     (S3_BUCKET_CORRECCIONES))
#   ATTESTATIONS_DIR (default /var/lib/platform/attestations)
#   REMOTE_BACKUP_URL (opcional; ej "s3://bucket/path" o "b2://bucket/path"):
#     si esta definida, sube los archivos cifrados y el manifiesto con
#     `aws s3 sync` o `rclone copy`. Sin esta var, el backup queda solo en el
#     VPS y se pierde si el VPS muere (CRITICO para el piloto). Si esta
#     definida y la subida no se puede hacer (falta aws/rclone o protocolo no
#     soportado), el script termina con exit 1: la copia local queda, pero el
#     backup no cuenta como completo.
#
# Si el volcado de una base falla, sale vacio o no tiene el formato esperado,
# el script termina con error y NO sube nada.
#
# Para piloto-2 (VPS UTN sin K8s) corre via systemd timer diario
# (infrastructure/systemd/platform-backup.{service,timer}). Si el deploy es
# EasyPanel-managed (sin acceso a systemd del host), corre en el contenedor con
# cron de scripts/backup-cron/: ver docs/runbooks/backups-y-restauracion.md.

set -euo pipefail
umask 077

PG_HOST="${PG_HOST:-postgres}"
PG_PORT="${PG_PORT:-5432}"
PG_BACKUP_USER="${PG_BACKUP_USER:-backup_user}"
PG_BACKUP_PASSWORD="${PG_BACKUP_PASSWORD:?PG_BACKUP_PASSWORD es requerido}"
REDIS_HOST="${REDIS_HOST:-redis}"
REDIS_PORT="${REDIS_PORT:-6379}"
REDIS_PASSWORD="${REDIS_PASSWORD:-}"
MINIO_HOST="${MINIO_HOST:-minio:9000}"
MINIO_ACCESS_KEY="${MINIO_ACCESS_KEY:-}"
MINIO_SECRET_KEY="${MINIO_SECRET_KEY:-}"
MINIO_BUCKETS="${MINIO_BUCKETS:-materials,correcciones}"
ATTESTATIONS_DIR="${ATTESTATIONS_DIR:-/var/lib/platform/attestations}"
REMOTE_BACKUP_URL="${REMOTE_BACKUP_URL:-}"
BACKUP_AGE_RECIPIENT="${BACKUP_AGE_RECIPIENT:-}"
BACKUP_SIN_CIFRAR="${BACKUP_SIN_CIFRAR:-}"

TARGET_DIR="${1:-/var/backups/platform/$(date +%Y-%m-%d)}"
TIMESTAMP="$(date +%Y%m%d-%H%M%S)"

# Las 4 bases logicas separadas (ADR-003). content_db agregada en 2026-05-19
# (estaba ausente — gap detectado en auditoria pre-prod, materiales del piloto
# vivian en content_db sin estrategia de backup). identity_realms removida
# (ADR-041: identity-service deprecated, auth movida a api-gateway).
BASES=(
  "academic_main"
  "ctr_store"
  "classifier_db"
  "content_db"
)

# ── Cifrado: se decide antes de volcar nada ──
CIFRAR=1
AGE_ARGS=()
if [ -n "$BACKUP_SIN_CIFRAR" ]; then
  if [ "$BACKUP_SIN_CIFRAR" != "solo-desarrollo-local" ]; then
    echo "ERROR: BACKUP_SIN_CIFRAR solo admite el valor 'solo-desarrollo-local'." >&2
    exit 2
  fi
  if [ -n "$BACKUP_AGE_RECIPIENT" ]; then
    echo "ERROR: BACKUP_SIN_CIFRAR y BACKUP_AGE_RECIPIENT a la vez. Definir una sola." >&2
    exit 2
  fi
  if [ -n "$REMOTE_BACKUP_URL" ]; then
    echo "ERROR: un backup sin cifrar no se sube. Quitar REMOTE_BACKUP_URL o cifrar." >&2
    exit 2
  fi
  CIFRAR=0
  echo "==================================================================" >&2
  echo "AVISO: BACKUP SIN CIFRAR (BACKUP_SIN_CIFRAR=solo-desarrollo-local)." >&2
  echo "Los volcados quedan EN CLARO en $TARGET_DIR, con los datos de todos" >&2
  echo "los tenants. Solo para desarrollo local. Nunca en un servidor real." >&2
  echo "==================================================================" >&2
else
  if [ -z "$BACKUP_AGE_RECIPIENT" ]; then
    echo "ERROR: falta BACKUP_AGE_RECIPIENT (destinatario publico de age)." >&2
    echo "       Sin destinatario no se hace el backup: no se guarda ni se sube en claro." >&2
    exit 2
  fi
  if ! command -v age >/dev/null 2>&1; then
    echo "ERROR: no esta el binario 'age' en el PATH. No se hace el backup en claro." >&2
    exit 2
  fi
  read -ra destinatarios <<< "$BACKUP_AGE_RECIPIENT"
  for destinatario in "${destinatarios[@]}"; do
    AGE_ARGS+=("-r" "$destinatario")
  done
fi

mkdir -p "$TARGET_DIR"

# Todo lo que esta en claro vive en esta carpeta, que se borra al salir, pase
# lo que pase. Al destino solo llega lo que paso por `publicar`.
TRABAJO="$(mktemp -d "$TARGET_DIR/.trabajo.XXXXXX")"
al_salir() {
  local codigo=$?
  rm -rf "$TRABAJO"
  if [ "$codigo" -ne 0 ]; then
    echo "ERROR: backup incompleto (codigo $codigo). No contar con $TARGET_DIR." >&2
  fi
}
trap al_salir EXIT

PUBLICADOS=()

# publicar <archivo en claro dentro de TRABAJO> <nombre final>
# Cifrando: deja <nombre>.age en el destino y borra el claro. Sin cifrar
# (desarrollo local): mueve el archivo tal cual.
publicar() {
  local origen="$1" nombre="$2" destino
  if [ "$CIFRAR" -eq 1 ]; then
    destino="$TARGET_DIR/$nombre.age"
    age "${AGE_ARGS[@]}" -o "$TRABAJO/$nombre.age" "$origen"
    if [ ! -s "$TRABAJO/$nombre.age" ]; then
      echo "ERROR: age no produjo $nombre.age" >&2
      exit 1
    fi
    mv "$TRABAJO/$nombre.age" "$destino"
    rm -f "$origen"
  else
    destino="$TARGET_DIR/$nombre"
    mv "$origen" "$destino"
  fi
  PUBLICADOS+=("$(basename "$destino")")
  echo "  [OK] $(basename "$destino") ($(du -h "$destino" | cut -f1))"
}

echo "Platform backup -> $TARGET_DIR (timestamp $TIMESTAMP)"
echo

export PGPASSWORD="$PG_BACKUP_PASSWORD"

psql_backup() {
  psql --host="$PG_HOST" --port="$PG_PORT" --username="$PG_BACKUP_USER" \
    --no-psqlrc --tuples-only --no-align -v ON_ERROR_STOP=1 "$@"
}

# El rol tiene que poder saltear RLS. Sin eso pg_dump corta en la primera
# tabla con tenant_id; se comprueba antes para dar un error claro.
saltea_rls="$(psql_backup --dbname="${BASES[0]}" \
  --command="SELECT (rolsuper OR rolbypassrls) FROM pg_roles WHERE rolname = current_user")"
if [ "$saltea_rls" != "t" ]; then
  echo "ERROR: el rol $PG_BACKUP_USER no tiene BYPASSRLS ni es superusuario." >&2
  echo "       No puede volcar las tablas con RLS forzado. Ver" >&2
  echo "       docs/runbooks/backups-y-restauracion.md, 'El rol de backup'." >&2
  exit 1
fi

for base in "${BASES[@]}"; do
  nombre="${base}-${TIMESTAMP}.sql.gz"
  claro="$TRABAJO/$nombre"
  echo "Dumping $base"

  # --format=custom permite restore selectivo (tabla por tabla). El volcado
  # lleva duenos y permisos: restore.sh decide si los usa.
  if ! pg_dump \
    --host="$PG_HOST" \
    --port="$PG_PORT" \
    --username="$PG_BACKUP_USER" \
    --format=custom \
    --compress=9 \
    --file="$claro" \
    "$base"; then
    echo "ERROR: pg_dump fallo para $base. No se sube nada." >&2
    exit 1
  fi
  if [ ! -s "$claro" ]; then
    echo "ERROR: el volcado de $base salio vacio. No se sube nada." >&2
    exit 1
  fi
  if [ "$(head -c 5 "$claro")" != "PGDMP" ]; then
    echo "ERROR: el volcado de $base no es un archivo custom de pg_dump. No se sube nada." >&2
    exit 1
  fi
  publicar "$claro" "$nombre"
done

# ── Configuracion por base (ALTER DATABASE ... SET) ──
# pg_dump de una base no la incluye. restore.sh la repone despues de recrear
# las bases (hoy: app.current_tenant en ctr_store).
config="$TRABAJO/config-bases-${TIMESTAMP}.sql"
echo
echo "Configuracion por base"
{
  echo "-- Configuracion por base al momento del backup (pg_db_role_setting)."
  psql_backup --dbname="${BASES[0]}" --command="
    SELECT format('ALTER DATABASE %I SET %s = %L;', d.datname,
                  split_part(c.cfg, '=', 1), substr(c.cfg, strpos(c.cfg, '=') + 1))
    FROM pg_db_role_setting s
    JOIN pg_database d ON d.oid = s.setdatabase
    CROSS JOIN LATERAL unnest(s.setconfig) AS c(cfg)
    WHERE s.setrole = 0
      AND d.datname IN ('academic_main', 'ctr_store', 'classifier_db', 'content_db')
    ORDER BY 1"
} > "$config"
publicar "$config" "config-bases-${TIMESTAMP}.sql"

# ── Redis (CTR streams + sessions tutor + rate limit) ──
# RDB snapshot via BGSAVE. El stream `attestation.requests` y los sharded
# `ctr.p0..ctr.p7` viven aca; perderlos es perdida de eventos no drenados.
echo
echo "Redis BGSAVE -> snapshot RDB"
redis_args=("-h" "$REDIS_HOST" "-p" "$REDIS_PORT")
if [ -n "$REDIS_PASSWORD" ]; then
  redis_args+=("-a" "$REDIS_PASSWORD" "--no-auth-warning")
fi
if redis-cli "${redis_args[@]}" BGSAVE >/dev/null 2>&1; then
  # Esperar a que BGSAVE termine (max 60s)
  for _ in $(seq 1 60); do
    state=$(redis-cli "${redis_args[@]}" LASTSAVE 2>/dev/null || echo 0)
    sleep 1
    new_state=$(redis-cli "${redis_args[@]}" LASTSAVE 2>/dev/null || echo 0)
    [ "$new_state" -gt "$state" ] && break
  done
  # El archivo dump.rdb vive en el container redis; lo copiamos via docker cp
  # o asumimos volume montado en /backup-source/redis si corremos en sidecar.
  if [ -n "${REDIS_DUMP_PATH:-}" ] && [ -f "$REDIS_DUMP_PATH" ]; then
    redis_out="$TRABAJO/redis-dump-${TIMESTAMP}.rdb"
    cp "$REDIS_DUMP_PATH" "$redis_out"
    gzip -9 "$redis_out"
    publicar "$redis_out.gz" "redis-dump-${TIMESTAMP}.rdb.gz"
  else
    echo "  WARN: REDIS_DUMP_PATH no configurado o no existe: solo se disparo BGSAVE"
    echo "        Setear REDIS_DUMP_PATH=/path/to/dump.rdb (volume montado) para persistir"
  fi
else
  echo "  ERROR: redis-cli BGSAVE fallo: Redis no accesible o sin permisos"
fi

# ── MinIO (materiales RAG + PDF de correcciones) ──
# `mc mirror` clona los buckets a la carpeta de trabajo. mc se autoconfigura con alias.
if [ -n "$MINIO_ACCESS_KEY" ] && [ -n "$MINIO_SECRET_KEY" ] && command -v mc >/dev/null 2>&1; then
  echo
  echo "MinIO mc mirror -> buckets locales"
  mc alias set platform "http://$MINIO_HOST" "$MINIO_ACCESS_KEY" "$MINIO_SECRET_KEY" >/dev/null 2>&1 || true
  IFS=',' read -ra buckets <<< "$MINIO_BUCKETS"
  minio_target="$TRABAJO/minio"
  mkdir -p "$minio_target"
  for bucket in "${buckets[@]}"; do
    bucket="${bucket// /}"
    [ -z "$bucket" ] && continue
    echo "  Mirroring $bucket"
    # De un bucket vacio `mc mirror` no crea la carpeta, y sin ella el `du` de
    # abajo corta el script antes del manifiesto y de la subida.
    mkdir -p "$minio_target/$bucket"
    if mc mirror --quiet --overwrite "platform/$bucket" "$minio_target/$bucket/" 2>/dev/null; then
      size=$(du -sh "$minio_target/$bucket" 2>/dev/null | cut -f1)
      echo "    [OK] $size"
    else
      echo "    WARN: bucket $bucket no existe o sin permisos"
    fi
  done
  # Tarball para reducir count de objetos al subir a remoto
  if [ -d "$minio_target" ] && [ "$(ls -A "$minio_target" 2>/dev/null)" ]; then
    minio_archive="$TRABAJO/minio-${TIMESTAMP}.tar.gz"
    tar -czf "$minio_archive" -C "$TRABAJO" minio
    rm -rf "$minio_target"
    publicar "$minio_archive" "minio-${TIMESTAMP}.tar.gz"
  fi
else
  echo
  echo "WARN: MinIO backup salteado (faltan MINIO_ACCESS_KEY/SECRET_KEY o no hay 'mc' en PATH)"
fi

# ── Attestations Ed25519 (evidencia criptografica del piloto, ADR-021) ──
# Estos JSONL son la cadena de custodia firmada por integrity-attestation-service.
# Perderlos invalida la cadena criptografica del piloto — son insustituibles.
if [ -d "$ATTESTATIONS_DIR" ]; then
  echo
  echo "Archivando attestations Ed25519 desde $ATTESTATIONS_DIR"
  files=$(cd "$ATTESTATIONS_DIR" && ls -1 attestations-*.jsonl 2>/dev/null || true)
  if [ -n "$files" ]; then
    attestations_archive="$TRABAJO/attestations-${TIMESTAMP}.tar.gz"
    # shellcheck disable=SC2086  # una palabra por archivo, a proposito
    tar -czf "$attestations_archive" -C "$ATTESTATIONS_DIR" $files
    publicar "$attestations_archive" "attestations-${TIMESTAMP}.tar.gz"
  else
    echo "  WARN: no se encontraron archivos attestations-*.jsonl"
    echo "        Si es el primer dia del piloto-2 es normal. Si no, investigar urgente."
  fi
else
  echo
  echo "WARN: ATTESTATIONS_DIR no existe ($ATTESTATIONS_DIR): saltando backup de attestations"
fi

# Manifiesto con los SHA-256 de los archivos tal como quedan guardados (ya
# cifrados): restore.sh los verifica antes de descifrar.
manifest="$TARGET_DIR/manifest-${TIMESTAMP}.txt"
{
  echo "Platform backup manifest"
  echo "Timestamp: $TIMESTAMP"
  echo "Host: $PG_HOST:$PG_PORT"
  echo "Attestations source: $ATTESTATIONS_DIR"
  if [ "$CIFRAR" -eq 1 ]; then echo "Cifrado: age"; else echo "Cifrado: NO (desarrollo local)"; fi
  echo ""
  echo "Files (SHA-256):"
  (cd "$TARGET_DIR" && sha256sum "${PUBLICADOS[@]}")
} > "$manifest"

echo
echo "Manifiesto:"
cat "$manifest"
echo

# ── Upload off-site (CRITICO para sobrevivir muerte del VPS) ──
# Sin este paso, los backups viven en el mismo VPS que la prod: un crash o
# delete accidental se lleva todo. Soporta S3 (aws-cli) y B2/otros via rclone.
# Solo viajan los `.age` y los manifiestos: si en la carpeta del dia quedo un
# volcado en claro de una corrida vieja, no sube.
REMOTE_FAILED=0
if [ -n "$REMOTE_BACKUP_URL" ]; then
  echo "Sincronizando a $REMOTE_BACKUP_URL ..."
  case "$REMOTE_BACKUP_URL" in
    s3://*)
      if command -v aws >/dev/null 2>&1; then
        aws s3 sync "$TARGET_DIR/" "$REMOTE_BACKUP_URL/$(basename "$TARGET_DIR")/" --quiet \
          --exclude "*" --include "*.age" --include "manifest-*.txt"
        echo "  [OK] Subido via aws s3 sync"
      else
        echo "  ERROR: aws-cli no instalado para destino s3://" >&2
        REMOTE_FAILED=1
      fi
      ;;
    b2://*|gs://*|azure://*|rclone:*)
      if command -v rclone >/dev/null 2>&1; then
        # rclone usa su propia sintaxis: remote:bucket/path
        rclone_dest="${REMOTE_BACKUP_URL#rclone:}"
        rclone copy "$TARGET_DIR/" "$rclone_dest/$(basename "$TARGET_DIR")/" --quiet \
          --include "*.age" --include "manifest-*.txt"
        echo "  [OK] Subido via rclone"
      else
        echo "  ERROR: rclone no instalado para destino remoto" >&2
        REMOTE_FAILED=1
      fi
      ;;
    *)
      echo "  ERROR: protocolo no soportado en REMOTE_BACKUP_URL ($REMOTE_BACKUP_URL)" >&2
      echo "        Usar s3://, b2://, gs://, azure://, o rclone:remote-name" >&2
      REMOTE_FAILED=1
      ;;
  esac
else
  echo "WARN: REMOTE_BACKUP_URL no seteada: backup queda SOLO en el VPS."
  echo "      Si el VPS se cae, perdes todo. Configurar upload off-site."
fi

echo
if [ "$REMOTE_FAILED" -ne 0 ]; then
  echo "ERROR: backup local en $TARGET_DIR, pero NO se subio a $REMOTE_BACKUP_URL." >&2
  exit 1
fi
echo "Backup completado."
