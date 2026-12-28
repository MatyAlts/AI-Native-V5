"""Fixtures comunes de los tests de unidad del academic-service."""

from __future__ import annotations

import fakeredis.aioredis
import pytest
from academic_service.services import generacion_ia


@pytest.fixture(autouse=True)
def redis_de_generacion_ia(monkeypatch: pytest.MonkeyPatch):
    """La cuota de los generadores con IA falla cerrada sin Redis.

    Cada test recibe un Redis falso propio y arranca sin generaciones en curso,
    así ninguno depende de un Redis real ni del estado que dejó otro.
    """
    falso = fakeredis.aioredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(generacion_ia, "_redis", falso)
    generacion_ia._en_curso.clear()
    yield falso
    generacion_ia._en_curso.clear()
