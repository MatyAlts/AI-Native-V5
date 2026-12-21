# Build stage: install dependencies with uv
FROM python:3.12-slim AS builder

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
RUN --mount=from=ghcr.io/astral-sh/uv:latest,source=/uv,target=/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --no-install-project --no-dev

COPY . /app
WORKDIR /app
RUN --mount=from=ghcr.io/astral-sh/uv:latest,source=/uv,target=/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    uv sync --all-packages --no-dev

# Runtime stage: distroless python
FROM python:3.12-slim

COPY --from=builder /app /app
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

ENTRYPOINT ["/usr/local/bin/ctr-entrypoint"]
