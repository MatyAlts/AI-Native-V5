"""Endpoints del ai-gateway.

POST /api/v1/complete    → completion (sync, JSON)
POST /api/v1/stream      → SSE de completion streaming
GET  /api/v1/budget      → estado actual del budget del tenant
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

import redis.asyncio as redis
from fastapi import APIRouter, Depends, Header, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ai_gateway.auth import require_service_token
from ai_gateway.config import settings
from ai_gateway.metrics import (
    ai_gateway_budget_remaining_usd,
    ai_gateway_cache_hits_total,
    ai_gateway_fallback_total,
    ai_gateway_request_duration_seconds,
    ai_gateway_requests_total,
    ai_gateway_tokens_total,
)
from ai_gateway.providers.base import (
    AnthropicProvider,
    BaseProvider,
    CompletionRequest,
    CompletionResponse,
    GeminiProvider,
    MistralProvider,
    OpenAIProvider,
    OpenRouterProvider,
    get_provider,
)
from ai_gateway.services.budget_and_cache import (
    BudgetTracker,
    Reserva,
    ReservaDePresupuesto,
    ResponseCache,
)
from ai_gateway.services.byok import (
    ResolvedKey,
    get_byok_key_usage,
    increment_env_fallback_usage,
    increment_usage,
    resolve_byok_key,
)

logger = logging.getLogger(__name__)

# El proxy de LLM (`/complete`, `/stream`, `/budget`) es solo entre servicios:
# cada ruta exige `X-Internal-Service-Token`. La firma del gateway no alcanza
# (ANV5-AI-002); el detalle esta en `auth.require_service_token`.
router = APIRouter(
    prefix="/api/v1",
    tags=["ai-gateway"],
    dependencies=[Depends(require_service_token)],
)

# Lista cerrada de `feature`. Es la clave del presupuesto (`aigw:budget:{tenant}:
# {feature}:{mes}`) y la etiqueta de las metricas: un valor libre deja que quien
# llama abra un presupuesto nuevo con el contador en cero. Al sumar un consumidor
# del proxy, sumar aca su feature.
Feature = Literal[
    "tutor",
    "correccion",
    "devolucion",
    "ejercicio_generator",
    "tp_generator",
    "episode_eje_fino",
]


# ── Resiliencia del streaming LLM ───────────────────────────────────
# Gemini (y otros) tiran 503 "model overloaded" en picos, AUN en tier pago. Si
# el stream se cortaba a la mitad, el caller veía un token suelto (ej. "M"). Para
# evitarlo: buffereamos la respuesta entera con reintentos y SOLO la emitimos
# cuando está completa — el alumno recibe todo o un error limpio, nunca basura.

_RETRIABLE_MARKERS = (
    "503",
    "500",
    "502",
    "504",
    "429",
    "unavailable",
    "overloaded",
    "high demand",
    "timeout",
    "timed out",
    "rate limit",
    "temporarily",
    "connection",
    "reset",
    "deadline",
    "resource_exhausted",
)


class EmptyLLMResponseError(RuntimeError):
    """El modelo terminó el stream sin texto (o sólo con espacios en blanco).

    HU-116: DeepSeek por OpenRouter devolvía a veces 0 caracteres (18 de 343
    respuestas del Pre, 12/12/2026) y se daba por éxito: un `done` sin tokens.
    Se trata como un error transitorio: reintento, respaldo y si no, `error`.
    """


def _is_retriable(exc: Exception) -> bool:
    if isinstance(exc, EmptyLLMResponseError):
        return True
    msg = str(exc).lower()
    return any(m in msg for m in _RETRIABLE_MARKERS)


async def _complete_with_retry(provider: BaseProvider, req: CompletionRequest, max_attempts: int):
    """Llama a provider.complete reintentando errores transitorios.

    Paridad con `_complete_con_texto` del path de streaming: los picos de
    'model overloaded' (503) de Gemini u otros se reintentan con backoff en vez
    de reventar el request del caller. Los errores permanentes fallan rápido.
    """
    last_err: Exception | None = None
    for attempt in range(max_attempts):
        try:
            return await provider.complete(req)
        except Exception as exc:
            last_err = exc
            if not _is_retriable(exc) or attempt == max_attempts - 1:
                raise
            backoff = 0.6 * (2**attempt)
            logger.warning(
                "llm_complete_retry attempt=%d/%d model=%s backoff=%.1fs err=%s",
                attempt + 1,
                max_attempts,
                req.model,
                backoff,
                exc,
            )
            await asyncio.sleep(backoff)
    raise last_err if last_err else RuntimeError("complete failed")


async def _complete_con_texto(
    provider: BaseProvider, req: CompletionRequest, max_attempts: int
) -> CompletionResponse:
    """`provider.complete` con reintentos, tratando la respuesta vacía como
    error transitorio (HU-116). Lo usa `/stream`, que junta la respuesta entera
    antes de emitir: pedirla sin streaming trae el `usage` real del proveedor.
    """
    last_err: Exception | None = None
    for attempt in range(max_attempts):
        try:
            response = await provider.complete(req)
            if not (response.content or "").strip():
                raise EmptyLLMResponseError(f"respuesta vacía del modelo {req.model}")
            return response
        except Exception as exc:
            last_err = exc
            if isinstance(exc, EmptyLLMResponseError):
                logger.warning(
                    "llm_stream_empty attempt=%d/%d model=%s",
                    attempt + 1,
                    max_attempts,
                    req.model,
                )
            if not _is_retriable(exc) or attempt == max_attempts - 1:
                raise
            backoff = 0.6 * (2**attempt)
            logger.warning(
                "llm_stream_retry attempt=%d/%d model=%s backoff=%.1fs err=%s",
                attempt + 1,
                max_attempts,
                req.model,
                backoff,
                exc,
            )
            await asyncio.sleep(backoff)
    raise last_err if last_err else RuntimeError("stream failed")


# ── Presupuesto: estimación, reserva y liquidación ───────────────────

# Precios por defecto (USD por millón de tokens) para ESTIMAR antes de llamar
# y para cobrar cuando el proveedor informa tokens pero no costo.
_PRECIO_ENTRADA_POR_MILLON = 1.0
_PRECIO_SALIDA_POR_MILLON = 5.0


def _estimar_costo(req: CompletionRequest) -> float:
    """Techo aproximado del pedido: entrada por caracteres (~4 por token) más
    `max_tokens` de salida. Es lo que se aparta antes de llamar al proveedor."""
    chars = sum(len(m.get("content") or "") for m in req.messages)
    return (
        chars / 4 * _PRECIO_ENTRADA_POR_MILLON + req.max_tokens * _PRECIO_SALIDA_POR_MILLON
    ) / 1_000_000


def _costo_a_cobrar(response: CompletionResponse) -> float:
    """Costo real del proveedor. Si informa tokens y costo 0 (precio
    desconocido), se estima con los precios por defecto: no cobrar nada deja
    el presupuesto sin efecto. El proveedor `mock` no cuesta."""
    if response.cost_usd > 0 or response.provider == "mock":
        return response.cost_usd
    return (
        response.input_tokens * _PRECIO_ENTRADA_POR_MILLON
        + response.output_tokens * _PRECIO_SALIDA_POR_MILLON
    ) / 1_000_000


async def _reservar_presupuesto(
    reservas: ReservaDePresupuesto,
    caller: ServiceCaller,
    feature: str,
    limit: float,
    resolved: ResolvedKey | None,
    estimado: float,
) -> list[Reserva]:
    """Aparta el estimado en el presupuesto del tenant y, si la clave BYOK
    tiene `monthly_budget_usd`, también en el de la clave. 429 si no entra."""
    del_tenant = await reservas.reservar(
        ReservaDePresupuesto.clave_tenant(caller.tenant_id, feature), estimado, limit
    )
    if del_tenant is None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Budget excedido",
        )
    hechas = [del_tenant]

    if (
        resolved is not None
        and resolved.key_id is not None
        and resolved.monthly_budget_usd is not None
    ):
        clave = ReservaDePresupuesto.clave_de_key(resolved.key_id)
        try:
            if not await reservas.existe(clave):
                # El contador de la clave arranca del gasto ya registrado en la
                # base (Redis pudo haberse vaciado a mitad de mes).
                uso = await get_byok_key_usage(caller.tenant_id, resolved.key_id)
                await reservas.sembrar(clave, float(uso.get("cost_usd_total") or 0.0))
            de_la_clave = await reservas.reservar(clave, estimado, resolved.monthly_budget_usd)
        except Exception:
            await _liquidar_presupuesto(reservas, hechas, 0.0)
            raise
        if de_la_clave is None:
            await _liquidar_presupuesto(reservas, hechas, 0.0)
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Presupuesto mensual de la clave excedido",
            )
        hechas.append(de_la_clave)
    return hechas


async def _liquidar_presupuesto(
    reservas: ReservaDePresupuesto, hechas: list[Reserva], costo_real: float
) -> float:
    """Ajusta cada reserva al costo real (0 devuelve todo). Devuelve el total
    del tenant, que es siempre la primera reserva."""
    total_tenant = 0.0
    for i, reserva in enumerate(hechas):
        total = await reservas.liquidar(reserva, costo_real)
        if i == 0:
            total_tenant = total
    return total_tenant


async def _registrar_uso_de_clave(
    caller: ServiceCaller,
    resolved: ResolvedKey | None,
    response: CompletionResponse,
    costo: float,
) -> None:
    """Audit trail en `byok_keys_usage`. Best-effort: si falla NO se bloquea la
    respuesta del LLM al caller.

    - Clave real de la base: UPSERT por (key_id, yyyymm).
    - `env_fallback` (clave global del entorno): contra una BYOKKey sentinel
      determinista por (tenant, provider).
    """
    if resolved is None:
        return
    if resolved.key_id is not None:
        try:
            await increment_usage(
                tenant_id=caller.tenant_id,
                key_id=resolved.key_id,
                tokens_input=response.input_tokens,
                tokens_output=response.output_tokens,
                cost_usd=costo,
            )
        except Exception:
            logger.exception("byok_increment_usage_failed key_id=%s", resolved.key_id)
    elif resolved.scope_resolved == "env_fallback":
        try:
            await increment_env_fallback_usage(
                tenant_id=caller.tenant_id,
                provider=resolved.provider,
                tokens_input=response.input_tokens,
                tokens_output=response.output_tokens,
                cost_usd=costo,
            )
        except Exception:
            logger.exception(
                "byok_increment_env_fallback_usage_failed tenant=%s provider=%s",
                caller.tenant_id,
                resolved.provider,
            )


def _emit_text_chunks(text: str, size: int = 48):
    """Parte el texto completo en chunks para re-emitir con efecto de tipeo,
    preservando TODOS los caracteres (incluidos saltos de línea)."""
    for i in range(0, len(text), size):
        yield text[i : i + size]


_redis_client: redis.Redis | None = None


def _get_redis() -> redis.Redis:
    global _redis_client
    if _redis_client is None:
        # Resiliencia del cliente de budget+cache (path del tutor bajo carga):
        # health_check_interval evita usar una conexión colgada sin avisar;
        # retry_on_timeout + connect_timeout cortan cuelgues en reconexión.
        # NOTA: esto NO afecta el readiness del servicio — ese usa check_redis()
        # con su propia conexión. El "degraded" pre-existente del ai-gateway es
        # el check non-critical de llm_provider en modo mock, no Redis.
        _redis_client = redis.from_url(
            settings.redis_url,
            decode_responses=True,
            health_check_interval=30,
            retry_on_timeout=True,
            socket_connect_timeout=5,
        )
    return _redis_client


# ── Schemas ─────────────────────────────────────────────────────────


class Message(BaseModel):
    role: str = Field(pattern=r"^(system|user|assistant)$")
    content: str


class CompleteRequest(BaseModel):
    messages: list[Message]
    model: str
    feature: Feature
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    # El techo de 8192 databa de cuando los modelos disponibles no daban mas.
    # Los actuales (Gemini 2.x/2.5) admiten 64k de salida, y el generador de
    # ejercicios los necesita: un ejercicio completo del ADR-048 (enunciado +
    # banco socratico N1-N4 + misconceptions + anti-patrones + tests + rubrica)
    # supera los 8192 y volvia TRUNCADO a mitad de string, con el parser
    # reportando "JSON invalido" (incidente 2026-07-27).
    # Subirlo es backward-compatible: valida un rango MAS amplio, ningun caller
    # que mandaba <= 8192 cambia de comportamiento. El gasto real sigue acotado
    # por el budget por tenant del ai-gateway, no por este techo.
    max_tokens: int = Field(default=1024, ge=1, le=65536)
    # Sec 6 epic ai-native-completion-and-byok / ADR-040: opcional. Cuando esta
    # presente, el resolver BYOK busca key con scope=materia primero. Si esta
    # ausente, fallback a scope=tenant (metrica `byok_key_resolution_total`
    # con label `resolved_scope="tenant_fallback_no_materia"`). NO breaking —
    # callers viejos siguen funcionando, solo no se benefician del scope
    # materia para BYOK.
    materia_id: UUID | None = Field(default=None)
    # `dict[str, Any]` y no `dict[str, str]`: la salida estructurada por
    # esquema (`{"type": "json_schema", "json_schema": {...}}`) lleva un objeto
    # anidado, y con el tipo viejo Pydantic la rechazaba con un 422 —
    # *"Input should be a valid string"* sobre `body.response_format.json_schema`.
    #
    # El gateway no interpreta este campo: lo pasa TAL CUAL al SDK del
    # proveedor (ver `providers/base.py`), que sí entiende las dos formas. O
    # sea que el tipo estrecho no protegía nada: sólo prohibía, del lado
    # nuestro, una capacidad que el proveedor ya tiene.
    #
    # Backwards-compatible por construcción: todo `{"type": "json_object"}` que
    # se manda hoy sigue validando igual.
    #
    # Lo destapó el corrector propio (2026-09-03), que pide un esquema con los
    # nombres de los criterios como `enum` para que el modelo no pueda devolver
    # uno que después no empareje con la rúbrica del docente.
    response_format: dict[str, Any] | None = Field(default=None)


class CompleteResponse(BaseModel):
    content: str
    model: str
    provider: str
    feature: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    cache_hit: bool
    budget_status: dict


class BudgetOut(BaseModel):
    tenant_id: UUID
    feature: str
    month: str
    used_usd: float
    limit_usd: float
    remaining_usd: float
    exceeded: bool


# ── Auth minimal ────────────────────────────────────────────────────


@dataclass(frozen=True)
class ServiceCaller:
    tenant_id: UUID
    caller: str  # "tutor-service" | "classifier-service" | ...


async def get_caller(
    x_tenant_id: str = Header(),
    x_caller: str = Header(),
) -> ServiceCaller:
    """Los clientes del ai-gateway son OTROS servicios de la plataforma,
    no usuarios finales. Se autentican con service account (en F5 con mTLS
    o JWT de cliente). Por ahora headers X-* son suficientes."""
    return ServiceCaller(tenant_id=UUID(x_tenant_id), caller=x_caller)


# ── BYOK → Provider helpers ──────────────────────────────────────────

_MODEL_TO_PROVIDER: dict[str, str] = {
    "claude": "anthropic",
    "mistral": "mistral",
    "codestral": "mistral",
    "gpt": "openai",
    "gemini": "gemini",
    "gemma": "gemini",
}


def _infer_provider_name(model: str) -> str:
    # Regla OpenRouter (motor global): cualquier modelo namespaced (`openai/...`,
    # `google/...`, `anthropic/...`) se rutea por OpenRouter. La seguridad keyless
    # (strip de namespace + fallback nativo si NO hay key openrouter) vive en
    # `_resolve_provider_and_model` — esta funcion solo clasifica el string.
    if "/" in model:
        return "openrouter"
    model_lower = model.lower()
    for prefix, prov in _MODEL_TO_PROVIDER.items():
        if prefix in model_lower:
            return prov
    return "anthropic"


def _strip_namespace(model: str) -> str:
    """Saca el namespace de un modelo OpenRouter: `google/gemini-2.5-flash`
    → `gemini-2.5-flash`, `openai/gpt-4o-mini` → `gpt-4o-mini`. Sin `/`, no-op."""
    return model.split("/", 1)[1] if "/" in model else model


def _make_provider(provider_name: str, api_key: str) -> BaseProvider:
    if provider_name == "anthropic":
        return AnthropicProvider(api_key=api_key)
    if provider_name == "mistral":
        return MistralProvider(api_key=api_key)
    if provider_name == "openai":
        return OpenAIProvider(api_key=api_key)
    if provider_name == "gemini":
        return GeminiProvider(api_key=api_key)
    if provider_name == "openrouter":
        return OpenRouterProvider(api_key=api_key)
    return AnthropicProvider(api_key=api_key)


async def _resolve_provider_and_model(
    tenant_id: UUID, model: str, materia_id: UUID | None
) -> tuple[BaseProvider, str, ResolvedKey | None]:
    """Resuelve `(provider, modelo_efectivo, resolved_key)` con SEGURIDAD KEYLESS.

    - Modelo namespaced (`openai/gpt-4o-mini`) → se intenta OpenRouter. Si hay key
      openrouter resoluble (BYOK por scope o env `OPENROUTER_API_KEY`), se usa
      `OpenRouterProvider` con el modelo namespaced tal cual.
    - Si NO hay key openrouter, se STRIPPEA el namespace y se re-infiere el provider
      nativo (`google/gemini-2.5-flash` → gemini + `gemini-2.5-flash`;
      `openai/gpt-4o-mini` → openai + `gpt-4o-mini`), resolviendo la key NATIVA por
      el mismo resolver jerarquico. Asi un deploy sin OPENROUTER_API_KEY es no-op de
      ruteo: se comporta igual que hoy (provider nativo directo).
    - Si tampoco hay key nativa, cae a `get_provider()` (mock en dev) con el modelo
      ya strippeado.
    - Modelo sin namespace → provider nativo directo, igual que antes.

    Devuelve el modelo EFECTIVO que debe ir al provider (strippeado cuando se cae a
    nativo) y el `ResolvedKey` (o None) para el audit trail de BYOK/env_fallback.
    """
    provider_name = _infer_provider_name(model)

    if provider_name == "openrouter":
        resolved = await resolve_byok_key(
            tenant_id=tenant_id, provider="openrouter", materia_id=materia_id
        )
        if resolved and resolved.plaintext:
            return _make_provider("openrouter", resolved.plaintext), model, resolved
        # Keyless fallback: strip namespace + provider nativo.
        native_model = _strip_namespace(model)
        native_name = _infer_provider_name(native_model)
        resolved = await resolve_byok_key(
            tenant_id=tenant_id, provider=native_name, materia_id=materia_id
        )
        if resolved and resolved.plaintext:
            return _make_provider(resolved.provider, resolved.plaintext), native_model, resolved
        return get_provider(), native_model, None

    resolved = await resolve_byok_key(
        tenant_id=tenant_id, provider=provider_name, materia_id=materia_id
    )
    if resolved and resolved.plaintext:
        return _make_provider(resolved.provider, resolved.plaintext), model, resolved
    return get_provider(), model, None


# ── Endpoints ────────────────────────────────────────────────────────


@router.post("/complete", response_model=CompleteResponse)
async def complete(
    req: CompleteRequest,
    caller: ServiceCaller = Depends(get_caller),
) -> CompleteResponse:
    """Completion síncrona. Aplica budget + caché antes de llamar al provider."""
    redis_client = _get_redis()
    tracker = BudgetTracker(redis_client)
    cache = ResponseCache(redis_client)

    # Métrica: cada request entra al counter total (denominador del cache hit rate).
    ai_gateway_requests_total.add(1, {"feature": req.feature})

    # 1. Check budget (el límite se toma de la config del tenant; por ahora,
    # un default global. En F4 se consulta academic-service por el límite
    # específico del tenant/feature).
    limit = settings.default_monthly_budget_usd
    status_info = await tracker.check(caller.tenant_id, req.feature, limit)
    if status_info.exceeded:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"Budget excedido para {caller.tenant_id}/{req.feature}: "
                f"gastado ${status_info.used_usd:.2f} de ${limit:.2f}"
            ),
        )

    # 2. Armar request interno
    internal_req = CompletionRequest(
        messages=[m.model_dump() for m in req.messages],
        model=req.model,
        temperature=req.temperature,
        max_tokens=req.max_tokens,
        response_format=req.response_format,
    )

    # 3. Cache check
    cached = await cache.get(internal_req, caller.tenant_id)
    if cached:
        # Métrica: cache hit (numerador del cache hit rate).
        ai_gateway_cache_hits_total.add(1, {"feature": req.feature})
        logger.info(
            "cache_hit tenant=%s feature=%s model=%s",
            caller.tenant_id,
            req.feature,
            req.model,
        )
        return CompleteResponse(
            content=cached.content,
            model=cached.model,
            provider=cached.provider,
            feature=req.feature,
            input_tokens=cached.input_tokens,
            output_tokens=cached.output_tokens,
            cost_usd=0.0,
            cache_hit=True,
            budget_status={
                "used_usd": status_info.used_usd,
                "limit_usd": status_info.limit_usd,
                "remaining_usd": status_info.remaining_usd,
            },
        )

    # 4. Resolver provider + modelo efectivo con SEGURIDAD KEYLESS: modelo
    # namespaced → OpenRouter si hay key; si no, strip de namespace + provider
    # nativo (no-op de ruteo sin OPENROUTER_API_KEY). El modelo efectivo puede
    # diferir de req.model (strippeado), pero la cache se mantiene keyeada por
    # `internal_req` (req.model) para que get/set sean consistentes.
    provider, effective_model, resolved = await _resolve_provider_and_model(
        tenant_id=caller.tenant_id, model=req.model, materia_id=req.materia_id
    )
    if resolved is not None:
        logger.info(
            "byok_resolved tenant=%s scope=%s provider=%s key_id=%s model=%s",
            caller.tenant_id,
            resolved.scope_resolved,
            resolved.provider,
            resolved.key_id,
            effective_model,
        )
    provider_req = replace(internal_req, model=effective_model)

    # Reserva atómica ANTES de llamar: aparta una estimación en el presupuesto
    # del tenant (y en el de la clave, si tiene). Se ajusta al costo real al
    # terminar y se devuelve entera si el proveedor falla.
    reservas = ReservaDePresupuesto(redis_client)
    hechas = await _reservar_presupuesto(
        reservas, caller, req.feature, limit, resolved, _estimar_costo(provider_req)
    )

    _provider_start = time.perf_counter()
    # Retry de errores transitorios (503 "model overloaded", timeouts) + fallback
    # a modelo secundario, en paridad con /stream. Antes, un solo 503 de Gemini
    # tumbaba el request del generador (ejercicio/TP) mientras el tutor —que usa
    # /stream con retry— lo absorbía. Ahora ambos paths son igual de resilientes.
    try:
        response = await _complete_with_retry(
            provider, provider_req, settings.llm_stream_max_attempts
        )
    except Exception as primary_err:
        response = None
        fb_model = settings.llm_fallback_model
        if fb_model and fb_model != provider_req.model:
            ai_gateway_fallback_total.add(1, {"reason": "complete_model_fallback"})
            logger.warning(
                "llm_complete_fallback primary=%s fallback=%s err=%s",
                provider_req.model,
                fb_model,
                primary_err,
            )
            try:
                response = await _complete_with_retry(
                    provider,
                    replace(provider_req, model=fb_model),
                    settings.llm_stream_max_attempts,
                )
            except Exception:
                logger.exception("llm_complete_fallback_failed")
        if response is None:
            await _liquidar_presupuesto(reservas, hechas, 0.0)
            ai_gateway_fallback_total.add(1, {"reason": "provider_error"})
            logger.exception("provider_error")
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"LLM provider error: {primary_err}",
            )

    # Métrica: latencia del request al provider real (excluye cache hits).
    ai_gateway_request_duration_seconds.record(
        time.perf_counter() - _provider_start,
        {"provider": response.provider},
    )

    # 5. Cache + liquidación de la reserva + audit usage por key
    await cache.set(internal_req, response, caller.tenant_id)
    costo = _costo_a_cobrar(response)
    new_total = await _liquidar_presupuesto(reservas, hechas, costo)
    await _registrar_uso_de_clave(caller, resolved, response, costo)

    # Métricas: tokens consumidos + budget remaining.
    tenant_label = str(caller.tenant_id)
    ai_gateway_tokens_total.add(
        response.input_tokens,
        {"provider": response.provider, "kind": "input", "tenant_id": tenant_label},
    )
    ai_gateway_tokens_total.add(
        response.output_tokens,
        {"provider": response.provider, "kind": "output", "tenant_id": tenant_label},
    )
    # Budget remaining como delta — el gauge se construye con UpDownCounter
    # (descontamos el cost_usd de este request).
    ai_gateway_budget_remaining_usd.add(-costo, {"tenant_id": tenant_label})

    return CompleteResponse(
        content=response.content,
        model=response.model,
        provider=response.provider,
        feature=req.feature,
        input_tokens=response.input_tokens,
        output_tokens=response.output_tokens,
        cost_usd=costo,
        cache_hit=False,
        budget_status={
            "used_usd": new_total,
            "limit_usd": limit,
            "remaining_usd": max(0.0, limit - new_total),
        },
    )


@router.post("/stream")
async def stream_complete(
    req: CompleteRequest,
    caller: ServiceCaller = Depends(get_caller),
):
    """SSE streaming. El caller recibe chunks de texto en tiempo real.

    Cada evento es un JSON en el formato:
        data: {"type": "token", "content": "..."}
        data: {"type": "done", "usage": {...}}
    """
    redis_client = _get_redis()
    tracker = BudgetTracker(redis_client)
    limit = settings.default_monthly_budget_usd

    status_info = await tracker.check(caller.tenant_id, req.feature, limit)
    if status_info.exceeded:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Budget excedido",
        )

    # Resolver provider + modelo efectivo con SEGURIDAD KEYLESS (mismo criterio
    # que /complete): modelo namespaced → OpenRouter si hay key; si no, strip de
    # namespace + provider nativo. El `internal_req` se arma con el modelo EFECTIVO.
    provider, effective_model, resolved = await _resolve_provider_and_model(
        tenant_id=caller.tenant_id, model=req.model, materia_id=req.materia_id
    )
    if resolved is not None:
        logger.info(
            "byok_stream_resolved tenant=%s scope=%s provider=%s key_id=%s model=%s",
            caller.tenant_id,
            resolved.scope_resolved,
            resolved.provider,
            resolved.key_id,
            effective_model,
        )

    # Sin `stream=True`: el endpoint junta la respuesta ENTERA antes de emitir
    # (ver `event_stream`), así que se le pide al proveedor completa. Eso trae
    # el `usage` real (tokens de entrada y de salida, y el costo), que el
    # streaming del contrato `BaseProvider` no expone. Antes se cobraba una
    # estimación por caracteres de salida y la entrada no se contaba.
    internal_req = CompletionRequest(
        messages=[m.model_dump() for m in req.messages],
        model=effective_model,
        temperature=req.temperature,
        max_tokens=req.max_tokens,
    )

    # Reserva atómica antes de abrir el stream, para que el 429 sea un 429 real.
    reservas = ReservaDePresupuesto(redis_client)
    hechas = await _reservar_presupuesto(
        reservas, caller, req.feature, limit, resolved, _estimar_costo(internal_req)
    )

    async def event_stream():
        # Buffer + retry: juntamos la respuesta ENTERA con reintentos antes de
        # emitir nada. Así un 503 transitorio de Gemini no le deja al alumno un
        # token suelto ("M") — recibe la respuesta completa o un error limpio.
        response: CompletionResponse | None = None
        liquidada = False
        try:
            try:
                response = await _complete_con_texto(
                    provider, internal_req, settings.llm_stream_max_attempts
                )
            except Exception as primary_err:
                # Fallback a un modelo secundario si está configurado.
                fb_model = settings.llm_fallback_model
                if fb_model and fb_model != internal_req.model:
                    ai_gateway_fallback_total.add(1, {"reason": "stream_model_fallback"})
                    logger.warning(
                        "llm_stream_fallback primary=%s fallback=%s err=%s",
                        internal_req.model,
                        fb_model,
                        primary_err,
                    )
                    try:
                        response = await _complete_con_texto(
                            provider,
                            replace(internal_req, model=fb_model),
                            settings.llm_stream_max_attempts,
                        )
                    except Exception:
                        logger.exception("llm_stream_fallback_failed")
                if response is None:
                    logger.exception("llm_stream_failed model=%s", internal_req.model)
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "error",
                                "message": (
                                    "El tutor está sobrecargado en este momento. "
                                    "Reintentá en unos segundos."
                                ),
                            }
                        )
                        + "\n\n"
                    )
                    return

            # Liquidar ANTES de emitir: si el cliente corta a mitad del tipeo,
            # el pedido al proveedor ya se hizo y ya está cobrado.
            costo = _costo_a_cobrar(response)
            await _liquidar_presupuesto(reservas, hechas, costo)
            liquidada = True
            await _registrar_uso_de_clave(caller, resolved, response, costo)

            # Re-emitimos la respuesta completa en chunks (efecto tipeo) + done.
            for chunk in _emit_text_chunks(response.content):
                yield f"data: {json.dumps({'type': 'token', 'content': chunk})}\n\n"
            # `provider`, `tokens_input` y `tokens_output` los persiste el
            # tutor-service en el payload de `tutor_respondio`. Son los del
            # `usage` del proveedor. `estimated_cost_usd` conserva el nombre que
            # lee el cliente actual; lleva el mismo valor que `cost_usd`.
            done_payload = {
                "type": "done",
                "cost_usd": costo,
                "estimated_cost_usd": costo,
                "provider": response.provider,
                "tokens_input": response.input_tokens,
                "tokens_output": response.output_tokens,
            }
            yield f"data: {json.dumps(done_payload)}\n\n"
        finally:
            if not liquidada:
                # El proveedor falló o el pedido se cortó antes de cobrar: se
                # devuelve lo apartado.
                await _liquidar_presupuesto(reservas, hechas, 0.0)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/budget", response_model=BudgetOut)
async def get_budget(
    feature: Feature,
    caller: ServiceCaller = Depends(get_caller),
) -> BudgetOut:
    redis_client = _get_redis()
    tracker = BudgetTracker(redis_client)
    limit = settings.default_monthly_budget_usd
    status_info = await tracker.check(caller.tenant_id, feature, limit)
    return BudgetOut(
        tenant_id=caller.tenant_id,
        feature=feature,
        month=datetime.now(UTC).strftime("%Y-%m"),
        used_usd=status_info.used_usd,
        limit_usd=status_info.limit_usd,
        remaining_usd=status_info.remaining_usd,
        exceeded=status_info.exceeded,
    )
