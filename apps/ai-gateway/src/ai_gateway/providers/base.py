"""Providers de LLM con interfaz común.

El ai-gateway expone una API unificada independiente del proveedor
underlying. Cada provider implementa BaseProvider. El mock provider
se usa en tests para evitar pagar API calls reales.
"""

from __future__ import annotations

import json
import logging
import os
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

_logger = logging.getLogger(__name__)


@dataclass
class CompletionRequest:
    messages: list[dict[str, str]]  # [{"role": "user"|"assistant"|"system", "content": "..."}]
    model: str
    temperature: float = 0.7
    max_tokens: int = 1024
    stream: bool = False
    # Objeto anidado admitido: la salida por esquema lo necesita. Ver el
    # porqué completo en `routes/complete.py`.
    response_format: dict[str, Any] | None = None


@dataclass
class CompletionResponse:
    content: str
    model: str
    provider: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    cache_hit: bool = False


class BaseProvider(ABC):
    name: str

    @abstractmethod
    async def complete(self, request: CompletionRequest) -> CompletionResponse: ...

    @abstractmethod
    def stream_complete(self, request: CompletionRequest) -> AsyncIterator[str]:
        """Async generator que yieldea chunks de texto."""
        raise NotImplementedError


class MockProvider(BaseProvider):
    """Provider determinista para tests. No hace llamadas externas."""

    name = "mock"

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        # Extraer la última user message
        user_messages = [m for m in request.messages if m.get("role") == "user"]
        last = user_messages[-1]["content"] if user_messages else ""
        response_text = f"[mock respuesta para: {last[:50]}]"
        return CompletionResponse(
            content=response_text,
            model=request.model,
            provider="mock",
            input_tokens=sum(len(m.get("content", "")) for m in request.messages) // 4,
            output_tokens=len(response_text) // 4,
            cost_usd=0.0,
        )

    async def stream_complete(self, request: CompletionRequest) -> AsyncIterator[str]:
        """Yieldea palabra por palabra para simular streaming."""
        response = await self.complete(request)
        for word in response.content.split():
            yield word + " "


class AnthropicProvider(BaseProvider):
    """Provider real de Anthropic (Sonnet/Haiku/Opus)."""

    name = "anthropic"

    # Precios estimados USD por 1M tokens (abril 2026)
    PRICING = {
        "claude-sonnet-4-6": {"input": 3.0, "output": 15.0},
        "claude-haiku-4-5": {"input": 0.8, "output": 4.0},
        "claude-opus-4-7": {"input": 15.0, "output": 75.0},
    }

    def __init__(self, api_key: str | None = None) -> None:
        self.api_key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        self._client: Any = None

    def _ensure_client(self) -> Any:
        if self._client is None:
            import anthropic

            self._client = anthropic.AsyncAnthropic(api_key=self.api_key)
        return self._client

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        client = self._ensure_client()

        # Separar system de messages
        system_msgs = [m["content"] for m in request.messages if m.get("role") == "system"]
        conversation = [m for m in request.messages if m.get("role") != "system"]

        result = await client.messages.create(
            model=request.model,
            max_tokens=request.max_tokens,
            temperature=request.temperature,
            system="\n\n".join(system_msgs) if system_msgs else "",
            messages=conversation,
        )

        content = "".join(block.text for block in result.content if hasattr(block, "text"))
        input_tok = result.usage.input_tokens
        output_tok = result.usage.output_tokens
        pricing = self.PRICING.get(request.model, {"input": 1.0, "output": 5.0})
        cost = (input_tok * pricing["input"] + output_tok * pricing["output"]) / 1_000_000

        return CompletionResponse(
            content=content,
            model=request.model,
            provider="anthropic",
            input_tokens=input_tok,
            output_tokens=output_tok,
            cost_usd=cost,
        )

    async def stream_complete(self, request: CompletionRequest) -> AsyncIterator[str]:
        client = self._ensure_client()
        system_msgs = [m["content"] for m in request.messages if m.get("role") == "system"]
        conversation = [m for m in request.messages if m.get("role") != "system"]

        async with client.messages.stream(
            model=request.model,
            max_tokens=request.max_tokens,
            temperature=request.temperature,
            system="\n\n".join(system_msgs) if system_msgs else "",
            messages=conversation,
        ) as stream:
            async for text in stream.text_stream:
                yield text


