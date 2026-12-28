"""Admisión de una generación con IA (ejercicio o TP): cuota, turno y lugar.

Los dos endpoints `/generate` exigen ser staff de la materia, pero una cuenta
que lo es podía pedir generaciones sin tope. Cada pedido hace hasta tres
intentos contra el LLM con `max_tokens` alto, y los dos comparten un semáforo de
pocos lugares que se tomaba sin límite de espera: cuatro pedidos de una cuenta
dejaban a los demás colgados.

Tres controles, en este orden:

1. **Una generación en curso por usuario.** La segunda simultánea recibe 429.
   Registro en memoria del proceso; con varios procesos (`web_concurrency` > 1)
   se anota además en Redis.
2. **Cuota por usuario**: `ai_generation_quota_max` pedidos por ventana,
   sumando ejercicios y TPs. Se cuenta el pedido, no cada intento. Al
   superarla, 429 con `Retry-After`.
3. **Lugar en el semáforo con espera acotada**: si no hay lugar en
   `ai_generation_semaphore_wait_seconds`, 503 con `Retry-After` y se devuelve
   la unidad de cuota.

La cuota FALLA CERRADA: si Redis no responde, 503. Es lo contrario del limiter
del canje de invitaciones de este mismo servicio (`services/rate_limit.py`), y
es a propósito: allá bloquear deja a un alumno sin inscribirse; acá dejar pasar
es gasto de LLM sin techo, y el generador no es un flujo del alumno.

Uso, desde la ruta (el decorador va DEBAJO de `@router.post`):

    @router.post("/generate")
    @con_generacion_ia
    async def generate_x(req, user=Depends(...)):
        ...autorización...
        await generacion_actual().admitir()
        ...governance, RAG...
        async with generacion_actual().lugar():
            ...LLM...

El decorador crea la `GeneracionIA` del pedido y libera el turno del usuario al
salir del handler, termine como termine. No cambia la firma que ve FastAPI.
"""

from __future__ import annotations

import asyncio
import functools
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from types import TracebackType
from typing import Any
from uuid import UUID

import redis.asyncio as aioredis
from fastapi import HTTPException, status

from academic_service.auth.dependencies import User
from academic_service.config import settings
from academic_service.services.ai_clients import get_generation_semaphore

logger = logging.getLogger(__name__)

_KEY_PREFIX = "academic:gen-ia"

# Segundos que se le sugieren al cliente cuando no hubo lugar en el semáforo.
_RETRY_AFTER_SIN_LUGAR = 30

# Vencimiento del turno anotado en Redis, por si el proceso muere sin soltarlo.
_TURNO_TTL_SECONDS = 600

# Usuarios con una generación en curso en este proceso.
_en_curso: set[tuple[UUID, UUID]] = set()

_redis: aioredis.Redis | None = None


def _get_redis() -> Any:
    global _redis
    if _redis is None:
        _redis = aioredis.from_url(settings.rate_limit_redis_url, decode_responses=True)
    return _redis


def _key(tenant_id: UUID, user_id: UUID) -> str:
    return f"{_KEY_PREFIX}:{tenant_id}:{user_id}"


def _no_disponible(exc: Exception) -> HTTPException:
    logger.error("generacion_ia_cuota_no_disponible err=%s", type(exc).__name__)
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="La generación con IA no está disponible en este momento. Reintentá en un rato.",
        headers={"Retry-After": str(_RETRY_AFTER_SIN_LUGAR)},
    )


def _ya_en_curso() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail="Ya tenés una generación con IA en curso. Esperá a que termine.",
    )


