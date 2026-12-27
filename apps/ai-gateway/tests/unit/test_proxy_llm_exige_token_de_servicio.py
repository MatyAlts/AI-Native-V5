"""El proxy de LLM solo acepta el token entre servicios (ANV5-AI-002).

`/complete`, `/stream` y `/budget` los llaman otros servicios, nunca una
persona. Antes alcanzaba con la firma del gateway, y por el gateway pasa
cualquier cuenta; además `feature`, que es la clave del presupuesto, la elegía
quien llamaba.
"""

from __future__ import annotations

import time

import fakeredis.aioredis
import pytest
from ai_gateway.config import Settings, settings
from ai_gateway.main import app
from httpx import ASGITransport, AsyncClient
from platform_observability import sign_headers
from platform_observability.arranque import ArranqueInseguroError

SECRET = "test-gateway-shared-secret"
SERVICE_TOKEN = "test-internal-service-token"

TENANT = "11111111-1111-1111-1111-111111111111"
USER = "22222222-2222-2222-2222-222222222222"

CALLER = {"X-Tenant-Id": TENANT, "X-Caller": "tutor-service"}


@pytest.fixture
async def client() -> AsyncClient:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture(autouse=True)
def _entorno(monkeypatch: pytest.MonkeyPatch):
    """Producción con el token cargado, proveedor de mentira y Redis en memoria."""
    fake = fakeredis.aioredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr("ai_gateway.routes.complete._redis_client", fake)
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "internal_service_token", SERVICE_TOKEN)
    monkeypatch.setattr(settings, "gateway_shared_secret", SECRET)
    monkeypatch.setattr(settings, "require_gateway_signature", True)
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setattr(settings, "byok_enabled", False)
    for clave in ("anthropic", "openai", "gemini", "mistral", "openrouter"):
        monkeypatch.setattr(settings, f"{clave}_api_key", "")
    yield


def _cuerpo(feature: str = "tutor") -> dict:
    return {
        "messages": [{"role": "user", "content": "hola"}],
        "model": "mock-model",
        "feature": feature,
    }


def _firma_del_gateway(roles: str = "superadmin") -> dict[str, str]:
    ts = int(time.time())
    return {
        "X-User-Id": USER,
        "X-Tenant-Id": TENANT,
        "X-User-Roles": roles,
        "X-Gateway-Ts": str(ts),
        "X-Gateway-Signature": sign_headers(SECRET, USER, TENANT, roles, ts),
        "X-Caller": "tutor-service",
    }


async def _pedir(client: AsyncClient, ruta: str, headers: dict[str, str]):
    if ruta == "/api/v1/budget":
        return await client.get(f"{ruta}?feature=tutor", headers=headers)
    return await client.post(ruta, json=_cuerpo(), headers=headers)


RUTAS = ["/api/v1/complete", "/api/v1/stream", "/api/v1/budget"]


@pytest.mark.parametrize("ruta", RUTAS)
async def test_firma_valida_del_gateway_sin_token_recibe_401(
    client: AsyncClient, ruta: str
) -> None:
    resp = await _pedir(client, ruta, _firma_del_gateway())

    assert resp.status_code == 401


@pytest.mark.parametrize("ruta", RUTAS)
async def test_sin_token_recibe_401(client: AsyncClient, ruta: str) -> None:
    resp = await _pedir(client, ruta, CALLER)

    assert resp.status_code == 401


@pytest.mark.parametrize("ruta", RUTAS)
async def test_token_equivocado_recibe_401(client: AsyncClient, ruta: str) -> None:
    resp = await _pedir(client, ruta, {**CALLER, "X-Internal-Service-Token": "otro"})

    assert resp.status_code == 401


@pytest.mark.parametrize("ruta", RUTAS)
async def test_con_el_token_pasa(client: AsyncClient, ruta: str) -> None:
    resp = await _pedir(client, ruta, {**CALLER, "X-Internal-Service-Token": SERVICE_TOKEN})

    assert resp.status_code == 200


@pytest.mark.parametrize("ruta", RUTAS)
async def test_se_exige_aunque_la_firma_del_gateway_este_apagada(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, ruta: str
) -> None:
    monkeypatch.setattr(settings, "require_gateway_signature", False)

    resp = await _pedir(client, ruta, CALLER)

    assert resp.status_code == 401


@pytest.mark.parametrize("ruta", RUTAS)
async def test_fuera_de_desarrollo_sin_token_configurado_nadie_entra(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, ruta: str
) -> None:
    """No debería pasar (el servicio no arranca así), pero si pasa falla cerrado."""
    monkeypatch.setattr(settings, "internal_service_token", "")

    resp = await _pedir(client, ruta, {**CALLER, "X-Internal-Service-Token": ""})

    assert resp.status_code == 401


async def test_en_desarrollo_sin_token_configurado_no_se_exige(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El stack local y el smoke corren sin secretos."""
    monkeypatch.setattr(settings, "environment", "development")
    monkeypatch.setattr(settings, "internal_service_token", "")

    resp = await client.post("/api/v1/complete", json=_cuerpo(), headers=CALLER)

    assert resp.status_code == 200


async def test_en_desarrollo_con_token_configurado_si_se_exige(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "environment", "development")

    resp = await client.post("/api/v1/complete", json=_cuerpo(), headers=CALLER)

    assert resp.status_code == 401


# ── Lista cerrada de feature ─────────────────────────────────────────────────

CON_TOKEN = {**CALLER, "X-Internal-Service-Token": SERVICE_TOKEN}


@pytest.mark.parametrize(
    "feature",
    [
        "tutor",
        "correccion",
        "devolucion",
        "ejercicio_generator",
        "tp_generator",
        "episode_eje_fino",
    ],
)
async def test_feature_en_uso_se_acepta(client: AsyncClient, feature: str) -> None:
    resp = await client.post("/api/v1/complete", json=_cuerpo(feature), headers=CON_TOKEN)

    assert resp.status_code == 200


@pytest.mark.parametrize("feature", ["otra", "tutor2", "", "TUTOR"])
async def test_feature_desconocida_recibe_422(client: AsyncClient, feature: str) -> None:
    completar = await client.post("/api/v1/complete", json=_cuerpo(feature), headers=CON_TOKEN)
    stream = await client.post("/api/v1/stream", json=_cuerpo(feature), headers=CON_TOKEN)
    presupuesto = await client.get(f"/api/v1/budget?feature={feature}", headers=CON_TOKEN)

    assert completar.status_code == 422
    assert stream.status_code == 422
    assert presupuesto.status_code == 422


# ── Arranque ─────────────────────────────────────────────────────────────────


def test_fuera_de_desarrollo_no_arranca_sin_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("INTERNAL_SERVICE_TOKEN", "")

    with pytest.raises(ArranqueInseguroError) as error:
        Settings(_env_file=None)

    assert "INTERNAL_SERVICE_TOKEN" in str(error.value)


def test_sin_environment_se_asume_produccion(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.setenv("INTERNAL_SERVICE_TOKEN", "")

    with pytest.raises(ArranqueInseguroError):
        Settings(_env_file=None)


def test_fuera_de_desarrollo_arranca_con_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("INTERNAL_SERVICE_TOKEN", SERVICE_TOKEN)

    assert Settings(_env_file=None).internal_service_token == SERVICE_TOKEN


def test_en_desarrollo_arranca_sin_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.setenv("INTERNAL_SERVICE_TOKEN", "")

    assert Settings(_env_file=None).internal_service_token == ""
