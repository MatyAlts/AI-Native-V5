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


# Proceso sin privilegios: el codigo en /app queda de solo lectura y el
# servicio no escribe en disco (PYTHONDONTWRITEBYTECODE=1).
RUN useradd --system --uid 10001 --no-create-home --shell /usr/sbin/nologin app
USER app

ENTRYPOINT ["sh", "-c", "cd /app/apps/classifier-service 2>/dev/null || cd /app; python -m alembic upgrade head || echo 'WARN: alembic failed, continuing'; exec python -m uvicorn classifier_service.main:app --host 0.0.0.0 --port 8008"]