class GeneracionIA:
    """Una generación de un usuario. Ver el docstring del módulo."""

    def __init__(self, user: User) -> None:
        self._quien = (user.tenant_id, user.id)
        self._key = _key(user.tenant_id, user.id)
        self._con_turno = False
        self._key_turno = f"{self._key}:turno"
        self._con_turno_compartido = False
        self._cobrada = False

    async def __aenter__(self) -> GeneracionIA:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if self._con_turno:
            _en_curso.discard(self._quien)
            self._con_turno = False
        if self._con_turno_compartido:
            self._con_turno_compartido = False
            try:
                await _get_redis().delete(self._key_turno)
            except Exception as err:
                logger.warning("generacion_ia_no_se_libero_el_turno err=%s", type(err).__name__)

    async def admitir(self) -> None:
        """Toma el turno del usuario y consume una unidad de cuota.

        Se llama DESPUÉS de autorizar: un pedido que da 403 no gasta cuota.
        """
        if self._quien in _en_curso:
            raise _ya_en_curso()
        # Sin `await` entre el chequeo y el alta: dos pedidos del mismo usuario
        # no pueden pasar los dos.
        _en_curso.add(self._quien)
        self._con_turno = True
        if settings.web_concurrency > 1:
            try:
                tomado = await _get_redis().set(
                    self._key_turno, "1", nx=True, ex=_TURNO_TTL_SECONDS
                )
            except Exception as exc:
                raise _no_disponible(exc) from exc
            if not tomado:
                raise _ya_en_curso()
            self._con_turno_compartido = True

        limite = settings.ai_generation_quota_max
        ventana = settings.ai_generation_quota_window_seconds
        try:
            r = _get_redis()
            async with r.pipeline(transaction=True) as pipe:
                pipe.incr(self._key)
                pipe.expire(self._key, ventana, nx=True)
                usados, _ = await pipe.execute()
            usados = int(usados)
            if usados > limite:
                await r.decr(self._key)
                espera = int(await r.ttl(self._key))
            else:
                espera = 0
        except Exception as exc:
            raise _no_disponible(exc) from exc

        if usados > limite:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    f"Alcanzaste el límite de {limite} generaciones con IA cada "
                    f"{ventana // 60} minutos. Probá de nuevo más tarde."
                ),
                headers={"Retry-After": str(max(1, espera))},
            )
        self._cobrada = True

    async def _devolver_cuota(self) -> None:
        if not self._cobrada:
            return
        self._cobrada = False
        try:
            await _get_redis().decr(self._key)
        except Exception as exc:
            logger.warning("generacion_ia_no_se_devolvio_la_cuota err=%s", type(exc).__name__)

    @asynccontextmanager
    async def lugar(self) -> AsyncIterator[None]:
        """Lugar en el semáforo de generaciones, con espera acotada."""
        semaforo = get_generation_semaphore()
        try:
            await asyncio.wait_for(
                semaforo.acquire(), timeout=settings.ai_generation_semaphore_wait_seconds
            )
        except TimeoutError as exc:
            # No se generó nada: la unidad vuelve.
            await self._devolver_cuota()
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=("Hay muchas generaciones con IA en curso. Reintentá en unos segundos."),
                headers={"Retry-After": str(_RETRY_AFTER_SIN_LUGAR)},
            ) from exc
        try:
            yield
        finally:
            semaforo.release()


_actual: ContextVar[GeneracionIA | None] = ContextVar("generacion_ia_actual", default=None)


def generacion_actual() -> GeneracionIA:
    """La generación del pedido en curso. Solo dentro de un handler decorado
    con `con_generacion_ia`."""
    gen = _actual.get()
    if gen is None:
        raise RuntimeError("generacion_actual() fuera de un handler con @con_generacion_ia")
    return gen


def con_generacion_ia[**P, R](handler: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
    """Le da al handler su `GeneracionIA` y libera el turno al terminar.

    El usuario se toma del argumento `user` del handler.
    """

    @functools.wraps(handler)
    async def _envuelto(*args: P.args, **kwargs: P.kwargs) -> R:
        user = kwargs["user"]
        if not isinstance(user, User):
            raise TypeError("con_generacion_ia: el handler tiene que recibir `user: User`")
        async with GeneracionIA(user) as gen:
            marca = _actual.set(gen)
            try:
                return await handler(*args, **kwargs)
            finally:
                _actual.reset(marca)

    return _envuelto