class MistralProvider(BaseProvider):
    """Provider de Mistral AI (mistral-small, mistral-medium, mistral-large, codestral)."""

    name = "mistral"

    PRICING = {
        "mistral-small-latest": {"input": 0.1, "output": 0.3},
        "mistral-medium-latest": {"input": 2.5, "output": 7.5},
        "mistral-large-latest": {"input": 2.0, "output": 6.0},
        "codestral-latest": {"input": 0.3, "output": 0.9},
    }

    def __init__(self, api_key: str | None = None) -> None:
        self.api_key = api_key or os.environ.get("MISTRAL_API_KEY", "")
        self._client: Any = None

    def _ensure_client(self) -> Any:
        if self._client is None:
            from mistralai import Mistral

            self._client = Mistral(api_key=self.api_key)
        return self._client

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        client = self._ensure_client()

        kwargs: dict[str, Any] = {
            "model": request.model,
            "messages": request.messages,
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
        }
        if request.response_format:
            kwargs["response_format"] = request.response_format

        result = await client.chat.complete_async(**kwargs)

        choice = result.choices[0]
        content = choice.message.content or ""
        input_tok = result.usage.prompt_tokens
        output_tok = result.usage.completion_tokens
        pricing = self.PRICING.get(request.model, {"input": 1.0, "output": 3.0})
        cost = (input_tok * pricing["input"] + output_tok * pricing["output"]) / 1_000_000

        return CompletionResponse(
            content=content,
            model=request.model,
            provider="mistral",
            input_tokens=input_tok,
            output_tokens=output_tok,
            cost_usd=cost,
        )

    async def stream_complete(self, request: CompletionRequest) -> AsyncIterator[str]:
        client = self._ensure_client()

        result = await client.chat.stream_async(
            model=request.model,
            messages=request.messages,
            temperature=request.temperature,
            max_tokens=request.max_tokens,
        )

        async for event in result:
            chunk = event.data.choices[0].delta.content
            if chunk:
                yield chunk


class OpenAIProvider(BaseProvider):
    """Provider de OpenAI (gpt-4o, gpt-4o-mini, etc.).

    Soporta `OPENAI_BASE_URL` env var para apuntar a un endpoint compatible
    distinto del oficial (ej. copilot-api proxy local, LM Studio, Ollama,
    Azure OpenAI). Cuando se usa un proxy, la `api_key` puede ser cualquier
    string no-vacio (el proxy no la valida).
    """

    name = "openai"

    PRICING = {
        # Precios oficiales OpenAI a 2026-05 (en USD por 1M tokens).
        # Si el provider corre via copilot-api u otro proxy, los costos son
        # contables pero no reales — la cuota la consume Copilot, no esta key.
        "gpt-4o": {"input": 2.5, "output": 10.0},
        "gpt-4o-mini": {"input": 0.15, "output": 0.6},
        "gpt-4-turbo": {"input": 10.0, "output": 30.0},
        "gpt-3.5-turbo": {"input": 0.5, "output": 1.5},
        "o1-mini": {"input": 3.0, "output": 12.0},
        "o1-preview": {"input": 15.0, "output": 60.0},
    }

    def __init__(self, api_key: str | None = None) -> None:
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY", "")
        # OPENAI_BASE_URL permite apuntar a un proxy compatible (copilot-api,
        # LM Studio, Ollama, Azure). Default = endpoint oficial OpenAI.
        self.base_url = os.environ.get("OPENAI_BASE_URL", "").strip() or None
        self._client: Any = None

    def _ensure_client(self) -> Any:
        if self._client is None:
            from openai import AsyncOpenAI

            kwargs: dict[str, Any] = {"api_key": self.api_key or "sk-no-key-needed"}
            if self.base_url:
                kwargs["base_url"] = self.base_url
            self._client = AsyncOpenAI(**kwargs)
        return self._client

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        client = self._ensure_client()

        kwargs: dict[str, Any] = {
            "model": request.model,
            "messages": request.messages,
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
        }
        if request.response_format:
            kwargs["response_format"] = request.response_format

        result = await client.chat.completions.create(**kwargs)

        choice = result.choices[0]
        content = choice.message.content or ""
        input_tok = result.usage.prompt_tokens if result.usage else 0
        output_tok = result.usage.completion_tokens if result.usage else 0
        pricing = self.PRICING.get(request.model, {"input": 1.0, "output": 3.0})
        cost = (input_tok * pricing["input"] + output_tok * pricing["output"]) / 1_000_000

        return CompletionResponse(
            content=content,
            model=request.model,
            provider="openai",
            input_tokens=input_tok,
            output_tokens=output_tok,
            cost_usd=cost,
        )

    async def stream_complete(self, request: CompletionRequest) -> AsyncIterator[str]:
        client = self._ensure_client()

        stream = await client.chat.completions.create(
            model=request.model,
            messages=request.messages,
            temperature=request.temperature,
            max_tokens=request.max_tokens,
            stream=True,
        )

        async for chunk in stream:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            if delta and delta.content:
                yield delta.content


