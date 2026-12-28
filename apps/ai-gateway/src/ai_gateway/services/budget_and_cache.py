"""Budget tracking + caché de respuestas idempotentes.

Budget: por tenant + por feature. Si el gasto mensual supera el límite,
se rechazan requests hasta el próximo mes (o hasta que docente_admin
suba el límite).

Caché: para requests con `temperature=0` (determinista), guardamos el
resultado bajo `tenant + hash(input + model + params)`. En clasificación esto
ahorra ~40% de invocaciones.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass
from uuid import UUID

import redis.asyncio as redis

from ai_gateway.providers.base import CompletionRequest, CompletionResponse

logger = logging.getLogger(__name__)


@dataclass
class BudgetStatus:
    used_usd: float
    limit_usd: float
    remaining_usd: float
    exceeded: bool


class BudgetTracker:
    """Contabilidad de gasto por (tenant, feature) con Redis.

    Clave: `aigw:budget:{tenant_id}:{feature}:{YYYY-MM}` → float acumulado.
    `check` solo LEE (sirve para informar y para cortar temprano); lo que
    impide pasarse del límite con pedidos simultáneos es `ReservaDePresupuesto`,
    que usa la misma clave.
    """

    def __init__(self, redis_client: redis.Redis) -> None:
        self.redis = redis_client

    def _key(self, tenant_id: UUID, feature: str, month: str) -> str:
        return f"aigw:budget:{tenant_id}:{feature}:{month}"

    async def check(self, tenant_id: UUID, feature: str, limit_usd: float) -> BudgetStatus:
        from datetime import UTC, datetime

        month = datetime.now(UTC).strftime("%Y-%m")
        key = self._key(tenant_id, feature, month)
        used_str = await self.redis.get(key)
        used = float(used_str) if used_str else 0.0
        remaining = max(0.0, limit_usd - used)
        return BudgetStatus(
            used_usd=used,
            limit_usd=limit_usd,
            remaining_usd=remaining,
            exceeded=used >= limit_usd,
        )

    async def charge(self, tenant_id: UUID, feature: str, cost_usd: float) -> float:
        """Suma al contador. Devuelve el nuevo total."""
        from datetime import UTC, datetime

        month = datetime.now(UTC).strftime("%Y-%m")
        key = self._key(tenant_id, feature, month)
        new_total = await self.redis.incrbyfloat(key, cost_usd)
        # TTL de 35 días para que expire pasado el mes
        await self.redis.expire(key, 35 * 24 * 3600)
        return float(new_total)


@dataclass(frozen=True)
class Reserva:
    """Monto apartado en un contador antes de llamar al proveedor."""

    key: str
    monto_usd: float


def _mes_actual() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).strftime("%Y-%m")


class ReservaDePresupuesto:
    """Reserva y liquidación sobre un contador mensual de Redis.

    `check` + `charge` son dos pasos: N pedidos simultáneos leen el mismo
    gasto, pasan todos y recién después suman. Acá el pedido APARTA una
    estimación antes de llamar al proveedor y la ajusta al costo real al
    terminar.

    La reserva es un `INCRBYFLOAT` (atómico): si el total resultante supera el
    límite, se devuelve lo apartado y el pedido se rechaza. Dos pedidos
    simultáneos pueden rechazarse de más por un instante, pero el contador
    nunca deja pasar más de lo que el límite admite. No usa scripts de Redis.
    """

    TTL_SECONDS = 35 * 24 * 3600

    def __init__(self, redis_client: redis.Redis) -> None:
        self.redis = redis_client

    @staticmethod
    def clave_tenant(tenant_id: UUID, feature: str) -> str:
        return f"aigw:budget:{tenant_id}:{feature}:{_mes_actual()}"

    @staticmethod
    def clave_de_key(key_id: UUID) -> str:
        return f"aigw:budget:key:{key_id}:{_mes_actual()}"

    async def existe(self, key: str) -> bool:
        return bool(await self.redis.exists(key))

    async def sembrar(self, key: str, usado_usd: float) -> None:
        """Fija el valor inicial del contador si todavía no existe."""
        await self.redis.set(key, usado_usd, nx=True, ex=self.TTL_SECONDS)

    async def reservar(self, key: str, monto_usd: float, limit_usd: float) -> Reserva | None:
        """Aparta `monto_usd`. Devuelve None si con eso se supera el límite."""
        total = float(await self.redis.incrbyfloat(key, monto_usd))
        if total > limit_usd:
            await self.redis.incrbyfloat(key, -monto_usd)
            return None
        await self.redis.expire(key, self.TTL_SECONDS)
        return Reserva(key=key, monto_usd=monto_usd)

    async def liquidar(self, reserva: Reserva, costo_real_usd: float) -> float:
        """Reemplaza lo apartado por el costo real (0 = devolver todo)."""
        total = await self.redis.incrbyfloat(reserva.key, costo_real_usd - reserva.monto_usd)
        return float(total)


class ResponseCache:
    """Caché de respuestas idempotentes (temperature=0).

    Solo cachea si `temperature=0` — en otros casos, cada invocación
    puede dar resultados distintos y cachear sería incorrecto.
    """

    # Versión del formato de la clave. La "v1" implícita era
    # `aigw:cache:{sha256}`, sin tenant.
    VERSION_DE_CLAVE = "v2"

    def __init__(self, redis_client: redis.Redis, ttl_seconds: int = 7 * 24 * 3600) -> None:
        self.redis = redis_client
        self.ttl = ttl_seconds

    def _key(self, request: CompletionRequest, tenant_id: UUID) -> str:
        """Clave de una respuesta: versión de formato, tenant y hash del pedido.

        El tenant va en la clave para que dos tenants nunca compartan una
        respuesta cacheada (ANV5-CRYPTO-001). `response_format` entra al hash
        porque el mismo pedido con otro esquema de salida es otra respuesta.
        Si cambia lo que entra al hash, subir `VERSION_DE_CLAVE`: las entradas
        viejas dejan de leerse y vencen solas por TTL.
        """
        canonical = json.dumps(
            {
                "messages": request.messages,
                "model": request.model,
                "temperature": request.temperature,
                "max_tokens": request.max_tokens,
                "response_format": request.response_format,
            },
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return f"aigw:cache:{self.VERSION_DE_CLAVE}:{tenant_id}:{digest}"

    def _is_cacheable(self, request: CompletionRequest) -> bool:
        return request.temperature == 0.0 and not request.stream

    async def get(self, request: CompletionRequest, tenant_id: UUID) -> CompletionResponse | None:
        if not self._is_cacheable(request):
            return None
        raw = await self.redis.get(self._key(request, tenant_id))
        if raw is None:
            return None
        try:
            data = json.loads(raw)
            return CompletionResponse(**data, cache_hit=True)
        except Exception:
            return None

    async def set(
        self, request: CompletionRequest, response: CompletionResponse, tenant_id: UUID
    ) -> None:
        if not self._is_cacheable(request):
            return
        # No guardar cache_hit en el blob (se setea al leer)
        payload = {
            "content": response.content,
            "model": response.model,
            "provider": response.provider,
            "input_tokens": response.input_tokens,
            "output_tokens": response.output_tokens,
            "cost_usd": response.cost_usd,
        }
        await self.redis.setex(
            self._key(request, tenant_id),
            self.ttl,
            json.dumps(payload),
        )
