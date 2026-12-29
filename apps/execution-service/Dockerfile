# Build stage: install dependencies with uv
FROM python:3.12-slim AS builder

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy

# Solo este paquete y los del workspace de los que depende, con las versiones
# de `uv.lock`. La etapa de build ve el repo entero (uv necesita el workspace
# completo para resolver); la imagen final copia solo lo que usa.
# Lo verifica scripts/check-dockerfiles-paquete.py.
COPY . /app
WORKDIR /app
RUN --mount=from=ghcr.io/astral-sh/uv:latest,source=/uv,target=/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    uv sync --package platform-execution-service --no-dev --frozen

# Runtime stage
FROM python:3.12-slim

COPY --from=builder /app/.venv /app/.venv
COPY --from=builder /app/packages/contracts /app/packages/contracts
COPY --from=builder /app/packages/observability /app/packages/observability
COPY --from=builder /app/packages/platform-ops /app/packages/platform-ops
COPY --from=builder /app/apps/execution-service /app/apps/execution-service
WORKDIR /app

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# Sin migraciones en el arranque: este servicio NO tiene base propia (el estado
# de las ejecuciones vive en Redis y el resultado se persiste via CTR). Si
# alguna vez la tuviera, la migracion NO va acá con tolerancia a error — el
# patron de "arrancar igual si la migracion falla" convierte un despliegue roto
# en uno aparentemente exitoso (tarea 2.5 de la change).
# Proceso sin privilegios: el codigo en /app queda de solo lectura y el
# servicio no escribe en disco (PYTHONDONTWRITEBYTECODE=1).
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app
USER app

# Version que informa Sentry. EasyPanel pasa GIT_SHA (el commit) en el build.
# Al final: si cambia, no invalida la cache de las capas de arriba.
ARG GIT_SHA=
ENV SERVICE_VERSION=$GIT_SHA

ENTRYPOINT ["/app/.venv/bin/python", "-m", "uvicorn", "execution_service.main:app", "--host", "0.0.0.0", "--port", "8013"]
