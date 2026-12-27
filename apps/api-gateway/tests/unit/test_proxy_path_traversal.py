"""El proxy rechaza los paths con segmentos `.` o `..` (ANV5-GW-001).

El destino se elige por el prefijo del path y el cliente HTTP resuelve los
`..` al reenviar: `/api/v1/audit/../events` entraba por el prefijo `audit` y
llegaba al servicio como `/api/v1/events`, una ruta que el `ROUTE_MAP` no
expone. En produccion el borde normaliza `../` y `%2e%2e/`, pero deja pasar la
barra codificada (`%2E%2E%2F`): por eso el control vive en el gateway.
"""

from __future__ import annotations

import asyncio
from urllib.parse import unquote

import httpx
import pytest
from api_gateway.config import settings
from api_gateway.routes import proxy
from api_gateway.routes.proxy import path_es_seguro, resolve_target, resolve_timeout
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


class _ClienteQueCuenta:
    """Doble del cliente compartido: anota cada URL que el proxy quiso pedir."""

    def __init__(self) -> None:
        self.urls: list[str] = []

    def build_request(self, method, url, **kwargs):
        self.urls.append(url)
        return object()

    async def send(self, request, stream: bool = False):
        return _Upstream()


def _app(cliente: _ClienteQueCuenta) -> FastAPI:
    app = FastAPI()
    app.include_router(proxy.router)
    app.state.http_client = cliente
    return app


async def _pedir(raw_path: str, cliente: _ClienteQueCuenta) -> int:
    """Manda `raw_path` tal cual, sin que el cliente de prueba lo normalice."""
    estado: dict[str, int] = {}

    cuerpo_entregado = False

    async def receive():
        nonlocal cuerpo_entregado
        if not cuerpo_entregado:
            cuerpo_entregado = True
            return {"type": "http.request", "body": b"", "more_body": False}
        # La respuesta en streaming espera aca la desconexion del cliente: se
        # queda esperando hasta que el propio envio la cancela.
        await asyncio.Event().wait()
        raise AssertionError("inalcanzable")

    async def send(mensaje):
        if mensaje["type"] == "http.response.start":
            estado["status"] = mensaje["status"]

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        # Lo mismo que hace el servidor: entrega el path decodificado una vez.
        "path": unquote(raw_path),
        "raw_path": raw_path.encode(),
        "query_string": b"",
        "headers": [],
        "client": ("127.0.0.1", 1),
        "server": ("test", 80),
    }
    await _app(cliente)(scope, receive, send)
    return estado["status"]


# Los nueve paths de la prueba. Todos entran por un prefijo expuesto y apuntan
# a una ruta que no lo esta.
_PATHS_DE_ATAQUE = [
    "/api/v1/audit/../events",
    "/api/v1/audit/%2e%2e/events",
    "/api/v1/audit/%2E%2E/events",
    "/api/v1/audit/.%2e/events",
    "/api/v1/audit/%2E%2E%2Fevents",
    "/api/v1/audit/..%5cevents",
    "/api/v1/audit/%252e%252e/events",
    "/api/v1/audit/%252E%252E%252Fevents",
    "/api/v1/byok/..%2f..%2f..%2fapi/v1/complete",
]


@pytest.mark.parametrize("raw_path", _PATHS_DE_ATAQUE)
async def test_path_de_ataque_no_llega_a_ningun_servicio(raw_path: str) -> None:
    cliente = _ClienteQueCuenta()

    status = await _pedir(raw_path, cliente)

    assert status in (400, 404)
    assert cliente.urls == []


@pytest.mark.parametrize(
    "raw_path",
    [
        "/api/v1/audit/./episodes",
        "/api/v1/audit//episodes",
        "/api/v1/audit/episodes/..",
        "/api/v1/audit/%2e",
        "/api/v1/audit\\episodes",
        "/api/v1/audit/%25252e%25252e/events",
    ],
)
async def test_otras_formas_ambiguas_dan_400(raw_path: str) -> None:
    cliente = _ClienteQueCuenta()

    status = await _pedir(raw_path, cliente)

    assert status == 400
    assert cliente.urls == []


@pytest.mark.parametrize(
    "raw_path",
    [
        "/api/v1/comisiones",
        "/api/v1/comisiones/",
        "/api/v1/comisiones/mis",
        "/api/v1/audit/episodes/8f0e3c1a-0000-4000-8000-000000000001/verify",
        "/api/v1/tareas-practicas-templates/abc/instances",
        "/api/v1/ejercicios/informe.final.v2",
        "/api/v1/materiales/nombre%20con%20espacios",
        "/api/v1/analytics/cohort/x/..y",
    ],
)
async def test_path_legitimo_se_reenvia(raw_path: str) -> None:
    cliente = _ClienteQueCuenta()

    status = await _pedir(raw_path, cliente)

    assert status == 200
    assert len(cliente.urls) == 1


async def test_el_cliente_real_no_lo_saltea() -> None:
    """Con httpx de punta a punta (que normaliza por su cuenta) el servicio
    tampoco recibe nada."""
    cliente = _ClienteQueCuenta()

    async with AsyncClient(transport=ASGITransport(app=_app(cliente)), base_url="http://test") as c:
        resp = await c.get("/api/v1/audit/%2E%2E%2Fevents")

    assert resp.status_code in (400, 404)
    assert cliente.urls == []


def test_el_rechazo_no_cuenta_que_rutas_existen() -> None:
    assert path_es_seguro("/api/v1/audit/episodes") is True
    assert path_es_seguro("/api/v1/audit/../events") is False
    assert path_es_seguro("/api/v1/no-existe/../events") is False


@pytest.mark.parametrize(
    ("path", "esperado"),
    [
        ("/api/v1/audit", settings.ctr_service_url),
        ("/api/v1/audit/episodes/x", settings.ctr_service_url),
        ("/api/v1/auditoria", None),
        ("/api/v1/audit-interno/x", None),
        ("/api/v1/byokx", None),
        ("/api/v1/tareas-practicas", settings.academic_service_url),
        ("/api/v1/tareas-practicas-templates", settings.academic_service_url),
        ("/api/v1/tareas-practicas-templates/abc", settings.academic_service_url),
        ("/api/v1/tareas-practicas-otra-cosa", None),
    ],
)
def test_el_prefijo_se_compara_por_segmento(path: str, esperado: str | None) -> None:
    assert resolve_target(path) == esperado


def test_el_timeout_largo_no_se_hereda_por_parecido_de_texto() -> None:
    largo = settings.proxy_long_running_timeout_seconds
    normal = settings.proxy_client_timeout_seconds

    assert resolve_timeout("/api/v1/ejercicios/generate") == largo
    assert resolve_timeout("/api/v1/ejercicios/generate-otra") == normal
