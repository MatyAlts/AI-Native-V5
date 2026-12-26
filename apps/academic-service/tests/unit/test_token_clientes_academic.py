"""Las llamadas directas del academic-service llevan el token de service-account.

No pasan por el api-gateway, así que no traen su firma: con
`REQUIRE_GATEWAY_SIGNATURE` prendido en el destino, sin el token darían 401.
"""

from __future__ import annotations

import contextlib
from uuid import uuid4

import httpx
import pytest
import respx
from academic_service.config import settings
from academic_service.services.ai_clients import ContentClient, GovernanceClient

GOV = "http://governance:8010"
CONTENT = "http://content:8009"


def _governance():
    route = respx.get(f"{GOV}/api/v1/prompts/p/v1").mock(return_value=httpx.Response(500))
    return route, lambda: GovernanceClient(GOV).get_prompt("p", "v1")


def _content():
    route = respx.post(f"{CONTENT}/api/v1/retrieve").mock(return_value=httpx.Response(500))
    return route, lambda: ContentClient(CONTENT).retrieve(
        "q", tenant_id=uuid4(), materia_id=uuid4()
    )


TOKEN = "token-de-servicio-para-tests"
HEADER = "x-internal-service-token"


async def _headers_enviados(route: respx.Route, llamada) -> httpx.Headers:
    with contextlib.suppress(Exception):  # solo importa el request que salió
        await llamada()
    assert route.called
    return route.calls.last.request.headers


CASOS = {"governance": _governance, "content": _content}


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


@respx.mock
async def test_la_busqueda_de_material_se_pide_como_cuenta_de_servicio() -> None:
    """`/api/v1/retrieve` del content-service no acepta roles de persona."""
    route, llamada = _content()
    headers = await _headers_enviados(route, llamada)
    assert headers.get("x-user-roles") == "academic_service"
