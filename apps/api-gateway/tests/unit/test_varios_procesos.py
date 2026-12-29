"""Con varios procesos el cupo por usuario es uno solo, contado en Redis.

Cada app de estos tests hace de un proceso: tiene su propio middleware y
comparte el Redis con la otra. El contador en memoria de slowapi se vacía entre
ambas para que no lo compartan, como pasa entre procesos.
"""

from __future__ import annotations

from dataclasses import dataclass

import fakeredis.aioredis
import pytest
from api_gateway.main import instalar_auth_y_rate_limit
from api_gateway.middleware import user_rate_limiter
from fastapi import FastAPI
from starlette.testclient import TestClient

USUARIO = "b1b1b1b1-0001-0001-0001-000000000001"
PATH = "/api/v1/algo"
AUTH = {"Authorization": f"Bearer {USUARIO}"}
CUPO = 100  # rate_limit_default


@dataclass(frozen=True)
class _Principal:
    user_id: str
    tenant_id: str
    email: str
    roles: frozenset[str]
    realm: str


class _Validator:
    async def validate(self, token: str) -> _Principal:
        return _Principal(token, "t", "x@demo-uni.edu", frozenset({"estudiante"}), "demo_uni")


@pytest.fixture(autouse=True)
def _limpiar_limiter_en_memoria():
    user_rate_limiter.reset()
    yield
    user_rate_limiter.reset()


def _app(redis_client, *, compartido: bool) -> FastAPI:
    app = FastAPI()

    @app.get(PATH)
    async def _ok() -> dict[str, str]:
        return {"ok": "1"}

    instalar_auth_y_rate_limit(
        app,
        jwt_options={"validator": _Validator()},
        rate_limit_redis=redis_client,
        user_rate_limit_enabled=True,
        user_rate_limit_shared=compartido,
    )
    return app


def _agotar_y_pedir_en_otro_proceso(redis_server, *, compartido: bool) -> int:
    def cliente() -> TestClient:
        redis_client = fakeredis.aioredis.FakeRedis(server=redis_server, decode_responses=True)
        return TestClient(_app(redis_client, compartido=compartido))

    with cliente() as uno:
        for _ in range(CUPO):
            assert uno.get(PATH, headers=AUTH).status_code == 200
    user_rate_limiter.reset()
    with cliente() as otro:
        return otro.get(PATH, headers=AUTH).status_code


def test_el_cupo_se_comparte_entre_procesos() -> None:
    assert _agotar_y_pedir_en_otro_proceso(fakeredis.FakeServer(), compartido=True) == 429


def test_con_un_proceso_el_cupo_queda_en_memoria() -> None:
    assert _agotar_y_pedir_en_otro_proceso(fakeredis.FakeServer(), compartido=False) == 200


def test_sin_redis_se_vuelve_al_contador_en_memoria() -> None:
    server = fakeredis.FakeServer()
    server.connected = False
    redis_client = fakeredis.aioredis.FakeRedis(server=server, decode_responses=True)
    with TestClient(_app(redis_client, compartido=True)) as cliente:
        codigos = [cliente.get(PATH, headers=AUTH).status_code for _ in range(CUPO + 1)]
    assert codigos[:CUPO] == [200] * CUPO
    assert codigos[CUPO] == 429
