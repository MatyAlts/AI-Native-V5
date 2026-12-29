#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

mkdir -p .dev-logs
: > .dev-logs/pids.txt

# Providers reales por default (sin mocks).
#  - LLM_PROVIDER=gemini: el ai-gateway resuelve la key via BYOK (en
#    admin UI) o env GEMINI_API_KEY. Sin key configurada el tutor da
#    error claro en lugar de canned mock.
#  - EMBEDDER=local: sentence-transformers + multilingual-e5-large.
#    CUDA_VISIBLE_DEVICES="" fuerza CPU (la GPU local puede no tener
#    memoria libre; CPU es lento la primera vez pero estable).
#  - STORAGE=s3: MinIO local (corre en docker-compose.dev.yml :9000).
#    Las credenciales por default son minioadmin/minioadmin, alineadas
#    con `content-service/config.py` defaults.
#  - RERANKER=identity sigue siendo el default — no es mock, es
#    passthrough (sin reranking, el order del vector search se respeta).
#
# Override puntual: `LLM_PROVIDER=mock bash scripts/dev-start-all.sh`
# si necesitás canned responses para tests deterministicos.
# El default de ENVIRONMENT del execution-service es `production` (exige RUNNER_TOKEN
# e imagenes por digest): el dev loop y el smoke de CI corren en modo desarrollo.
export ENVIRONMENT="${ENVIRONMENT:-development}"
export LLM_PROVIDER="${LLM_PROVIDER:-gemini}"
export EMBEDDER="${EMBEDDER:-local}"
export RERANKER="${RERANKER:-identity}"
export STORAGE="${STORAGE:-s3}"
export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-}"
export S3_ENDPOINT="${S3_ENDPOINT:-http://127.0.0.1:9000}"
if [ "$STORAGE" != "mock" ] && { [ -z "${S3_ACCESS_KEY:-}" ] || [ -z "${S3_SECRET_KEY:-}" ]; }; then
  echo "[warn] faltan S3_ACCESS_KEY/S3_SECRET_KEY: se usan las credenciales de desarrollo de MinIO" >&2
fi
export S3_ACCESS_KEY="${S3_ACCESS_KEY:-minioadmin}"
export S3_SECRET_KEY="${S3_SECRET_KEY:-minioadmin}"
export S3_BUCKET_MATERIALS="${S3_BUCKET_MATERIALS:-materials}"

# Imagen del sandbox de Java (ADR-060). Se baja ACA, antes de arrancar nada.
#
# `docker_runner.py` aplica el wall-time limit (10s por default) sobre el
# `docker run` ENTERO, y si la imagen no esta local ese `docker run` incluye
# bajar ~450MB. O sea: la primera corrida de Java de una maquina limpia se come
# la descarga adentro del presupuesto de ejecucion del alumno y muere por
# timeout — indistinguible de un bucle infinito.
#
# Best-effort a proposito: sin Docker vivo el resto del stack arranca igual
# (las corridas dan `infrastructure_failure`, que es el camino ya cubierto).
JAVA_IMAGE="${JAVA_IMAGE:-eclipse-temurin:21-jdk}"
echo "[pull] ${JAVA_IMAGE} (sandbox de Java — evita que la descarga entre en el timeout)"
docker pull "${JAVA_IMAGE}" || echo "[warn] no se pudo bajar ${JAVA_IMAGE}; las corridas de Java van a fallar"

# Imagen de Python (HU-015). Misma razon que la de Java: sin bajarla antes, la
# primera correccion con IA de un ejercicio de Python se come la descarga
# dentro del wall-time y muere por timeout.
PYTHON_IMAGE="${PYTHON_IMAGE:-python:3.12-slim}"
echo "[pull] ${PYTHON_IMAGE} (sandbox de Python para la correccion con IA)"
docker pull "${PYTHON_IMAGE}" || echo "[warn] no se pudo bajar ${PYTHON_IMAGE}; la correccion con IA de Python va a fallar"

# Imagen de PSeInt (HU-030). Opcional: sin ella la correccion con IA de PSeInt
# sale "sin ejecutar" y todo lo demas anda. En local se construye desde el
# repo (el interprete vive en packages/pseint); si ya hay una PSEINT_IMAGE
# exportada, se respeta.
if [ -z "${PSEINT_IMAGE:-}" ]; then
  echo "[build] pseint-sandbox:dev (sandbox de PSeInt para la correccion con IA)"
  if docker build -q -f infrastructure/pseint-sandbox.Dockerfile -t pseint-sandbox:dev . >/dev/null; then
    export PSEINT_IMAGE="pseint-sandbox:dev"
  else
    echo "[warn] no se pudo construir la imagen de PSeInt; la correccion con IA de PSeInt va a salir sin ejecutar"
  fi
fi

# Roles de base por servicio (ANV5-DB-001). Con ROLES_DE_SERVICIO=1 cada servicio
# entra a la base con SU rol (`svc_*`, creados por
# infrastructure/postgres/roles-de-servicio.sql) y recibe solo las URLs que usa,
# en vez del mismo usuario para todos. Asi corre el smoke del CI: es lo que
# prueba que los servicios andan sin superusuario y con el aislamiento por tenant
# aplicado. Sin la variable no cambia nada: cada servicio usa las URLs del entorno.
# Pide las siete SVC_*_DB_PASSWORD; host y puerto salen de ROLES_PGHOST y
# ROLES_PGPORT (default 127.0.0.1:5432).
url_de_rol() { # <servicio> <base>
  local var="SVC_$(echo "$1" | tr '[:lower:]' '[:upper:]')_DB_PASSWORD"
  if [ -z "${!var:-}" ]; then echo "ERROR: ROLES_DE_SERVICIO=1 pide ${var}" >&2; exit 3; fi
  echo "postgresql+asyncpg://svc_$1:${!var}@${ROLES_PGHOST:-127.0.0.1}:${ROLES_PGPORT:-5432}/$2"
}

