"""HU-120 C06: una corrida sin episodio de quien no puede leer el ejercicio.

Desde la HU-120 el academic-service responde 403 a quien no es staff vigente
de la materia del ejercicio (el alumno, un docente de otra materia). La corrida
sin episodio lee el ejercicio con la identidad de quien pide, así que ese 403
tiene que llegar como 403 y no como «servicio no disponible» (503), y no se
gasta cuota ni se encola nada.
"""

from __future__ import annotations

from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import fakeredis.aioredis
import httpx
import pytest
from execution_service.auth import User
from execution_service.config import settings
from execution_service.routes import executions as ruta
from execution_service.services import academic_client, quotas
from fastapi import BackgroundTasks, HTTPException

TENANT = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
COMISION = UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")
EJERCICIO = UUID("eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee")


@pytest.fixture
async def redis(monkeypatch: pytest.MonkeyPatch):
    r = fakeredis.aioredis.FakeRedis(decode_responses=True)
    monkeypatch.setattr(quotas.redis, "from_url", lambda *a, **k: r)
    monkeypatch.setattr(settings, "execution_enabled", True)
    monkeypatch.setattr(settings, "execution_enabled_comisiones", "")
    monkeypatch.setattr(ruta.execution_store, "put", AsyncMock())
    monkeypatch.setattr(ruta, "_en_curso", 0)
    yield r
    await r.aclose()


def _academic_responde(monkeypatch: pytest.MonkeyPatch, status: int) -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        if status == 200:
            return httpx.Response(
                200, json={"id": str(EJERCICIO), "language": "java", "test_cases": []}
            )
        return httpx.Response(status, json={"detail": "no"})

    real = httpx.AsyncClient
    monkeypatch.setattr(
        academic_client.httpx,
        "AsyncClient",
        lambda **kw: real(transport=httpx.MockTransport(_handler), **kw),
    )


async def _correr(user: User) -> tuple[int, int]:
    req = ruta.ExecutionRequest(
        ejercicio_id=EJERCICIO, source_code="class Main {}", comision_id=COMISION
    )
    tareas = BackgroundTasks()
    try:
        await ruta.request_execution(req, tareas, user=user)
    except HTTPException as e:
        return e.status_code, len(tareas.tasks)
    return 202, len(tareas.tasks)


def _usuario() -> User:
    return User(
        id=uuid4(),
        tenant_id=TENANT,
        email="alguien@utn.edu.ar",
        roles=frozenset({"estudiante", "docente"}),
    )


async def test_hu120_c06_sin_acceso_al_ejercicio_es_403_y_no_gasta(
    redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    _academic_responde(monkeypatch, 403)
    user = _usuario()

    codigo, encoladas = await _correr(user)

    assert codigo == 403
    assert encoladas == 0
    assert int(await redis.get(quotas._key(TENANT, user.id)) or 0) == 0
    assert ruta._en_curso == 0


async def test_hu120_c06_si_el_academic_se_cae_sigue_siendo_503(
    redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    _academic_responde(monkeypatch, 500)

    codigo, encoladas = await _correr(_usuario())

    assert codigo == 503
    assert encoladas == 0
