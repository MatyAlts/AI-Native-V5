"""Los avisos de la política de contenido salen hacia Sentry sin datos del alumno.

El navegador manda la dirección completa de la página. El gateway arma un aviso
nuevo con los campos permitidos y lo reenvía; la ruta no pide sesión, así que
también se prueba que esté acotada y que la excepción no alcance a otra ruta.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import fakeredis.aioredis
import httpx
import pytest
from api_gateway.main import app as gateway_app
from api_gateway.main import instalar_auth_y_rate_limit
from api_gateway.middleware import user_rate_limiter
from api_gateway.routes import avisos_csp as ruta
from api_gateway.routes import proxy
from api_gateway.services.avisos_csp import (
    RUTA_AVISOS_CSP,
    ReenvioAvisosCsp,
    limpiar_aviso,
    url_de_sentry,
)
from fastapi import FastAPI
from starlette.testclient import TestClient

ID = "b1b1b1b1-0001-4001-8001-000000000001"
SITIO = "tutor.example.org"
PAGINA = f"https://{SITIO}/teacher/student-longitudinal?studentId={ID}"
DSN = "https://abc123@o1.ingest.example.io/42"


def _aviso(**cambios: Any) -> dict[str, Any]:
    """Aviso medido en Chromium, con la política en modo solo reporte."""
    informe = {
        "document-uri": PAGINA,
        "referrer": f"https://{SITIO}/inicio?studentId={ID}",
        "violated-directive": "img-src",
        "effective-directive": "img-src",
        "original-policy": "default-src 'self'; report-uri /x",
        "disposition": "report",
        "blocked-uri": f"https://otro-sitio.example/{ID}/x.png?dato={ID}",
        "line-number": 12,
        "column-number": 3,
        "source-file": f"https://{SITIO}/teacher/assets/app.js",
        "status-code": 200,
        "script-sample": f"alert('{ID}')",
    }
    informe.update(cambios)
    return {"csp-report": informe}


# ── Limpieza ───────────────────────────────────────────────────────────


def test_el_aviso_de_una_pagina_con_studentid_sale_sin_el() -> None:
    assert limpiar_aviso(_aviso(), SITIO) == {
        "document-uri": f"https://{SITIO}/teacher/student-longitudinal",
        "blocked-uri": "https://otro-sitio.example",
        "source-file": f"https://{SITIO}/teacher/assets/app.js",
        "effective-directive": "img-src",
        "violated-directive": "img-src",
        "disposition": "report",
        "line-number": 12,
        "column-number": 3,
        "status-code": 200,
    }


@pytest.mark.parametrize(
    ("original", "limpia"),
    [
        (f"https://{SITIO}/episodio/{ID}", f"https://{SITIO}/episodio/:id"),
        (f"https://{SITIO}/episodio/{ID.upper()}#x", f"https://{SITIO}/episodio/:id"),
        (f"https://{SITIO}:8443/a?b={ID}", f"https://{SITIO}:8443/a"),
        (f"https://ana:{ID}@{SITIO}/a", f"https://{SITIO}/a"),
        (f"https://otro.example/ruta/{ID}?x={ID}", "https://otro.example"),
        (f"https://{ID}.otro.example/x", "https://:id.otro.example"),
        (f"https://{SITIO}.otro.example/dato", f"https://{SITIO}.otro.example"),
        (f"blob:https://{SITIO}/{ID}", "blob"),
        ("data:image/png;base64,AAAA", "data"),
        ("about:srcdoc", "about"),
        (f"{ID}:x", ":id"),
        ("inline", "inline"),
        ("eval", "eval"),
        ("data", "data"),
        ("blob", "blob"),
        ("about", "about"),
    ],
)
def test_direcciones(original: str, limpia: str) -> None:
    aviso = limpiar_aviso(_aviso(**{"blocked-uri": original}), SITIO)
    assert aviso is not None
    assert aviso["blocked-uri"] == limpia


@pytest.mark.parametrize(
    "invalida", ["", "https://[", "https://", "Ana Perez", f"/x?studentId={ID}", ID, 7, None, []]
)
def test_una_direccion_que_no_se_puede_interpretar_se_omite(invalida: Any) -> None:
    aviso = limpiar_aviso(_aviso(**{"document-uri": invalida}), SITIO)
    assert aviso is not None
    assert "document-uri" not in aviso


def test_el_aviso_del_recuadro_del_docente_se_conserva() -> None:
    aviso = limpiar_aviso(
        _aviso(**{"document-uri": "about", "blocked-uri": "inline", "source-file": "about"}), SITIO
    )
    assert aviso is not None
    assert aviso["document-uri"] == "about"
    assert aviso["blocked-uri"] == "inline"


def test_campos_con_otra_forma_no_pasan() -> None:
    aviso = limpiar_aviso(
        _aviso(
            **{
                "violated-directive": f"img-src 'self' https://x.example/{ID}",
                "disposition": ID,
                "line-number": ID,
                "column-number": True,
                "status-code": 1.5,
                "campo-nuevo": ID,
            }
        ),
        SITIO,
    )
    assert aviso is not None
    assert aviso["violated-directive"] == "img-src"
    assert set(aviso) == {
        "document-uri",
        "blocked-uri",
        "source-file",
        "effective-directive",
        "violated-directive",
    }


@pytest.mark.parametrize(
    "cuerpo",
    [
        None,
        [],
        "x",
        {},
        {"csp-report": []},
        {"csp-report": {}},
        {"csp-report": {"document-uri": PAGINA}},
        {"csp-report": {"effective-directive": f"<{ID}>"}},
    ],
)
def test_lo_que_no_es_un_aviso_no_se_convierte(cuerpo: Any) -> None:
    assert limpiar_aviso(cuerpo, SITIO) is None


@pytest.mark.parametrize(
    ("dsn", "url"),
    [
        (DSN, "https://o1.ingest.example.io/api/42/security/?sentry_key=abc123"),
        ("", None),
        ("no-es-un-dsn", None),
        ("https://a@h.example/1/../2", None),
    ],
)
def test_el_destino_sale_del_dsn(dsn: str, url: str | None) -> None:
    assert url_de_sentry(dsn) == url


# ── Ruta ───────────────────────────────────────────────────────────────


class _Sentry:
    """Receptor que hace de Sentry."""

    def __init__(self) -> None:
        self.pedidos: list[httpx.Request] = []
        self.error: Exception | None = None
        self.codigo = 200

    def __call__(self, pedido: httpx.Request) -> httpx.Response:
        self.pedidos.append(pedido)
        if self.error is not None:
            raise self.error
        return httpx.Response(self.codigo)


@pytest.fixture(autouse=True)
def _limpiar_limiter_en_memoria():
    user_rate_limiter.reset()
    yield
    user_rate_limiter.reset()


@pytest.fixture
def sentry() -> _Sentry:
    return _Sentry()


class _RedisRoto:
    async def incr(self, *_: Any) -> int:
        raise ConnectionError("redis caido")

    expire = ttl = incr


def _cliente(
    sentry: _Sentry, *, maximo: int = 60, dsn: str = DSN, redis: Any = None, **middleware: Any
) -> TestClient:
    redis = redis or fakeredis.aioredis.FakeRedis(decode_responses=True)
    app = FastAPI()
    app.state.http_client = httpx.AsyncClient(transport=httpx.MockTransport(sentry))
    app.state.avisos_csp = ReenvioAvisosCsp(dsn=dsn, redis=redis, max_por_minuto=maximo)
    app.include_router(ruta.router)
    app.include_router(proxy.router)
    instalar_auth_y_rate_limit(
        app,
        jwt_options={"validator": None},
        rate_limit_redis=redis,
        user_rate_limit_enabled=True,
        **middleware,
    )
    return TestClient(app, base_url=f"https://{SITIO}")


def _mandar(cliente: TestClient, aviso: Any = None, **encabezados: str) -> httpx.Response:
    return cliente.post(
        RUTA_AVISOS_CSP,
        content=json.dumps(_aviso() if aviso is None else aviso),
        headers={"content-type": "application/csp-report", **encabezados},
    )


def test_sin_sesion_llega_limpio_y_sin_datos_del_pedido(sentry: _Sentry) -> None:
    respuesta = _mandar(
        _cliente(sentry),
        cookie=f"__session={ID}",
        referer=PAGINA,
        **{"x-user-id": ID, "x-forwarded-for": "203.0.113.9", "user-agent": "Navegador/1"},
    )

    assert respuesta.status_code == 204
    assert respuesta.content == b""
    [pedido] = sentry.pedidos
    assert str(pedido.url) == "https://o1.ingest.example.io/api/42/security/?sentry_key=abc123"
    assert pedido.headers["content-type"] == "application/csp-report"
    assert pedido.headers["user-agent"] == "Navegador/1"
    assert not {"cookie", "referer", "authorization"} & set(pedido.headers)
    assert not [n for n in pedido.headers if n.startswith("x-")]
    todo = str(pedido.url) + str(pedido.headers.raw) + pedido.content.decode()
    assert ID not in todo
    assert "203.0.113.9" not in todo
    assert json.loads(pedido.content)["csp-report"]["document-uri"] == (
        f"https://{SITIO}/teacher/student-longitudinal"
    )


def test_un_authorization_invalido_no_cambia_nada(sentry: _Sentry) -> None:
    respuesta = _mandar(_cliente(sentry), authorization="Bearer x")
    assert respuesta.status_code == 204
    assert "authorization" not in sentry.pedidos[0].headers


@pytest.mark.parametrize("cuerpo", [b"", b"no es json", b"\xff\xfe", b"[]", b"[" * 15_000])
def test_un_cuerpo_invalido_responde_204_y_no_se_reenvia(sentry: _Sentry, cuerpo: bytes) -> None:
    respuesta = _cliente(sentry).post(RUTA_AVISOS_CSP, content=cuerpo)
    assert respuesta.status_code == 204
    assert sentry.pedidos == []


def test_un_cuerpo_grande_responde_413(sentry: _Sentry) -> None:
    aviso = _aviso(**{"script-sample": "x" * 17_000})
    assert _mandar(_cliente(sentry), aviso).status_code == 413
    assert sentry.pedidos == []


def test_los_iguales_salen_una_vez_y_el_distinto_tambien(sentry: _Sentry) -> None:
    cliente = _cliente(sentry)
    for i in range(20):
        # Alumnos distintos en la misma pantalla: limpio, es el mismo aviso.
        otro = f"b1b1b1b1-0001-4001-8001-{i:012d}"
        aviso = _aviso(**{"document-uri": PAGINA.replace(ID, otro), "line-number": i})
        assert _mandar(cliente, aviso).status_code == 204
    assert _mandar(cliente, _aviso(**{"effective-directive": "font-src"})).status_code == 204

    directivas = [
        json.loads(p.content)["csp-report"]["effective-directive"] for p in sentry.pedidos
    ]
    assert directivas == ["img-src", "font-src"]


async def test_pasado_el_tope_se_descarta_y_no_ocupa_redis(sentry: _Sentry) -> None:
    servidor = fakeredis.FakeServer()
    redis = fakeredis.aioredis.FakeRedis(server=servidor, decode_responses=True)
    cliente = _cliente(sentry, maximo=3, redis=redis)
    for i in range(10):
        aviso = _aviso(**{"blocked-uri": f"https://sitio-{i}.example/x"})
        assert _mandar(cliente, aviso).status_code == 204
    assert len(sentry.pedidos) == 3
    # Otra conexion: la del cliente quedo atada al loop del TestClient.
    otra = fakeredis.aioredis.FakeRedis(server=servidor, decode_responses=True)
    assert len(await otra.keys("avisos-csp:visto:*")) == 3


def test_no_se_corta_por_los_limites_de_anonimos(sentry: _Sentry) -> None:
    cliente = _cliente(sentry)
    codigos = {_mandar(cliente).status_code for _ in range(130)}
    assert codigos == {204}


def test_el_limite_por_ip_si_lo_cuenta(sentry: _Sentry) -> None:
    cliente = _cliente(sentry, ip_rate_limit_per_minute=2)
    assert [_mandar(cliente).status_code for _ in range(3)] == [204, 204, 429]


def test_sin_redis_se_descarta(sentry: _Sentry) -> None:
    assert _mandar(_cliente(sentry, redis=_RedisRoto())).status_code == 204
    assert sentry.pedidos == []


@pytest.mark.parametrize("dsn", ["", "mal"])
def test_sin_destino_no_se_reenvia(sentry: _Sentry, dsn: str) -> None:
    assert _mandar(_cliente(sentry, dsn=dsn)).status_code == 204
    assert sentry.pedidos == []


@pytest.mark.parametrize(
    "falla", [httpx.ConnectError(f"fallo {PAGINA}"), httpx.ReadTimeout(PAGINA), ValueError(PAGINA)]
)
def test_con_sentry_caido_responde_204_y_el_log_no_trae_el_aviso(
    sentry: _Sentry, falla: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    sentry.error = falla
    with caplog.at_level(logging.DEBUG):
        assert _mandar(_cliente(sentry), referer=PAGINA).status_code == 204
    propios = [r for r in caplog.records if r.name.startswith("api_gateway")]
    assert [r.getMessage() for r in propios] == ["aviso_csp_no_reenviado"]
    assert propios[0].exc_info is None
    assert ID not in caplog.text


def test_si_sentry_rechaza_queda_una_advertencia(
    sentry: _Sentry, caplog: pytest.LogCaptureFixture
) -> None:
    sentry.codigo = 429
    assert _mandar(_cliente(sentry)).status_code == 204
    assert "aviso_csp_no_reenviado" in caplog.text


@pytest.mark.parametrize("metodo", ["GET", "PUT", "PATCH", "DELETE", "HEAD"])
def test_la_excepcion_de_sesion_es_solo_para_post(sentry: _Sentry, metodo: str) -> None:
    assert _cliente(sentry).request(metodo, RUTA_AVISOS_CSP).status_code == 401


@pytest.mark.parametrize(
    "path",
    [
        f"{RUTA_AVISOS_CSP}/",
        f"{RUTA_AVISOS_CSP}/otra",
        f"{RUTA_AVISOS_CSP}x",
        f"{RUTA_AVISOS_CSP}/..%2Fcomisiones",
        f"/{RUTA_AVISOS_CSP}",
        "/api/v1/AVISOS-CSP",
        "/api/v1/comisiones",
    ],
)
def test_la_excepcion_no_alcanza_a_otra_ruta(sentry: _Sentry, path: str) -> None:
    respuesta = _cliente(sentry).post(f"https://{SITIO}{path}", content=json.dumps(_aviso()))
    assert respuesta.status_code == 401
    assert sentry.pedidos == []


def test_la_app_real_atiende_la_ruta_antes_que_el_proxy() -> None:
    # Si la atendiera el proxy daria 404: no esta en el ROUTE_MAP.
    assert TestClient(gateway_app).post(RUTA_AVISOS_CSP, content=b"").status_code == 204
    assert isinstance(gateway_app.state.avisos_csp, ReenvioAvisosCsp)