if [ "${ROLES_DE_SERVICIO:-0}" = "1" ]; then
  for rol in ACADEMIC EVALUATION CTR CLASSIFIER CONTENT ANALYTICS AIGATEWAY; do
    var="SVC_${rol}_DB_PASSWORD"
    if [ -z "${!var:-}" ]; then echo "ERROR: ROLES_DE_SERVICIO=1 pide ${var}" >&2; exit 3; fi
  done
fi

# Imprime las asignaciones VAR=valor que `env` le pone a un servicio. Vacio si
# ROLES_DE_SERVICIO no esta prendida o el servicio no usa ninguna base.
urls_del_servicio() { # <nombre>
  [ "${ROLES_DE_SERVICIO:-0}" = "1" ] || return 0
  case "$1" in
    academic-service)   echo "ACADEMIC_DB_URL=$(url_de_rol academic academic_main)" ;;
    evaluation-service) echo "ACADEMIC_DB_URL=$(url_de_rol evaluation academic_main)" ;;
    analytics-service)
      echo "ACADEMIC_DB_URL=$(url_de_rol analytics academic_main)"
      echo "CTR_STORE_URL=$(url_de_rol analytics ctr_store)"
      echo "CLASSIFIER_DB_URL=$(url_de_rol analytics classifier_db)" ;;
    ctr-service|ctr-worker)
      echo "CTR_DB_URL=$(url_de_rol ctr ctr_store)"
      echo "CTR_STORE_URL=$(url_de_rol ctr ctr_store)"
      echo "ACADEMIC_DB_URL=$(url_de_rol ctr academic_main)" ;;
    classifier-service)
      echo "CLASSIFIER_DB_URL=$(url_de_rol classifier classifier_db)"
      echo "ACADEMIC_DB_URL=$(url_de_rol classifier academic_main)" ;;
    content-service)    echo "CONTENT_DB_URL=$(url_de_rol content content_db)" ;;
    ai-gateway)         echo "ACADEMIC_DB_URL=$(url_de_rol aigateway academic_main)" ;;
  esac
}

start_svc() {
  local module="$1"
  local port="$2"
  local name="$3"
  local log=".dev-logs/${name}.log"
  local urls
  urls="$(urls_del_servicio "${name}")"
  echo "[start] ${name} :${port}"
  # shellcheck disable=SC2086  # una asignacion por linea, sin espacios adentro
  env ${urls} uv run uvicorn "${module}:app" --host 127.0.0.1 --port "${port}" --log-level info \
    > "${log}" 2>&1 &
  echo "$!:${name}:${port}" >> .dev-logs/pids.txt
}

start_ctr_worker() {
  local partition="$1"
  local log=".dev-logs/ctr-worker-${partition}.log"
  local urls
  urls="$(urls_del_servicio ctr-worker)"
  echo "[start] ctr-worker partition=${partition}"
  # shellcheck disable=SC2086
  env ${urls} uv run python -m ctr_service.workers.partition_worker --partition "${partition}" \
    > "${log}" 2>&1 &
  echo "$!:ctr-worker-${partition}:worker" >> .dev-logs/pids.txt
}

# 13 servicios HTTP (identity-service deprecated por ADR-041; enrollment-service por ADR-030)
start_svc api_gateway.main                    8000 api-gateway
start_svc academic_service.main               8002 academic-service
start_svc evaluation_service.main             8004 evaluation-service
start_svc analytics_service.main              8005 analytics-service
start_svc tutor_service.main                  8006 tutor-service
start_svc ctr_service.main                    8007 ctr-service
start_svc classifier_service.main             8008 classifier-service
start_svc content_service.main                8009 content-service
start_svc governance_service.main             8010 governance-service
start_svc ai_gateway.main                     8011 ai-gateway
start_svc integrity_attestation_service.main  8012 integrity-attestation-service
# ADR-060: ejecucion server-side de Java en contenedores Docker efimeros. Este
# servicio NO monta el socket de Docker: le pide las corridas al runner.
start_svc execution_service.main              8013 execution-service
# Runner (ADR-060 D3): UNICO con acceso al socket de Docker. El
# execution-service NO lo monta — le habla por HTTP. Un socket-proxy no sirve:
# permitir POST /containers/create es permitir crear uno privilegiado.
start_svc execution_service.runner_main       8015 execution-runner

# 8 CTR partition workers (single-writer por particion, ADR-010)
for p in 0 1 2 3 4 5 6 7; do
  start_ctr_worker "$p"
done

echo ""
echo "Started 13 HTTP services + 8 CTR workers. Logs in .dev-logs/. PIDs in .dev-logs/pids.txt."
echo "Ejecucion (ADR-060): el runner (:8015) es el unico con acceso a Docker."
echo "         El execution-service (:8013) le habla por RUNNER_URL. En produccion"
echo "         va con RUNNER_TOKEN y el runner NO se expone fuera de la red interna."
echo "         Sin Docker vivo, /health/ready da 503 y las corridas devuelven"
echo "         infrastructure_failure — el resto del stack no se entera."
