"""Controles de gasto del proxy de LLM.

- `/stream` cobra el costo real del proveedor (entrada y salida) y registra el
  uso de la clave, igual que `/complete`.
- La reserva es atómica: pedidos simultáneos no pasan todos el límite.
- El presupuesto mensual de una clave BYOK se aplica: superarlo da 429.
"""

from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import fakeredis.aioredis
import pytest
from ai_gateway.config import settings as ai_settings
from ai_gateway.main import app
from ai_gateway.providers.base import BaseProvider, CompletionRequest, CompletionResponse
from ai_gateway.routes import complete as complete_module
from ai_gateway.services.budget_and_cache import BudgetTracker, ReservaDePresupuesto
from ai_gateway.services.byok import ResolvedKey
from httpx import ASGITransport, AsyncClient

TENANT = str(uuid4())
HEADERS = {"X-Tenant-Id": TENANT, "X-Caller": "tutor-service"}
COSTO = 0.25


def _body(**cambios) -> dict:
    body = {
        "messages": [{"role": "user", "content": "hola mundo"}],
        "model": "principal",
        "feature": "tutor",
        "temperature": 0.7,
        "max_tokens": 256,
    }
    body.update(cambios)
    return body


class _Proveedor(BaseProvider):
    name = "openrouter"

    def __init__(self, costo: float = COSTO, falla: bool = False) -> None:
        self.costo = costo
        self.falla = falla
        self.llamadas = 0

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        self.llamadas += 1
        await asyncio.sleep(0)  # cede el control: los pedidos se intercalan
        if self.falla:
            raise RuntimeError("401 clave inválida")
        return CompletionResponse(
            content="respuesta del modelo",
            model=request.model,
            provider="openrouter",
            input_tokens=1200,
            output_tokens=300,
            cost_usd=self.costo,
        )

    async def stream_complete(self, request: CompletionRequest):  # pragma: no cover
        raise AssertionError("/stream ya no usa el streaming del proveedor")
        yield


@pytest.fixture
def redis_falso(monkeypatch):
    fake = fakeredis.aioredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr("ai_gateway.routes.complete._redis_client", fake)
    return fake


@pytest.fixture
async def client(redis_falso) -> AsyncClient:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


def _resolver(monkeypatch, proveedor: _Proveedor, resolved: ResolvedKey | None = None) -> None:
    async def _fijo(tenant_id, model, materia_id):
        return proveedor, model, resolved

    monkeypatch.setattr(complete_module, "_resolve_provider_and_model", _fijo)


def _clave(presupuesto: float | None) -> ResolvedKey:
    return ResolvedKey(
        plaintext="sk-prueba",
        provider="openrouter",
        scope_resolved="tenant",
        key_id=uuid4(),
        monthly_budget_usd=presupuesto,
    )


async def _eventos(client: AsyncClient, body: dict | None = None) -> tuple[int, list[dict]]:
    out: list[dict] = []
    async with client.stream("POST", "/api/v1/stream", json=body or _body(), headers=HEADERS) as r:
        async for line in r.aiter_lines():
            if line.startswith("data: "):
                out.append(json.loads(line[6:]))
        return r.status_code, out


async def _usado(redis_falso) -> float:
    estado = await BudgetTracker(redis_falso).check(UUID(TENANT), "tutor", 100.0)
    return estado.used_usd


# ── /stream cobra lo real ────────────────────────────────────────────


async def test_stream_cobra_el_costo_real_y_avisa_tokens_reales(
    client, redis_falso, monkeypatch
) -> None:
    _resolver(monkeypatch, _Proveedor())

    codigo, ev = await _eventos(client)

    assert codigo == 200
    done = ev[-1]
    assert done["type"] == "done"
    assert done["tokens_input"] == 1200
    assert done["tokens_output"] == 300
    assert done["cost_usd"] == COSTO
    assert done["estimated_cost_usd"] == COSTO
    assert "".join(e["content"] for e in ev if e["type"] == "token") == "respuesta del modelo"
    assert await _usado(redis_falso) == pytest.approx(COSTO)


async def test_stream_sin_costo_informado_cobra_por_tokens(
    client, redis_falso, monkeypatch
) -> None:
    _resolver(monkeypatch, _Proveedor(costo=0.0))

    await _eventos(client)

    # 1200 de entrada a USD 1 por millón + 300 de salida a USD 5 por millón.
    assert await _usado(redis_falso) == pytest.approx(0.0027)


async def test_stream_registra_el_uso_de_la_clave(client, monkeypatch) -> None:
    clave = _clave(presupuesto=None)
    _resolver(monkeypatch, _Proveedor(), clave)
    espia = AsyncMock()
    monkeypatch.setattr(complete_module, "increment_usage", espia)

    await _eventos(client)

    espia.assert_awaited_once()
    kwargs = espia.await_args.kwargs
    assert kwargs["key_id"] == clave.key_id
    assert kwargs["tokens_input"] == 1200
    assert kwargs["tokens_output"] == 300
    assert kwargs["cost_usd"] == COSTO