class GeminiProvider(BaseProvider):
    """Provider de Google Gemini (gemini-2.0-flash, gemini-1.5-pro, etc.).

    Usa el SDK `google-genai` (instalar con extra `[gemini]`). La API es REST
    + streaming sobre Server-Sent Events; el SDK lo abstrae con un cliente
    async. Pricing oficial a 2026-05 (USD por 1M tokens).
    """

    name = "gemini"

    PRICING = {
        # https://ai.google.dev/pricing
        "gemini-2.0-flash": {"input": 0.10, "output": 0.40},
        "gemini-2.0-flash-lite": {"input": 0.075, "output": 0.30},
        "gemini-1.5-flash": {"input": 0.075, "output": 0.30},
        "gemini-1.5-flash-8b": {"input": 0.0375, "output": 0.15},
        "gemini-1.5-pro": {"input": 1.25, "output": 5.0},
    }

    def __init__(self, api_key: str | None = None) -> None:
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY", "")
        self._client: Any = None

    def _ensure_client(self) -> Any:
        if self._client is None:
            try:
                from google import genai
            except ImportError as e:
                raise RuntimeError(
                    "google-genai SDK no instalado. Agregar al deploy: "
                    "`uv sync --extra gemini` o instalar `google-genai>=0.3`."
                ) from e
            if not self.api_key:
                raise RuntimeError(
                    "GEMINI_API_KEY no configurada. Cargar la key via BYOK "
                    "desde el admin (/admin/byok-keys) o setear env var."
                )
            self._client = genai.Client(api_key=self.api_key)
        return self._client

    @staticmethod
    def _convert_messages(messages: list[dict[str, Any]]) -> tuple[str, list[dict[str, Any]]]:
        """Separa system prompts del resto y mapea roles `assistant -> model`.

        Gemini espera `system_instruction` aparte y `contents` con roles
        `user`/`model`. Concatena multiples system messages con doble newline.
        """
        system_parts: list[str] = []
        contents: list[dict[str, Any]] = []
        for m in messages:
            role = m.get("role", "")
            content = m.get("content", "")
            if role == "system":
                system_parts.append(content)
                continue
            mapped_role = "model" if role == "assistant" else "user"
            contents.append({"role": mapped_role, "parts": [{"text": content}]})
        return "\n\n".join(system_parts), contents

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        client = self._ensure_client()
        system_instruction, contents = self._convert_messages(request.messages)

        config: dict[str, Any] = {
            "temperature": request.temperature,
            "max_output_tokens": request.max_tokens,
        }
        if system_instruction:
            config["system_instruction"] = system_instruction
        # Las DOS formas piden JSON. Antes sólo se miraba `json_object`, así que
        # un `json_schema` se ignoraba **en silencio**: el modelo devolvía prosa
        # y el parseo fallaba aguas abajo con un error que no nombraba la causa.
        #
        # El SDK nativo de Google no toma el esquema de OpenAI tal cual (usa
        # `response_schema`, con su propio dialecto), así que acá se honra lo
        # único que se puede honrar sin traducir: que la salida sea JSON. La
        # validación fuerte del esquema la hace igual quien llama — en el
        # corrector, `nota_desde_criterios()` rechaza cualquier desvío.
        if request.response_format and request.response_format.get("type") in (
            "json_object",
            "json_schema",
        ):
            config["response_mime_type"] = "application/json"

        result = await client.aio.models.generate_content(
            model=request.model,
            contents=contents,
            config=config,
        )

        content = result.text or ""
        usage = getattr(result, "usage_metadata", None)
        input_tok = getattr(usage, "prompt_token_count", 0) if usage else 0
        output_tok = getattr(usage, "candidates_token_count", 0) if usage else 0
        pricing = self.PRICING.get(request.model, {"input": 1.0, "output": 3.0})
        cost = (input_tok * pricing["input"] + output_tok * pricing["output"]) / 1_000_000

        return CompletionResponse(
            content=content,
            model=request.model,
            provider="gemini",
            input_tokens=input_tok,
            output_tokens=output_tok,
            cost_usd=cost,
        )

    async def stream_complete(self, request: CompletionRequest) -> AsyncIterator[str]:
        client = self._ensure_client()
        system_instruction, contents = self._convert_messages(request.messages)

        config: dict[str, Any] = {
            "temperature": request.temperature,
            "max_output_tokens": request.max_tokens,
        }
        if system_instruction:
            config["system_instruction"] = system_instruction

        stream = await client.aio.models.generate_content_stream(
            model=request.model,
            contents=contents,
            config=config,
        )

        async for chunk in stream:
            text = getattr(chunk, "text", None)
            if text:
                yield text


