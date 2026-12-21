"""El rate limit cuenta por la identidad del TOKEN, no por el `X-User-Id` del cliente.

Los limitadores corren después del `JWTMiddleware` y leen el `X-User-Id` que él
reescribe con el token validado; el que manda el cliente no cuenta.

Estos tests arman el stack con `instalar_auth_y_rate_limit`, la misma función
que usa `main.py`, y verifican además el orden en la app real.
"""

from __future__ import annotations

from dataclasses import dataclass

import fakeredis.aioredis
import pytest
from api_gateway.main import app as gateway_app
from api_gateway.main import instalar_auth_y_rate_limit
from api_gateway.middleware import (
    JWTMiddleware,
    RateLimitMiddleware,
    UserRateLimitMiddleware,
    user_rate_limiter,
)
from fastapi import FastAPI
from starlette.testclient import TestClient

USUARIO_DEL_TOKEN = "b1b1b1b1-0001-0001-0001-000000000001"
VICTIMA = "b2b2b2b2-0002-0002-0002-000000000002"
TENANT_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
PATH = "/api/v1/algo"


@dataclass(frozen=True)
class _Principal:
    user_id: str
    tenant_id: str
    email: str
    roles: frozenset[str]
    realm: str


class _ValidatorPorToken:
    """Cada token `Bearer <user_id>` valida como ese usuario."""

    async def validate(self, token: str) -> _Principal:
        return _Principal(
            user_id=token,
            tenant_id=TENANT_ID,
            email="x@demo-uni.edu",
            roles=frozenset({"estudiante"}),
            realm="demo_uni",
        )


@pytest.fixture(autouse=True)
def _limpiar_limiter_en_memoria():
    user_rate_limiter.reset()
    yield
    user_rate_limiter.reset()


def _app(redis_client, *, user_rate_limit_enabled: bool) -> FastAPI:
    app = FastAPI()

    @app.get(PATH)
    async def _ok() -> dict[str, str]:
        return {"ok": "1"}

    instalar_auth_y_rate_limit(
        app,
        jwt_options={"validator": _ValidatorPorToken()},
        rate_limit_redis=redis_client,
        user_rate_limit_enabled=user_rate_limit_enabled,
    )
    return app


async def _claves(redis_client) -> list[str]:
    return [k async for k in redis_client.scan_iter("ratelimit:*")]


@pytest.fixture
async def redis_client():
    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    yield client
    await client.aclose()


async def test_redis_cuenta_por_el_usuario_del_token_aunque_el_header_mienta(
    redis_client,
) -> None:
    client = TestClient(_app(redis_client, user_rate_limit_enabled=False))

    resp = client.get(
        PATH,
        headers={"authorization": f"Bearer {USUARIO_DEL_TOKEN}", "x-user-id": VICTIMA},
    )

    assert resp.status_code == 200
    claves = await _claves(redis_client)
    assert any(f":u:{USUARIO_DEL_TOKEN}:" in k for k in claves)
    assert not any(VICTIMA in k for k in claves)


async def test_redis_sin_token_no_consume_el_cupo_de_otro(redis_client) -> None:
    client = TestClient(_app(redis_client, user_rate_limit_enabled=False))

    resp = client.get(PATH, headers={"x-user-id": VICTIMA, "x-tenant-id": TENANT_ID})

    assert resp.status_code == 401
    assert await _claves(redis_client) == []


async def test_rotar_x_user_id_no_esquiva_el_cupo_por_usuario(redis_client) -> None:
    client = TestClient(_app(redis_client, user_rate_limit_enabled=True))
    cupo = 100  # `rate_limit_default` = "100/minute"

    codigos = [
        client.get(
            PATH,
            headers={
                "authorization": f"Bearer {USUARIO_DEL_TOKEN}",
                "x-user-id": f"falso-{i}",
            },
        ).status_code
        for i in range(cupo + 1)
    ]

    assert codigos[:cupo] == [200] * cupo
    assert codigos[cupo] == 429


async def test_requests_sin_token_no_bloquean_a_la_victima(redis_client) -> None:
    client = TestClient(_app(redis_client, user_rate_limit_enabled=True))

    for _ in range(150):
        resp = client.get(PATH, headers={"x-user-id": VICTIMA, "x-tenant-id": TENANT_ID})
        assert resp.status_code == 401

    resp = client.get(PATH, headers={"authorization": f"Bearer {VICTIMA}"})
    assert resp.status_code == 200


def test_en_la_app_real_el_jwt_corre_antes_que_los_limitadores() -> None:
    # `user_middleware[0]` es el más externo, el que corre primero.
    orden = [m.cls for m in gateway_app.user_middleware]
    jwt = orden.index(JWTMiddleware)
    assert jwt < orden.index(RateLimitMiddleware)
    if UserRateLimitMiddleware in orden:
        assert jwt < orden.index(UserRateLimitMiddleware)
