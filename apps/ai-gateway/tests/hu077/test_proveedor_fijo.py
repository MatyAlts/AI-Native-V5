"""HU-077 · Aceptación: el ai-gateway fija el proveedor de OpenRouter por modelo.

Contrato:
- Setting nueva `openrouter_provider_prefs` (env `OPENROUTER_PROVIDER_PREFS`): un JSON
  objeto {modelo_namespaced: {preferencias de `provider` de OpenRouter}}.
- Se lee en cada pedido desde `ai_gateway.config.settings`.
- Si el modelo pedido está en el JSON, el pedido a OpenRouter lleva
  `extra_body["provider"]` igual a esas preferencias, en `complete` y en
  `stream_complete`.
- Modelo ausente, variable vacía o JSON roto: el pedido sale como hoy y nada se cae.

Ver HISTORIAS.md, HU-077 (C01, C02, C03, N01, N02).
"""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from ai_gateway.config import settings
from ai_gateway.providers.base import CompletionRequest, OpenRouterProvider

MODELO = "deepseek/deepseek-v4.1-flash-1017"
OTRO_MODELO = "anthropic/claude-haiku-5.5"
PREFS_MODELO = {
    "order": ["deepinfra", "together"],
    "allow_fallbacks": False,
    "quantizations": ["fp8", "bf16"],
    "data_collection": "deny",
}
PREFS_JSON = json.dumps({MODELO: PREFS_MODELO})


def _configurar(monkeypatch, valor: str) -> None:
    # setitem sobre __dict__ para que la prueba falle por aserción (y no por error
    # de setup) mientras la setting no exista; con la setting creada es equivalente.
    monkeypatch.setitem(settings.__dict__, "openrouter_provider_prefs", valor)


def _provider_complete() -> tuple[OpenRouterProvider, MagicMock]:
    choice = MagicMock()
    choice.message = MagicMock(content="hola")
    result = MagicMock()
    result.choices = [choice]
    result.usage = MagicMock(prompt_tokens=10, completion_tokens=5, cost=0.0001)
    client = MagicMock()
    client.chat.completions.create = AsyncMock(return_value=result)
    provider = OpenRouterProvider(api_key="sk-or-fake")
    provider._client = client
    return provider, client


def _provider_stream() -> tuple[OpenRouterProvider, MagicMock]:
    async def _chunks():
        chunk = MagicMock()
        chunk.choices = [MagicMock()]
        chunk.choices[0].delta = MagicMock(content="hola")
        yield chunk

    client = MagicMock()
    client.chat.completions.create = AsyncMock(return_value=_chunks())
    provider = OpenRouterProvider(api_key="sk-or-fake")
    provider._client = client
    return provider, client


def _req(model: str) -> CompletionRequest:
    return CompletionRequest(
        messages=[{"role": "user", "content": "hola"}],
        model=model,
        temperature=0.7,
        max_tokens=256,
    )


async def _correr_stream(provider: OpenRouterProvider, model: str) -> str:
    texto = ""
    async for parte in provider.stream_complete(_req(model)):
        texto += parte
    return texto


def _extra_body(client: MagicMock) -> dict:
    return client.chat.completions.create.call_args.kwargs.get("extra_body") or {}


# ── C01: complete lleva las preferencias del modelo configurado ─────────


async def test_c01_complete_lleva_preferencias_del_modelo(monkeypatch) -> None:
    _configurar(monkeypatch, PREFS_JSON)
    provider, client = _provider_complete()

    respuesta = await provider.complete(_req(MODELO))

    assert respuesta.content == "hola"
    extra = _extra_body(client)
    assert extra.get("provider") == PREFS_MODELO
    # El pedido de costo real que ya existía no se pierde.
    assert extra.get("usage") == {"include": True}


# ── C02: el streaming (lo que usa el tutor) también ─────────────────────


async def test_c02_stream_lleva_preferencias_del_modelo(monkeypatch) -> None:
    _configurar(monkeypatch, PREFS_JSON)
    provider, client = _provider_stream()

    texto = await _correr_stream(provider, MODELO)

    assert texto == "hola"
    assert _extra_body(client).get("provider") == PREFS_MODELO


# ── C03: un modelo no configurado sale como hoy ─────────────────────────


async def test_c03_modelo_no_configurado_complete_sin_preferencias(monkeypatch) -> None:
    _configurar(monkeypatch, PREFS_JSON)
    provider, client = _provider_complete()

    await provider.complete(_req(OTRO_MODELO))

    assert _extra_body(client) == {"usage": {"include": True}}


async def test_c03_modelo_no_configurado_stream_sin_preferencias(monkeypatch) -> None:
    _configurar(monkeypatch, PREFS_JSON)
    provider, client = _provider_stream()

    await _correr_stream(provider, OTRO_MODELO)

    assert "provider" not in _extra_body(client)


async def test_c03_las_preferencias_no_se_filtran_entre_modelos(monkeypatch) -> None:
    """Pedir primero el modelo configurado no deja preferencias pegadas al siguiente."""
    _configurar(monkeypatch, PREFS_JSON)
    provider, client = _provider_complete()

    await provider.complete(_req(MODELO))
    await provider.complete(_req(OTRO_MODELO))

    assert _extra_body(client) == {"usage": {"include": True}}


# ── N01: sin variable o vacía, nada cambia ──────────────────────────────


@pytest.mark.parametrize("valor", ["", "   ", "{}"])
async def test_n01_variable_vacia_complete_como_hoy(monkeypatch, valor) -> None:
    _configurar(monkeypatch, valor)
    provider, client = _provider_complete()

    await provider.complete(_req(MODELO))

    assert _extra_body(client) == {"usage": {"include": True}}


async def test_n01_default_de_la_setting_es_vacio() -> None:
    from ai_gateway.config import Settings

    campo = Settings.model_fields.get("openrouter_provider_prefs")
    assert campo is not None, "falta la setting openrouter_provider_prefs"
    assert campo.default == ""


# ── N02: JSON roto no tira abajo el pedido ──────────────────────────────


@pytest.mark.parametrize(
    "valor",
    [
        "{rota",
        '["deepinfra"]',
        json.dumps({MODELO: "deepinfra"}),
    ],
)
async def test_n02_json_invalido_complete_no_se_cae(monkeypatch, valor) -> None:
    _configurar(monkeypatch, valor)
    provider, client = _provider_complete()

    respuesta = await provider.complete(_req(MODELO))

    assert respuesta.content == "hola"
    assert _extra_body(client) == {"usage": {"include": True}}


async def test_n02_json_invalido_stream_no_se_cae(monkeypatch) -> None:
    _configurar(monkeypatch, "{rota")
    provider, client = _provider_stream()

    texto = await _correr_stream(provider, MODELO)

    assert texto == "hola"
    assert "provider" not in _extra_body(client)