class OpenRouterProvider(BaseProvider):
    """Provider de OpenRouter (https://openrouter.ai) — motor principal global.

    OpenRouter expone una API OpenAI-compatible que rutea a decenas de modelos
    de distintos proveedores via un namespace en el nombre del modelo
    (`openai/gpt-4o-mini`, `google/gemini-2.5-flash`, `anthropic/claude-...`).
    Reusamos el mismo cliente `AsyncOpenAI` apuntando al `base_url` de OpenRouter
    + los headers de atribucion que OpenRouter recomienda (HTTP-Referer / X-Title).

    PRICING: NO mantenemos tabla propia — seria inmanejable (un namespace por
    cada provider/modelo del catalogo de OpenRouter). En su lugar confiamos en el
    `usage` REAL que devuelve OpenRouter: pidiendo `usage: {include: true}` en el
    body, la respuesta trae `usage.cost` en USD ya calculado por OpenRouter. Si
    por algun motivo no viene, el costo cae a 0.0 (token counts se siguen
    registrando para auditoria). Ver riesgo de budget en el reporte.
    """

    name = "openrouter"

    def __init__(self, api_key: str | None = None) -> None:
        self.api_key = api_key or os.environ.get("OPENROUTER_API_KEY", "")
        self._client: Any = None

    def _ensure_client(self) -> Any:
        if self._client is None:
            from openai import AsyncOpenAI

            # Import diferido de settings para no acoplar el modulo de providers
            # a la config en import-time (mismo patron que get_provider).
            from ai_gateway.config import settings

            self._client = AsyncOpenAI(
                api_key=self.api_key or "sk-no-key-needed",
                base_url=os.environ.get("OPENROUTER_BASE_URL", "").strip()
                or "https://openrouter.ai/api/v1",
                default_headers={
                    "HTTP-Referer": settings.openrouter_referer,
                    "X-Title": settings.openrouter_title,
                },
            )
        return self._client

    @staticmethod
    def _extract_cost(usage: Any) -> float:
        """Lee el costo REAL en USD que OpenRouter adjunta al `usage`.

        Con `usage: {include: true}` OpenRouter agrega `cost` (creditos = USD).
        Si no esta presente, 0.0 — el budget de ese request no se carga (riesgo
        documentado: la cuota la controla el dashboard de OpenRouter / BYOK).
        """
        if usage is None:
            return 0.0
        return float(getattr(usage, "cost", 0.0) or 0.0)

    @staticmethod
    def _provider_prefs(model: str) -> dict[str, Any] | None:
        """Preferencias `provider` de OpenRouter para `model` (HU-077).

        Lee `settings.openrouter_provider_prefs` en cada pedido (import diferido,
        como `_ensure_client`). Devuelve None si la variable esta vacia, si el
        modelo no figura o si el JSON es invalido; en este ultimo caso deja un
        log de error y el pedido sale como siempre.
        """
        from ai_gateway.config import settings

        raw = (settings.openrouter_provider_prefs or "").strip()
        if not raw:
            return None
        try:
            prefs = json.loads(raw)
        except ValueError:
            _logger.error(
                "OPENROUTER_PROVIDER_PREFS no es JSON valido; se ignora (inicio: %r)",
                raw[:80],
            )
            return None
        if not isinstance(prefs, dict):
            _logger.error(
                "OPENROUTER_PROVIDER_PREFS debe ser un objeto JSON; se ignora (tipo: %s)",
                type(prefs).__name__,
            )
            return None
        model_prefs = prefs.get(model)
        if model_prefs is None:
            return None
        if not isinstance(model_prefs, dict):
            _logger.error(
                "OPENROUTER_PROVIDER_PREFS[%r] debe ser un objeto; se ignora (tipo: %s)",
                model,
                type(model_prefs).__name__,
            )
            return None
        return model_prefs

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        client = self._ensure_client()

        # Pide el costo real de OpenRouter en el usage (sin tabla PRICING propia).
        extra_body: dict[str, Any] = {"usage": {"include": True}}
        prefs = self._provider_prefs(request.model)
        if prefs is not None:
            extra_body["provider"] = prefs
        kwargs: dict[str, Any] = {
            "model": request.model,
            "messages": request.messages,
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
            "extra_body": extra_body,
        }
        if request.response_format:
            kwargs["response_format"] = request.response_format

        result = await client.chat.completions.create(**kwargs)

        choice = result.choices[0]
        content = choice.message.content or ""
        usage = result.usage
        input_tok = usage.prompt_tokens if usage else 0
        output_tok = usage.completion_tokens if usage else 0
        cost = self._extract_cost(usage)

        return CompletionResponse(
            content=content,
            model=request.model,
            provider="openrouter",
            input_tokens=input_tok,
            output_tokens=output_tok,
            cost_usd=cost,
        )

    async def stream_complete(self, request: CompletionRequest) -> AsyncIterator[str]:
        client = self._ensure_client()

        kwargs: dict[str, Any] = {
            "model": request.model,
            "messages": request.messages,
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
            "stream": True,
        }
        prefs = self._provider_prefs(request.model)
        if prefs is not None:
            kwargs["extra_body"] = {"provider": prefs}

        stream = await client.chat.completions.create(**kwargs)

        async for chunk in stream:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            if delta and delta.content:
                yield delta.content


