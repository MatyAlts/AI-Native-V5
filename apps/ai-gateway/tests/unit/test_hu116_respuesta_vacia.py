"""Aceptación HU-116 (ai-gateway) · el tutor nunca deja al alumno sin respuesta.

Pre 12/12/2026: 18 de 343 respuestas del tutor llegaron vacías (DeepSeek por
OpenRouter, 0 caracteres). `/api/v1/stream` las tomaba como éxito: no
reintentaba, no avisaba y mandaba un `done` sin ningún `token`.

C01  Si el modelo devuelve vacío y al reintentar devuelve texto, el alumno
     recibe ese texto (tokens + done).
C02  Si el modelo devuelve vacío en todos los intentos, se emite un `error`
     y no un `done`; se intentó `llm_stream_max_attempts` veces.
C03  Si hay modelo de respaldo configurado, una respuesta vacía del principal
     pasa al respaldo y el alumno recibe su texto.
N01  Sólo espacios y saltos de línea cuentan como vacío.
N02  Una respuesta con texto sale al primer intento, sin reintentos extra.
"""

from __future__ import annotations

import json
from uuid import uuid4

import fakeredis.aioredis
import pytest
from ai_gateway.config import settings as ai_settings
from ai_gateway.main import app
from ai_gateway.providers.base import BaseProvider, CompletionRequest, CompletionResponse
from httpx import ASGITransport, AsyncClient

HEADERS = {"X-Tenant-Id": str(uuid4()), "X-Caller": "tutor-service"}
BODY = {
    "messages": [{"role": "user", "content": "¿cómo ves mi lógica?"}],
    "model": "principal",
    "feature": "tutor",
    "temperature": 0.7,
    "max_tokens": 256,
}
TEXTO = "¿Qué pasa si el número es negativo?"


@pytest.fixture
async def client() -> AsyncClient:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture(autouse=True)
def _entorno(monkeypatch):
    monkeypatch.setattr(
        "ai_gateway.routes.complete._redis_client",
        fakeredis.aioredis.FakeRedis(decode_responses=True),
    )
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    for k in ("anthropic_api_key", "openai_api_key", "gemini_api_key", "mistral_api_key"):
        monkeypatch.setattr(ai_settings, k, "")
    monkeypatch.setattr(ai_settings, "byok_enabled", False)
    monkeypatch.setattr(ai_settings, "llm_stream_max_attempts", 3)
    monkeypatch.setattr(ai_settings, "llm_fallback_model", "")

    async def _sin_espera(*_a, **_k):
        return None

    # Los reintentos esperan con backoff: en la prueba no hace falta esperar.
    monkeypatch.setattr("ai_gateway.routes.complete.asyncio.sleep", _sin_espera)


def _proveedor(monkeypatch, respuestas: dict[str, list[str]]):
    """Proveedor que contesta, por modelo, la lista de respuestas en orden
    (la última se repite). Registra cada llamada."""
    llamadas: list[str] = []

    class _P(BaseProvider):
        name = "openrouter"

        # `/stream` junta la respuesta entera antes de emitir, así que la
        # pide con `complete` (trae el uso real del proveedor).
        async def complete(self, request: CompletionRequest):
            llamadas.append(request.model)
            lista = respuestas[request.model]
            n = sum(1 for m in llamadas if m == request.model) - 1
            texto = lista[min(n, len(lista) - 1)]
            return CompletionResponse(
                content=texto,
                model=request.model,
                provider="openrouter",
                input_tokens=10,
                output_tokens=len(texto) // 4,
                cost_usd=0.0001,
            )

        async def stream_complete(self, request: CompletionRequest):  # pragma: no cover
            raise AssertionError("no se usa")
            yield

    monkeypatch.setattr("ai_gateway.routes.complete.get_provider", lambda *a, **k: _P())
    return llamadas


async def _eventos(client: AsyncClient) -> list[dict]:
    out: list[dict] = []
    async with client.stream("POST", "/api/v1/stream", json=BODY, headers=HEADERS) as r:
        assert r.status_code == 200
        async for line in r.aiter_lines():
            if line.startswith("data: "):
                out.append(json.loads(line[6:]))
    return out


def _texto(eventos: list[dict]) -> str:
    return "".join(e.get("content", "") for e in eventos if e["type"] == "token")


async def test_c01_vacio_y_despues_texto_llega_el_texto(client, monkeypatch) -> None:
    llamadas = _proveedor(monkeypatch, {"principal": ["", TEXTO]})
    ev = await _eventos(client)
    assert _texto(ev) == TEXTO
    assert ev[-1]["type"] == "done"
    assert len(llamadas) == 2


async def test_c02_siempre_vacio_da_error_y_no_done(client, monkeypatch) -> None:
    llamadas = _proveedor(monkeypatch, {"principal": [""]})
    ev = await _eventos(client)
    tipos = [e["type"] for e in ev]
    assert "error" in tipos
    assert "done" not in tipos
    assert _texto(ev) == ""
    assert len(llamadas) == 3


async def test_c03_vacio_pasa_al_modelo_de_respaldo(client, monkeypatch) -> None:
    monkeypatch.setattr(ai_settings, "llm_fallback_model", "respaldo")
    llamadas = _proveedor(monkeypatch, {"principal": [""], "respaldo": [TEXTO]})
    ev = await _eventos(client)
    assert _texto(ev) == TEXTO
    assert ev[-1]["type"] == "done"
    assert "respaldo" in llamadas


async def test_n01_solo_espacios_cuenta_como_vacio(client, monkeypatch) -> None:
    llamadas = _proveedor(monkeypatch, {"principal": ["  \n\t \n"]})
    ev = await _eventos(client)
    tipos = [e["type"] for e in ev]
    assert "error" in tipos
    assert "done" not in tipos
    assert len(llamadas) == 3


async def test_n02_con_texto_sale_al_primer_intento(client, monkeypatch) -> None:
    llamadas = _proveedor(monkeypatch, {"principal": [TEXTO]})
    ev = await _eventos(client)
    assert _texto(ev) == TEXTO
    assert ev[-1]["type"] == "done"
    assert llamadas == ["principal"]
