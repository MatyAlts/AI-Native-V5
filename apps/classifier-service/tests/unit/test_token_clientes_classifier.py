"""Las llamadas directas del classifier-service llevan el token de service-account.

No pasan por el api-gateway, así que no traen su firma: con
`REQUIRE_GATEWAY_SIGNATURE` prendido en el destino, sin el token darían 401.
"""

from __future__ import annotations

import contextlib
from uuid import uuid4

import httpx
import pytest
import respx
from classifier_service.auth import User
from classifier_service.config import settings
from classifier_service.routes.classify_ep import _fetch_episode_from_ctr
from classifier_service.services.clients import AIGatewayClient

AIGW = "http://ai-gateway:8011"


def _ai_gateway():
    route = respx.post(f"{AIGW}/api/v1/complete").mock(return_value=httpx.Response(500))
    return route, lambda: AIGatewayClient(AIGW).complete(
        messages=[], model="m", feature="f", tenant_id=uuid4()
    )


def _ctr():
    user = User(
        id=uuid4(), tenant_id=uuid4(), email="x@demo", roles=frozenset({"docente"}), realm="r"
    )
    episode_id = uuid4()
    route = respx.get(f"{settings.ctr_service_url}/api/v1/episodes/{episode_id}").mock(
        return_value=httpx.Response(500)
    )
    return route, lambda: _fetch_episode_from_ctr(episode_id, user)


TOKEN = "token-de-servicio-para-tests"
HEADER = "x-internal-service-token"


async def _headers_enviados(route: respx.Route, llamada) -> httpx.Headers:
    with contextlib.suppress(Exception):  # solo importa el request que salió
        await llamada()
    assert route.called
    return route.calls.last.request.headers


CASOS = {"ai_gateway": _ai_gateway, "ctr": _ctr}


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