@lru_cache(maxsize=1)
def get_provider(name: str = "") -> BaseProvider:  # noqa: PLR0911
    """Factory de providers. name='mock' para tests.

    Resolución de provider:
        1. Argumento explícito `name` (tests) — si es desconocido, raise ValueError.
        2. Env var `LLM_PROVIDER` (override de runtime) — si es desconocido,
           log warning + fallback a mock (para no tirar 502 en dev cuando el
           `.env` del usuario apunta a un provider no implementado todavía,
           ej. `mistral`/`gemini` que están DEFERIDOS por epic ai-native-completion).
        3. `Settings.llm_provider` (default `mock`, ver CLAUDE.md) — mismo
           comportamiento que (2): unknown → warning + mock.
    """
    if name:
        which = name.lower()
        from_runtime_config = False
    elif "LLM_PROVIDER" in os.environ:
        which = os.environ["LLM_PROVIDER"].lower()
        from_runtime_config = True
    else:
        # Import diferido: evita ciclo si tests parchean settings antes de importar.
        from ai_gateway.config import settings

        which = settings.llm_provider.lower()
        from_runtime_config = True
    if which == "mock":
        return MockProvider()
    if which == "anthropic":
        return AnthropicProvider()
    if which == "mistral":
        return MistralProvider()
    if which == "openai":
        return OpenAIProvider()
    if which == "gemini":
        return GeminiProvider()
    if which == "openrouter":
        # Motor global: LLM_PROVIDER=openrouter rutea TODO por OpenRouter. La key
        # se lee de OPENROUTER_API_KEY en el __init__. Si no hay key, el provider
        # se instancia igual pero falla recien al primer call — por eso el default
        # de `llm_provider` se mantiene en `mock` (ver config.py) y el ruteo real
        # se hace por modelo namespaced + seguridad keyless en routes/complete.py.
        return OpenRouterProvider()
    if from_runtime_config:
        import logging

        logging.getLogger(__name__).warning(
            "Provider '%s' desconocido o no implementado todavía; cayendo a mock. "
            "Setear LLM_PROVIDER=mock explícitamente para silenciar este warning.",
            which,
        )
        return MockProvider()
    raise ValueError(f"Provider desconocido: {which}")
