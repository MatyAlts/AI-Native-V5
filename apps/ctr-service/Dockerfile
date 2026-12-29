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
    uv sync --package platform-ctr-service --no-dev --frozen

# Runtime stage
FROM python:3.12-slim

COPY --from=builder /app/.venv /app/.venv
COPY --from=builder /app/packages/contracts /app/packages/contracts
COPY --from=builder /app/packages/observability /app/packages/observability
COPY --from=builder /app/packages/platform-ops /app/packages/platform-ops
COPY --from=builder /app/apps/ctr-service /app/apps/ctr-service
WORKDIR /app

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# Script dispatcher: arranca server HTTP (CTR_MODE=server default) o worker
# (CTR_MODE=worker + CTR_WORKER_PARTITION=N). Robusto contra overrides de
# docker-compose (EasyPanel) que pisarian el `command:` del compose y
# dejarian al python ejecutandose desde /usr/bin/ sin el venv activo.
COPY --from=builder /app/apps/ctr-service/docker-entrypoint.sh /usr/local/bin/ctr-entrypoint
RUN chmod +x /usr/local/bin/ctr-entrypoint

# Supervisor por particion (CTR_MODE=server): relanza el partition_worker si
# muere, en foreground y de a uno => single-writer preservado (ADR-010).
COPY --from=builder /app/apps/ctr-service/ctr-supervise-worker.sh /usr/local/bin/ctr-supervise-worker
RUN chmod +x /usr/local/bin/ctr-supervise-worker

# Proceso sin privilegios: el codigo en /app queda de solo lectura y el
# servicio no escribe en disco (PYTHONDONTWRITEBYTECODE=1).
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app
USER app

# Version que informa Sentry. EasyPanel pasa GIT_SHA (el commit) en el build.
# Al final: si cambia, no invalida la cache de las capas de arriba.
ARG GIT_SHA=
ENV SERVICE_VERSION=$GIT_SHA

ENTRYPOINT ["/usr/local/bin/ctr-entrypoint"]
