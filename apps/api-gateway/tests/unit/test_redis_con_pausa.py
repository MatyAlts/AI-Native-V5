"""Un Redis que no responde no suma su espera a cada pedido."""

from __future__ import annotations

import asyncio
import logging
import time

import pytest
from api_gateway.services import redis_con_pausa
from api_gateway.services.redis_con_pausa import (
    RedisConPausa,
    RedisEnPausaError,
    crear_redis_rate_limit,
    registrar_falla,
)
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import ResponseError


class _Redis:
    def __init__(self) -> None:
        self.error: Exception | None = RedisConnectionError("caido")
        self.consultas = 0
        self.espera = 0.0

    async def incr(self, key: str, /) -> int:
        self.consultas += 1
        await asyncio.sleep(self.espera)
        if self.error is not None:
            raise self.error
        return 1

    async def expire(self, key: str, seconds: int, /) -> bool:
        return True

    async def ttl(self, key: str, /) -> int:
        return 1


@pytest.fixture
def reloj(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    ahora = [100.0]

    class _Time:
        @staticmethod
        def monotonic() -> float:
            return ahora[0]

    monkeypatch.setattr(redis_con_pausa, "time", _Time)
    return ahora


async def test_tras_un_fallo_no_se_consulta_hasta_que_vence_la_pausa(reloj: list[float]) -> None:
    base = _Redis()
    cliente = RedisConPausa(base, pausa_segundos=5)
    with pytest.raises(RedisConnectionError):
        await cliente.incr("k")
    for _ in range(10):
        with pytest.raises(RedisEnPausaError):
            await cliente.incr("k")
    assert base.consultas == 1

    base.error = None
    reloj[0] += 5
    assert await cliente.incr("k") == 1
    assert await cliente.incr("k") == 1
    assert base.consultas == 3


async def test_vencida_la_pausa_prueba_un_solo_pedido(reloj: list[float]) -> None:
    base = _Redis()
    cliente = RedisConPausa(base, pausa_segundos=5)
    with pytest.raises(RedisConnectionError):
        await cliente.incr("k")
    reloj[0] += 5
    base.espera = 0.01
    errores = await asyncio.gather(*(cliente.incr("k") for _ in range(10)), return_exceptions=True)
    assert base.consultas == 2
    assert sum(isinstance(e, RedisEnPausaError) for e in errores) == 9


async def test_un_error_que_contesta_redis_no_pausa() -> None:
    base = _Redis()
    base.error = ResponseError("WRONGTYPE")
    cliente = RedisConPausa(base, pausa_segundos=5)
    for _ in range(2):
        with pytest.raises(ResponseError):
            await cliente.incr("k")
    assert base.consultas == 2


async def test_un_redis_que_acepta_y_no_contesta_corta_rapido() -> None:
    async def mudo(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.read()
        writer.close()

    servidor = await asyncio.start_server(mudo, "127.0.0.1", 0)
    puerto = servidor.sockets[0].getsockname()[1]
    crudo = crear_redis_rate_limit(f"redis://127.0.0.1:{puerto}/0", timeout_segundos=0.1)
    cliente = RedisConPausa(crudo, pausa_segundos=30)
    inicio = time.perf_counter()
    try:
        with pytest.raises(Exception, match="(?i)time"):
            await cliente.incr("k")
        # Con los valores por defecto de redis-py son varios segundos.
        assert time.perf_counter() - inicio < 2
        with pytest.raises(RedisEnPausaError):
            await cliente.incr("k")
    finally:
        await crudo.aclose()
        servidor.close()


def test_en_pausa_no_se_registra_un_error(caplog: pytest.LogCaptureFixture) -> None:
    log = logging.getLogger("prueba")
    with caplog.at_level(logging.INFO, logger="prueba"):
        registrar_falla(log, "x_failed", RedisEnPausaError())
        assert caplog.records == []
        registrar_falla(log, "x_failed", RedisConnectionError("caido"))
    assert [r.message for r in caplog.records] == ["x_failed"]
