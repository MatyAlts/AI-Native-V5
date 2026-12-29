"""Fixtures comunes a todas las pruebas del classifier-service.

El lock por episodio (`services/lock_episodio.py`) es un advisory lock de
Postgres sobre una conexión dedicada. Las pruebas que corren sin base, o con
un engine propio que la app no conoce, no pueden abrir esa conexión: para
ellas el lock se reemplaza por uno en memoria con el mismo contrato (serializa
por episodio, espera hasta el plazo y entrega True o False). Las pruebas que
piden `app_db` (la app real contra la base de pruebas) usan el de Postgres.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

import pytest
from classifier_service.config import settings
from classifier_service.services import lock_episodio


@pytest.fixture(autouse=True)
def lock_de_episodio_en_memoria(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch):
    if "app_db" in request.fixturenames:
        yield None
        return

    locks: dict[tuple[UUID, UUID], asyncio.Lock] = {}

    @asynccontextmanager
    async def _lock(
        tenant_id: UUID, episode_id: UUID, espera_segundos: float | None = None
    ) -> AsyncIterator[bool]:
        espera = (
            settings.clasificacion_lock_espera_segundos
            if espera_segundos is None
            else espera_segundos
        )
        lock = locks.setdefault((tenant_id, episode_id), asyncio.Lock())
        try:
            await asyncio.wait_for(lock.acquire(), timeout=espera)
        except TimeoutError:
            yield False
            return
        try:
            yield True
        finally:
            lock.release()

    monkeypatch.setattr(lock_episodio, "lock_de_episodio", _lock)
    yield locks


@pytest.fixture(autouse=True)
def clasificacion_dentro_del_pedido(monkeypatch: pytest.MonkeyPatch) -> None:
    """Por defecto el POST espera el resultado: las pruebas del camino de
    clasificación miran la fila apenas responde. El modo real (segundo plano)
    lo prenden las suyas, en `integration/test_clasificacion_segundo_plano_db.py`.
    """
    monkeypatch.setattr(settings, "clasificacion_en_segundo_plano", False)
