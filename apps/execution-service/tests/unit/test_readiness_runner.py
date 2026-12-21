"""El readiness del execution-service mira al runner, no a Docker.

Este proceso no tiene el cliente de Docker ni el socket (ADR-060): el que corre
`docker run` es el execution-runner. Un check de Docker acá daba 503 siempre,
con el servicio sano.
"""

from __future__ import annotations

import httpx
import pytest
import respx
from execution_service.config import settings
from execution_service.routes import health
from fastapi import FastAPI
from fastapi.testclient import TestClient
from platform_observability import health as obs_health
from platform_observability.health import CheckResult

RUNNER = "http://runner.test:8015"


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(settings, "runner_url", RUNNER)
    obs_health._HTTP_CACHE.clear()

    async def redis_ok(_url: str) -> CheckResult:
        return CheckResult(ok=True, latency_ms=1)

    monkeypatch.setattr(health, "check_redis", redis_ok)
    app = FastAPI()
    app.include_router(health.router)
    with TestClient(app) as c:
        yield c
    obs_health._HTTP_CACHE.clear()


@respx.mock
def test_runner_vivo_da_ready(client: TestClient) -> None:
    respx.get(f"{RUNNER}/health/live").mock(
        return_value=httpx.Response(200, json={"status": "alive"})
    )
    r = client.get("/health/ready")
    assert r.status_code == 200
    body = r.json()
    assert body["checks"]["runner"]["ok"] is True
    assert "docker" not in body["checks"]


@respx.mock
def test_runner_caido_da_503(client: TestClient) -> None:
    respx.get(f"{RUNNER}/health/live").mock(side_effect=httpx.ConnectError("caido"))
    r = client.get("/health/ready")
    assert r.status_code == 503
    assert r.json()["checks"]["runner"]["ok"] is False


@respx.mock
def test_runner_responde_error_da_503(client: TestClient) -> None:
    respx.get(f"{RUNNER}/health/live").mock(return_value=httpx.Response(500))
    r = client.get("/health/ready")
    assert r.status_code == 503


def test_no_corre_docker_en_este_proceso() -> None:
    import inspect

    fuente = inspect.getsource(health)
    assert "create_subprocess_exec" not in fuente
    assert '"docker"' not in fuente
