"""Turno y tope de generaciones con IA cuando el servicio corre en varios procesos."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest
from academic_service.auth.dependencies import User
from academic_service.config import settings
from academic_service.services import ai_clients, generacion_ia
from academic_service.services.generacion_ia import GeneracionIA
from fastapi import HTTPException


def _user() -> User:
    tenant = uuid4()
    return User(
        id=uuid4(),
        tenant_id=tenant,
        email="docente@utn.edu.ar",
        roles=frozenset({"docente"}),
        realm=str(tenant),
    )


@pytest.mark.parametrize(("procesos", "lugares"), [(1, 4), (2, 2), (4, 1), (8, 1)])
def test_el_tope_se_reparte_entre_procesos(
    monkeypatch: pytest.MonkeyPatch, procesos: int, lugares: int
) -> None:
    monkeypatch.setattr(ai_clients, "_generation_semaphore", None)
    monkeypatch.setattr(settings, "ai_generation_max_concurrency", 4)
    monkeypatch.setattr(settings, "web_concurrency", procesos)

    assert ai_clients.get_generation_semaphore()._value == lugares


async def test_una_generacion_por_usuario_entre_procesos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "web_concurrency", 2)
    user = _user()

    async with GeneracionIA(user) as primera:
        await primera.admitir()
        # Otro proceso no ve el registro en memoria de este.
        generacion_ia._en_curso.clear()
        async with GeneracionIA(user) as segunda:
            with pytest.raises(HTTPException) as err:
                await segunda.admitir()
        assert err.value.status_code == 429
        # El rechazo no suelta el turno de la primera.
        generacion_ia._en_curso.clear()
        async with GeneracionIA(user) as tercera:
            with pytest.raises(HTTPException):
                await tercera.admitir()

    async with GeneracionIA(user) as cuarta:
        await cuarta.admitir()


async def test_con_un_proceso_no_se_anota_el_turno_en_redis(
    redis_de_generacion_ia: Any,
) -> None:
    async with GeneracionIA(_user()) as generacion:
        await generacion.admitir()
        assert await redis_de_generacion_ia.keys("*:turno") == []
