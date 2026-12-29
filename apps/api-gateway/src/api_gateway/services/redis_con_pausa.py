"""Cliente Redis de los rate limiters, con pausa cuando Redis no responde.

Cada pedido consulta Redis hasta tres veces, una detrás de otra (límite por IP,
por usuario y por path). Sin pausa, un Redis que no contesta suma su espera en
cada consulta de cada pedido. Acá, tras un fallo de conexión, las consultas
siguientes fallan en el acto durante `pausa_segundos`; vencida la pausa, un solo
pedido prueba si volvió y los demás no esperan.

No cambia qué hace cada límite sin Redis: por IP y por path dejan pasar, y el
de usuario cuenta en memoria. La pausa es de cada proceso.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from typing import TypeVar

import redis.asyncio as redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError

from api_gateway.services.rate_limit import _RedisLike

logger = logging.getLogger(__name__)

T = TypeVar("T")

_SIN_RESPUESTA = (RedisConnectionError, RedisTimeoutError, OSError)


class RedisEnPausaError(Exception):
    """No se consultó a Redis: falló hace menos de `pausa_segundos`."""


def crear_redis_rate_limit(url: str, timeout_segundos: float) -> redis.Redis:
    """Cliente con espera corta. Sin estos valores redis-py espera 5 s por
    intento y reintenta varias veces. El reintento único cubre una conexión
    del pool que quedó vieja."""
    return redis.from_url(
        url,
        decode_responses=True,
        health_check_interval=30,
        socket_keepalive=True,
        socket_connect_timeout=timeout_segundos,
        socket_timeout=timeout_segundos,
        retry=Retry(NoBackoff(), 1),
    )


class RedisConPausa:
    """Los comandos que usa `RateLimiter`, con la pausa compartida entre todos."""

    def __init__(self, cliente: _RedisLike, pausa_segundos: float) -> None:
        self._cliente = cliente
        self._pausa_segundos = pausa_segundos
        self._pausa_hasta = float("-inf")
        self._caido = False

    async def incr(self, key: str, /) -> int:
        return await self._consultar(lambda: self._cliente.incr(key))

    async def expire(self, key: str, seconds: int, /) -> bool:
        return await self._consultar(lambda: self._cliente.expire(key, seconds))

    async def ttl(self, key: str, /) -> int:
        return await self._consultar(lambda: self._cliente.ttl(key))

    async def _consultar(self, comando: Callable[[], Awaitable[T]]) -> T:
        ahora = time.monotonic()
        if ahora < self._pausa_hasta:
            raise RedisEnPausaError
        if self._caido:
            # Este pedido prueba si volvió; el resto sigue en pausa mientras.
            self._pausa_hasta = ahora + self._pausa_segundos
        try:
            valor = await comando()
        except _SIN_RESPUESTA:
            self._caido = True
            self._pausa_hasta = time.monotonic() + self._pausa_segundos
            raise
        if self._caido:
            self._caido = False
            self._pausa_hasta = float("-inf")
            logger.warning("rate_limit_redis_volvio")
        return valor


def registrar_falla(log: logging.Logger, evento: str, exc: Exception) -> None:
    """Un fallo real va con su traza; un pedido en pausa no ensucia el log."""
    if isinstance(exc, RedisEnPausaError):
        log.debug("%s redis_en_pausa", evento)
    else:
        log.error(evento, exc_info=exc)