async def test_stream_si_el_proveedor_falla_no_queda_nada_apartado(
    client, redis_falso, monkeypatch
) -> None:
    monkeypatch.setattr(ai_settings, "llm_fallback_model", "")
    _resolver(monkeypatch, _Proveedor(falla=True))

    codigo, ev = await _eventos(client)

    assert codigo == 200
    assert ev[-1]["type"] == "error"
    assert await _usado(redis_falso) == pytest.approx(0.0)


async def test_complete_si_el_proveedor_falla_no_queda_nada_apartado(
    client, redis_falso, monkeypatch
) -> None:
    monkeypatch.setattr(ai_settings, "llm_fallback_model", "")
    _resolver(monkeypatch, _Proveedor(falla=True))

    r = await client.post("/api/v1/complete", json=_body(), headers=HEADERS)

    assert r.status_code == 502
    assert await _usado(redis_falso) == pytest.approx(0.0)


# ── Reserva atómica ──────────────────────────────────────────────────


async def test_pedidos_simultaneos_no_pasan_todos_el_limite(
    client, redis_falso, monkeypatch
) -> None:
    """Con `check` + `charge` los 20 leían el mismo gasto y pasaban todos."""
    proveedor = _Proveedor()
    _resolver(monkeypatch, proveedor)
    estimado = complete_module._estimar_costo(
        CompletionRequest(messages=_body()["messages"], model="principal", max_tokens=256)
    )
    # Límite que admite cinco estimaciones apartadas a la vez.
    monkeypatch.setattr(ai_settings, "default_monthly_budget_usd", estimado * 5.5)

    respuestas = await asyncio.gather(
        *[client.post("/api/v1/complete", json=_body(), headers=HEADERS) for _ in range(20)]
    )

    codigos = [r.status_code for r in respuestas]
    assert codigos.count(200) == 5
    assert codigos.count(429) == 15
    assert proveedor.llamadas == 5


async def test_reserva_rechazada_no_deja_el_contador_movido(redis_falso) -> None:
    reservas = ReservaDePresupuesto(redis_falso)
    clave = ReservaDePresupuesto.clave_tenant(uuid4(), "tutor")

    primera = await reservas.reservar(clave, 0.6, 1.0)
    segunda = await reservas.reservar(clave, 0.6, 1.0)

    assert primera is not None
    assert segunda is None
    assert float(await redis_falso.get(clave)) == pytest.approx(0.6)

    assert await reservas.liquidar(primera, 0.1) == pytest.approx(0.1)


# ── Presupuesto por clave ────────────────────────────────────────────


@pytest.mark.parametrize("ruta", ["/api/v1/complete", "/api/v1/stream"])
async def test_superar_el_presupuesto_de_la_clave_da_429(
    client, redis_falso, monkeypatch, ruta
) -> None:
    # El primer pedido gasta justo el presupuesto de la clave; el segundo no entra.
    clave = _clave(presupuesto=COSTO)
    proveedor = _Proveedor()
    _resolver(monkeypatch, proveedor, clave)
    monkeypatch.setattr(complete_module, "increment_usage", AsyncMock())
    # Redis sin contador: se siembra con lo ya gastado según la base.
    monkeypatch.setattr(
        complete_module,
        "get_byok_key_usage",
        AsyncMock(return_value={"cost_usd_total": 0.0}),
    )

    primero = await client.post(ruta, json=_body(), headers=HEADERS)
    segundo = await client.post(ruta, json=_body(), headers=HEADERS)

    assert primero.status_code == 200
    assert segundo.status_code == 429
    assert proveedor.llamadas == 1
    # El 429 de la clave devuelve lo apartado en el presupuesto del tenant.
    assert await _usado(redis_falso) == pytest.approx(COSTO)


async def test_presupuesto_de_la_clave_arranca_del_gasto_ya_registrado(client, monkeypatch) -> None:
    proveedor = _Proveedor()
    _resolver(monkeypatch, proveedor, _clave(presupuesto=5.0))
    monkeypatch.setattr(
        complete_module,
        "get_byok_key_usage",
        AsyncMock(return_value={"cost_usd_total": 5.0}),
    )

    r = await client.post("/api/v1/complete", json=_body(), headers=HEADERS)

    assert r.status_code == 429
    assert proveedor.llamadas == 0


async def test_clave_sin_presupuesto_no_se_limita(client, monkeypatch) -> None:
    _resolver(monkeypatch, _Proveedor(), _clave(presupuesto=None))
    monkeypatch.setattr(complete_module, "increment_usage", AsyncMock())
    consulta = AsyncMock()
    monkeypatch.setattr(complete_module, "get_byok_key_usage", consulta)

    r = await client.post("/api/v1/complete", json=_body(), headers=HEADERS)

    assert r.status_code == 200
    consulta.assert_not_awaited()
