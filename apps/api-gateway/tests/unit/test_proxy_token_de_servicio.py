"""El gateway no reenvía un `X-Internal-Service-Token` que mande el cliente.

Ese header es la credencial de las llamadas directas entre servicios. Solo lo
ponen los servicios; uno que llega desde afuera se descarta antes del proxy.
"""

from __future__ import annotations

import httpx
from api_gateway.routes import proxy
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient


class _Upstream:
    status_code = 200
    headers = httpx.Headers({"content-type": "application/json"})
    content = b"{}"

    async def aread(self) -> bytes:
        return self.content

    async def aclose(self) -> None:
        return None


class _ClienteQueCaptura:
    def __init__(self) -> None:
        self.headers: dict[str, str] = {}

    def build_request(self, *args, **kwargs):
        self.headers = dict(kwargs["headers"])
        return object()

    async def send(self, request, stream: bool = False):
        return _Upstream()


async def test_descarta_el_token_que_manda_el_cliente() -> None:
    cliente = _ClienteQueCaptura()
    app = FastAPI()
    app.include_router(proxy.router)
    app.state.http_client = cliente

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        resp = await c.get(
            "/api/v1/comisiones",
            headers={"X-Internal-Service-Token": "forjado", "X-User-Id": "u-1"},
        )

    assert resp.status_code == 200
    reenviados = {k.lower() for k in cliente.headers}
    assert "x-internal-service-token" not in reenviados
    assert cliente.headers.get("x-user-id") == "u-1"


async def test_descarta_el_nombre_de_emisor_que_manda_el_cliente() -> None:
    """ANV5-AUTH-003: `X-Internal-Service-Name` también es solo de los servicios."""
    cliente = _ClienteQueCaptura()
    app = FastAPI()
    app.include_router(proxy.router)
    app.state.http_client = cliente

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        resp = await c.get(
            "/api/v1/comisiones",
            headers={"X-Internal-Service-Name": "tutor", "X-User-Id": "u-1"},
        )

    assert resp.status_code == 200
    assert "x-internal-service-name" not in {k.lower() for k in cliente.headers}
