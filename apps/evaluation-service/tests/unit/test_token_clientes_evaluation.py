"""Las llamadas directas del evaluation-service llevan el token de service-account.

No pasan por el api-gateway, así que no traen su firma: con
`REQUIRE_GATEWAY_SIGNATURE` prendido en el destino, sin el token darían 401.
"""

from __future__ import annotations

import contextlib
from uuid import uuid4

import httpx
import pytest
import respx
from evaluation_service.config import settings
from evaluation_service.services.clients import AIGatewayClient, GovernanceClient
from evaluation_service.services.correccion_pre_ejecucion import correr_tests

GOV = "http://governance:8010"
AIGW = "http://ai-gateway:8011"


def _governance():
    route = respx.get(f"{GOV}/api/v1/prompts/p/v1").mock(return_value=httpx.Response(500))
    return route, lambda: GovernanceClient(GOV).get_prompt("p", "v1")


def _ai_gateway():
    route = respx.post(f"{AIGW}/api/v1/complete").mock(return_value=httpx.Response(500))
    return route, lambda: AIGatewayClient(AIGW).complete(
        messages=[], model="m", feature="f", tenant_id=uuid4()
    )


def _execution():
    base = settings.execution_service_url.rstrip("/")
    route = respx.post(f"{base}/api/v1/executions").mock(return_value=httpx.Response(429))
    return route, lambda: correr_tests(
        ejercicio_id=uuid4(),
        codigo="x",
        comision_id=uuid4(),
        headers={"X-User-Roles": "docente,correccion_ia"},
    )


TOKEN = "token-de-servicio-para-tests"
HEADER = "x-internal-service-token"


async def _headers_enviados(route: respx.Route, llamada) -> httpx.Headers:
    with contextlib.suppress(Exception):  # solo importa el request que salió
        await llamada()
    assert route.called
    return route.calls.last.request.headers


CASOS = {"governance": _governance, "ai_gateway": _ai_gateway, "execution": _execution}


@pytest.mark.parametrize("caso", sorted(CASOS))
@pytest.mark.parametrize(("token", "esperado"), [(TOKEN, TOKEN), ("", None)])
@respx.mock
async def test_header_de_servicio(
    monkeypatch: pytest.MonkeyPatch, caso: str, token: str, esperado: str | None
) -> None:
    monkeypatch.setattr(settings, "internal_service_token", token)
    route, llamada = CASOS[caso]()
    headers = await _headers_enviados(route, llamada)
    assert headers.get(HEADER) == esperado
