"""Regresión de ANV5-GW-002: JWKS acotado, límite por IP y tope de cuerpo.

- Tokens con `kid` desconocido no producen un pedido del JWKS por request.
- Una llave nueva que aparece por rotación sigue validando.
- El límite por IP corta antes de que el pedido llegue al validador de JWT.
- El proxy responde 413 a un cuerpo más grande que el tope, con y sin
  `Content-Length`, sin leerlo entero.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import fakeredis.aioredis
import httpx
import jwt
import pytest
from api_gateway.main import instalar_auth_y_rate_limit
from api_gateway.middleware.ip_rate_limit import ip_del_cliente
from api_gateway.routes import proxy
from api_gateway.services.jwt_validator import (
    JWKSCache,
    JWTValidationError,
    JWTValidator,
    JWTValidatorConfig,
)
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from jwt.algorithms import RSAAlgorithm
from starlette.testclient import TestClient

ISSUER = "http://keycloak/realms/demo_uni"
AUDIENCE = "platform-backend"
TENANT_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"


# ── JWKS ───────────────────────────────────────────────────────────────


def _par() -> dict[str, Any]:
    privada = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = privada.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode()
    return {"pem": pem, "publica": privada.public_key()}


@pytest.fixture(scope="module")
def par_a() -> dict[str, Any]:
    return _par()


@pytest.fixture(scope="module")
def par_b() -> dict[str, Any]:
    return _par()


def _jwk(par: dict[str, Any], kid: str) -> dict[str, Any]:
    datos: dict[str, Any] = json.loads(RSAAlgorithm.to_jwk(par["publica"]))
    datos["kid"] = kid
    return datos


def _token(par: dict[str, Any], kid: str) -> str:
    ahora = int(time.time())
    return jwt.encode(
        {
            "sub": "user-123",
            "email": "alice@uni-demo.edu",
            "iss": ISSUER,
            "aud": AUDIENCE,
            "iat": ahora,
            "exp": ahora + 300,
            "realm_access": {"roles": ["estudiante"]},
            "tenant_id": TENANT_ID,
        },
        par["pem"],
        algorithm="RS256",
        headers={"kid": kid},
    )


class _CacheContada(JWKSCache):
    """JWKSCache real; solo se reemplaza el pedido HTTP al proveedor."""

    def __init__(self, config: JWTValidatorConfig, claves: list[dict[str, Any]]) -> None:
        super().__init__(config)
        self.claves = claves
        self.fetches = 0
        self.falla = False
        self.demora = 0.0

    async def _fetch_jwks(self) -> dict[str, Any]:
        self.fetches += 1
        if self.demora:
            await asyncio.sleep(self.demora)
        if self.falla:
            raise httpx.ConnectError("proveedor caido")
        return {"keys": list(self.claves)}

    def pasar_intervalo(self) -> None:
        """Simula que ya pasó el intervalo mínimo entre pedidos."""
        self._ultimo_intento -= self.config.jwks_min_refresh_interval_seconds + 1


def _config() -> JWTValidatorConfig:
    return JWTValidatorConfig(issuer=ISSUER, audience=AUDIENCE, jwks_uri="http://jwks.invalid")


async def test_cien_tokens_con_kid_desconocido_producen_a_lo_sumo_un_fetch(par_a) -> None:
    cache = _CacheContada(_config(), [_jwk(par_a, "kid-a")])
    validator = JWTValidator(_config(), jwks_cache=cache)

    for i in range(100):
        with pytest.raises(JWTValidationError) as exc:
            await validator.validate(_token(par_a, f"inventado-{i}"))
        assert exc.value.status_code == 401

    assert cache.fetches <= 1


async def test_con_el_jwks_ya_cargado_el_kid_desconocido_no_pide_nada(par_a) -> None:
    cache = _CacheContada(_config(), [_jwk(par_a, "kid-a")])
    validator = JWTValidator(_config(), jwks_cache=cache)
    await validator.validate(_token(par_a, "kid-a"))
    assert cache.fetches == 1

    for i in range(100):
        with pytest.raises(JWTValidationError):
            await validator.validate(_token(par_a, f"inventado-{i}"))

    assert cache.fetches == 1


async def test_pedidos_simultaneos_con_kid_desconocido_hacen_un_solo_fetch(par_a) -> None:
    cache = _CacheContada(_config(), [_jwk(par_a, "kid-a")])
    cache.demora = 0.05
    validator = JWTValidator(_config(), jwks_cache=cache)

    resultados = await asyncio.gather(
        *(validator.validate(_token(par_a, f"inventado-{i}")) for i in range(50)),
        return_exceptions=True,
    )

    assert all(isinstance(r, JWTValidationError) for r in resultados)
    assert cache.fetches == 1


async def test_kid_nuevo_por_rotacion_valida_despues_del_intervalo(par_a, par_b) -> None:
    cache = _CacheContada(_config(), [_jwk(par_a, "kid-a")])
    validator = JWTValidator(_config(), jwks_cache=cache)
    await validator.validate(_token(par_a, "kid-a"))

    # El proveedor rota: publica una llave nueva y firma con ella.
    cache.claves = [_jwk(par_a, "kid-a"), _jwk(par_b, "kid-b")]
    cache.pasar_intervalo()

    principal = await validator.validate(_token(par_b, "kid-b"))

    assert principal.user_id == "user-123"
    assert cache.fetches == 2


async def test_kid_nuevo_rechazado_dentro_del_intervalo_no_queda_anotado(par_a, par_b) -> None:
    cache = _CacheContada(_config(), [_jwk(par_a, "kid-a")])
    validator = JWTValidator(_config(), jwks_cache=cache)
    await validator.validate(_token(par_a, "kid-a"))
    cache.claves = [_jwk(par_a, "kid-a"), _jwk(par_b, "kid-b")]

    # Recién se pidió el JWKS: no se vuelve a pedir, se rechaza con lo que hay.
    with pytest.raises(JWTValidationError):
        await validator.validate(_token(par_b, "kid-b"))
    assert cache.fetches == 1

    # Pasado el intervalo, el mismo `kid` dispara el refresco y valida.
    cache.pasar_intervalo()
    await validator.validate(_token(par_b, "kid-b"))
    assert cache.fetches == 2


async def test_kid_confirmado_ausente_no_vuelve_a_disparar_refrescos(par_a) -> None:
    cache = _CacheContada(_config(), [_jwk(par_a, "kid-a")])
    validator = JWTValidator(_config(), jwks_cache=cache)
    token = _token(par_a, "inventado")

    with pytest.raises(JWTValidationError):
        await validator.validate(token)  # este pedido confirma que no existe
    assert cache.fetches == 1

    cache.pasar_intervalo()
    for _ in range(20):
        with pytest.raises(JWTValidationError):
            await validator.validate(token)
    assert cache.fetches == 1


async def test_la_anotacion_de_kid_desconocido_vence(par_a, par_b) -> None:
    cache = _CacheContada(_config(), [_jwk(par_a, "kid-a")])
    validator = JWTValidator(_config(), jwks_cache=cache)
    with pytest.raises(JWTValidationError):
        await validator.validate(_token(par_b, "kid-b"))

    cache.claves = [_jwk(par_a, "kid-a"), _jwk(par_b, "kid-b")]
    cache.pasar_intervalo()
    cache._kids_desconocidos["kid-b"] = time.monotonic() - 1  # ya venció

    await validator.validate(_token(par_b, "kid-b"))


async def test_la_lista_de_kid_desconocidos_tiene_tamano_acotado(par_a) -> None:
    config = _config()
    config.jwks_unknown_kid_max_entries = 8
    cache = _CacheContada(config, [_jwk(par_a, "kid-a")])

    for i in range(50):
        cache.pasar_intervalo()
        with pytest.raises(JWTValidationError):
            await cache.get_key(f"inventado-{i}")
    cache.pasar_intervalo()
    with pytest.raises(JWTValidationError):
        await cache.get_key("k" * 5000)  # demasiado largo: no se anota

    assert list(cache._kids_desconocidos) == [f"inventado-{i}" for i in range(42, 50)]


async def test_proveedor_caido_da_503_y_no_se_lo_llama_por_cada_token(par_a) -> None:
    cache = _CacheContada(_config(), [])
    cache.falla = True
    validator = JWTValidator(_config(), jwks_cache=cache)

    for _ in range(100):
        with pytest.raises(JWTValidationError) as exc:
            await validator.validate(_token(par_a, "kid-a"))
        assert exc.value.status_code == 503

    assert cache.fetches == 1


async def test_proveedor_caido_sigue_validando_con_el_jwks_anterior(par_a) -> None:
    cache = _CacheContada(_config(), [_jwk(par_a, "kid-a")])
    validator = JWTValidator(_config(), jwks_cache=cache)
    await validator.validate(_token(par_a, "kid-a"))

    cache.falla = True
    cache._fetched_at = 0.0  # el JWKS en memoria venció
    cache.pasar_intervalo()

    principal = await validator.validate(_token(par_a, "kid-a"))
    assert principal.user_id == "user-123"


# ── Límite por IP ──────────────────────────────────────────────────────


class _ValidatorContado:
    def __init__(self) -> None:
        self.llamadas = 0

    async def validate(self, token: str) -> Any:
        self.llamadas += 1
        raise JWTValidationError("Token inválido")


def _app_con_limite(redis_client: Any, validator: Any, *, proxies: int = 0) -> FastAPI:
    app = FastAPI()

    @app.get("/api/v1/algo")
    async def _ok() -> dict[str, str]:
        return {"ok": "1"}

    instalar_auth_y_rate_limit(
        app,
        jwt_options={"validator": validator},
        rate_limit_redis=redis_client,
        user_rate_limit_enabled=False,
        ip_rate_limit_per_minute=3,
        trusted_proxy_count=proxies,
    )
    return app


@pytest.fixture
async def redis_client():
    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    yield client
    await client.aclose()


async def test_limite_por_ip_corta_antes_de_tocar_el_validador(redis_client) -> None:
    validator = _ValidatorContado()
    client = TestClient(_app_con_limite(redis_client, validator))

    codigos = [
        client.get("/api/v1/algo", headers={"authorization": "Bearer x"}).status_code
        for _ in range(6)
    ]

    assert codigos == [401, 401, 401, 429, 429, 429]
    assert validator.llamadas == 3


async def test_limite_por_ip_separa_por_cliente_detras_del_proxy(redis_client) -> None:
    validator = _ValidatorContado()
    client = TestClient(_app_con_limite(redis_client, validator, proxies=1))

    def pedir(xff: str) -> int:
        return client.get(
            "/api/v1/algo",
            headers={"authorization": "Bearer x", "x-forwarded-for": xff},
        ).status_code

    assert [pedir("203.0.113.7") for _ in range(4)] == [401, 401, 401, 429]
    # Otra IP tiene su propio cupo.
    assert pedir("203.0.113.8") == 401
    # Anteponer valores al header no cambia de cupo: cuenta el que anotó el proxy.
    assert pedir("198.51.100.1, 203.0.113.7") == 429


async def test_limite_por_ip_no_alcanza_a_health(redis_client) -> None:
    client = TestClient(_app_con_limite(redis_client, _ValidatorContado()))
    for _ in range(4):
        client.get("/api/v1/algo")
    assert client.get("/health").status_code == 404  # sin ruta, pero sin 429


async def test_limite_por_ip_deja_pasar_si_redis_falla() -> None:
    class _RedisCaido:
        def incr(self, key: str) -> Any:
            raise ConnectionError("redis caido")

    validator = _ValidatorContado()
    client = TestClient(_app_con_limite(_RedisCaido(), validator))

    codigos = [
        client.get("/api/v1/algo", headers={"authorization": "Bearer x"}).status_code
        for _ in range(5)
    ]

    assert codigos == [401] * 5
    assert validator.llamadas == 5


@pytest.mark.parametrize(
    ("xff", "peer", "proxies", "esperada"),
    [
        # Sin proxies confiables el header no se mira.
        (["203.0.113.7"], "10.0.0.5", 0, "10.0.0.5"),
        # Un proxy: la última entrada es la que anotó.
        (["203.0.113.7"], "10.0.0.5", 1, "203.0.113.7"),
        (["1.1.1.1, 203.0.113.7"], "10.0.0.5", 1, "203.0.113.7"),
        # Dos proxies: borde + nginx. Lo de la izquierda lo mandó el cliente.
        (["1.1.1.1, 203.0.113.7, 10.0.0.2"], "10.0.0.5", 2, "203.0.113.7"),
        # Header repartido en dos líneas.
        (["1.1.1.1", "203.0.113.7, 10.0.0.2"], "10.0.0.5", 2, "203.0.113.7"),
        # Sin header: la IP de la conexión.
        ([], "10.0.0.5", 2, "10.0.0.5"),
        # Menos entradas que proxies configurados: la de más a la izquierda.
        (["203.0.113.7"], "10.0.0.5", 2, "203.0.113.7"),
        # Un valor que no es una IP no se usa como clave.
        (["no-es-una-ip"], "10.0.0.5", 1, "10.0.0.5"),
        (["2001:DB8::1"], "10.0.0.5", 1, "2001:db8::1"),
    ],
)
def test_ip_del_cliente(xff: list[str], peer: str, proxies: int, esperada: str) -> None:
    assert ip_del_cliente(xff, peer, proxies) == esperada


# ── Tope de cuerpo en el proxy ─────────────────────────────────────────

TOPE = 1000


class _Upstream:
    def __init__(self) -> None:
        self.headers = httpx.Headers({"content-type": "application/json"})
        self.status_code = 200
        self.content = b"{}"

    async def aread(self) -> bytes:
        return self.content

    async def aclose(self) -> None:
        return None


class _ClienteFalso:
    def __init__(self) -> None:
        self.cuerpos: list[bytes] = []

    def build_request(self, *args: Any, **kwargs: Any) -> Any:
        self.cuerpos.append(kwargs["content"])
        return "pedido"

    async def send(self, request: Any, stream: bool = False) -> _Upstream:
        return _Upstream()


@pytest.fixture
def gateway(monkeypatch):
    monkeypatch.setattr(proxy.settings, "proxy_max_body_bytes", TOPE)
    app = FastAPI()
    app.include_router(proxy.router)
    app.state.http_client = _ClienteFalso()
    return app


async def _post(app: FastAPI, **kwargs: Any) -> httpx.Response:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        return await c.post("/api/v1/materiales", **kwargs)


async def test_cuerpo_dentro_del_tope_se_reenvia_entero(gateway) -> None:
    resp = await _post(gateway, content=b"x" * TOPE)

    assert resp.status_code == 200
    assert gateway.state.http_client.cuerpos == [b"x" * TOPE]


async def test_cuerpo_grande_con_content_length_da_413(gateway) -> None:
    resp = await _post(gateway, content=b"x" * (TOPE + 1))

    assert resp.request.headers["content-length"] == str(TOPE + 1)
    assert resp.status_code == 413
    assert gateway.state.http_client.cuerpos == []


async def test_cuerpo_grande_sin_content_length_da_413_sin_leerlo_entero(gateway) -> None:
    entregados = 0

    async def bloques():
        nonlocal entregados
        for _ in range(1000):
            entregados += 1
            yield b"x" * 100

    resp = await _post(gateway, content=bloques())

    assert "content-length" not in resp.request.headers
    assert resp.status_code == 413
    assert gateway.state.http_client.cuerpos == []
    # 100 000 bytes en total: se cortó apenas pasó el tope, no al final.
    assert entregados <= TOPE // 100 + 2


async def test_cuerpo_chunked_dentro_del_tope_se_reenvia(gateway) -> None:
    async def bloques():
        for _ in range(5):
            yield b"x" * 100

    resp = await _post(gateway, content=bloques())

    assert resp.status_code == 200
    assert gateway.state.http_client.cuerpos == [b"x" * 500]
