"""Cuota, turno y espera de los generadores con IA.

Una cuenta que SÍ es staff de la materia podía pedir generaciones sin tope, y
cuatro pedidos suyos ocupaban el semáforo y dejaban a los demás colgados.

- Cuota por usuario, sumando ejercicios y TPs; el pedido 11 da 429.
- Un pedido que da 403 no gasta cuota.
- Una generación en curso por usuario; la segunda simultánea da 429.
- Sin contador (Redis caído) no se genera: 503.
- Sin lugar en el semáforo dentro de la espera: 503 con `Retry-After`, y la
  unidad de cuota vuelve.
- `unidad_tematica` tiene largo máximo.

Governance está caída en estos tests: quien pasa la admisión recibe su 502, y
eso alcanza para saber que llegó.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import httpx
import pytest
from academic_service.auth.dependencies import User
from academic_service.config import settings
from academic_service.routes.ejercicios import EjercicioGenerateRequest, generate_ejercicio
from academic_service.routes.tareas_practicas import TPGenerateRequest, generate_tarea_practica
from academic_service.services import ai_clients, comision_service, generacion_ia
from academic_service.services.generacion_ia import GeneracionIA
from fastapi import HTTPException
from pydantic import ValidationError

TENANT = uuid4()
MATERIA = uuid4()
ROLES_DE_PRODUCCION = frozenset({"estudiante", "docente"})


def _user() -> User:
    return User(
        id=uuid4(),
        tenant_id=TENANT,
        email="docente@utn.edu.ar",
        roles=ROLES_DE_PRODUCCION,
        realm=str(TENANT),
    )


@pytest.fixture(autouse=True)
def db() -> Any:
    sesion = MagicMock()
    fila = MagicMock(id=MATERIA, consigna="consigna")
    sesion.execute = AsyncMock(
        return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=fila))
    )

    @asynccontextmanager
    async def _tenant_session(_tenant_id: UUID) -> Any:
        yield sesion

    with patch("academic_service.db.tenant_session", _tenant_session):
        yield sesion


@pytest.fixture
def governance() -> Any:
    cliente = MagicMock()
    cliente.get_prompt = AsyncMock(side_effect=httpx.ConnectError("refused"))
    with patch("academic_service.services.ai_clients.GovernanceClient", return_value=cliente):
        yield cliente


@pytest.fixture
def staff(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _materias(_session: Any, _user_id: UUID) -> set[UUID]:
        return {MATERIA}

    async def _comisiones(_session: Any, _user_id: UUID) -> set[UUID]:
        return set()

    monkeypatch.setattr(comision_service, "materias_del_usuario", _materias)
    monkeypatch.setattr(comision_service, "comisiones_del_usuario", _comisiones)


def _ejercicio(**cambios: Any) -> EjercicioGenerateRequest:
    datos: dict[str, Any] = {
        "materia_id": MATERIA,
        "descripcion_nl": "Ejercicio de listas en Python para principiantes.",
        "unidad_tematica": "Estructuras de datos",
    }
    datos.update(cambios)
    return EjercicioGenerateRequest(**datos)


def _tp() -> TPGenerateRequest:
    return TPGenerateRequest(
        materia_id=MATERIA, descripcion_nl="Crear un TP de listas en Python para principiantes."
    )


async def _codigo_ejercicio(user: User) -> int:
    with pytest.raises(HTTPException) as exc:
        await generate_ejercicio(req=_ejercicio(), user=user)
    return exc.value.status_code


async def _codigo_tp(user: User) -> int:
    with pytest.raises(HTTPException) as exc:
        await generate_tarea_practica(req=_tp(), user=user)
    return exc.value.status_code


async def _usadas(redis: Any, user: User) -> int:
    return int(await redis.get(generacion_ia._key(user.tenant_id, user.id)) or 0)


# ── Cuota por usuario ────────────────────────────────────────────────


async def test_el_pedido_once_da_429_con_retry_after(
    staff: None, governance: Any, redis_de_generacion_ia: Any
) -> None:
    user = _user()
    # Ejercicios y TPs gastan la MISMA cuota.
    for i in range(settings.ai_generation_quota_max):
        codigo = await (_codigo_ejercicio(user) if i % 2 else _codigo_tp(user))
        assert codigo == 502, i

    with pytest.raises(HTTPException) as exc:
        await generate_ejercicio(req=_ejercicio(), user=user)

    assert exc.value.status_code == 429
    assert int(exc.value.headers["Retry-After"]) > 0
    assert governance.get_prompt.await_count == settings.ai_generation_quota_max
    # El rechazado no movió el contador.
    assert await _usadas(redis_de_generacion_ia, user) == settings.ai_generation_quota_max


async def test_la_cuota_es_por_usuario(staff: None, governance: Any) -> None:
    gastador = _user()
    for _ in range(settings.ai_generation_quota_max):
        await _codigo_ejercicio(gastador)
    assert await _codigo_ejercicio(gastador) == 429

    assert await _codigo_ejercicio(_user()) == 502


async def test_un_pedido_sin_membresia_no_gasta_cuota(
    monkeypatch: pytest.MonkeyPatch, governance: Any, redis_de_generacion_ia: Any
) -> None:
    async def _ninguna(_session: Any, _user_id: UUID) -> set[UUID]:
        return set()

    monkeypatch.setattr(comision_service, "materias_del_usuario", _ninguna)
    monkeypatch.setattr(comision_service, "comisiones_del_usuario", _ninguna)
    user = _user()

    assert await _codigo_ejercicio(user) == 403
    assert await _codigo_tp(user) == 403

    assert await _usadas(redis_de_generacion_ia, user) == 0
    assert generacion_ia._en_curso == set()


async def test_sin_contador_no_se_genera(
    staff: None, governance: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _Caido:
        def pipeline(self, transaction: bool = True) -> Any:
            raise ConnectionError("redis caido")

    monkeypatch.setattr(generacion_ia, "_redis", _Caido())

    assert await _codigo_ejercicio(_user()) == 503
    assert await _codigo_tp(_user()) == 503
    governance.get_prompt.assert_not_awaited()
    assert generacion_ia._en_curso == set()


# ── Una generación en curso por usuario ──────────────────────────────


async def test_la_segunda_generacion_simultanea_da_429_y_no_gasta_cuota(
    staff: None, redis_de_generacion_ia: Any
) -> None:
    user = _user()
    en_governance = asyncio.Event()
    seguir = asyncio.Event()

    async def _lenta(*_a: Any, **_k: Any) -> Any:
        en_governance.set()
        await seguir.wait()
        raise httpx.ConnectError("refused")

    cliente = MagicMock()
    cliente.get_prompt = _lenta
    with patch("academic_service.services.ai_clients.GovernanceClient", return_value=cliente):
        primera = asyncio.create_task(generate_ejercicio(req=_ejercicio(), user=user))
        await en_governance.wait()

        # La segunda del mismo usuario, por el otro generador.
        with pytest.raises(HTTPException) as exc:
            await generate_tarea_practica(req=_tp(), user=user)
        assert exc.value.status_code == 429
        assert await _usadas(redis_de_generacion_ia, user) == 1

        seguir.set()
        with pytest.raises(HTTPException) as fin:
            await primera
        assert fin.value.status_code == 502

    # Terminada la primera, el turno quedó libre.
    assert generacion_ia._en_curso == set()


async def test_el_turno_se_libera_aunque_la_generacion_falle(staff: None, governance: Any) -> None:
    user = _user()
    assert await _codigo_ejercicio(user) == 502
    assert await _codigo_ejercicio(user) == 502


# ── Espera acotada del semáforo ──────────────────────────────────────


@pytest.fixture
def semaforo_ocupado(monkeypatch: pytest.MonkeyPatch) -> asyncio.Semaphore:
    semaforo = asyncio.Semaphore(0)
    monkeypatch.setattr(ai_clients, "_generation_semaphore", semaforo)
    monkeypatch.setattr(settings, "ai_generation_semaphore_wait_seconds", 0.05)
    return semaforo


async def test_sin_lugar_da_503_con_retry_after_y_devuelve_la_cuota(
    semaforo_ocupado: asyncio.Semaphore, redis_de_generacion_ia: Any
) -> None:
    user = _user()
    async with GeneracionIA(user) as gen:
        await gen.admitir()
        assert await _usadas(redis_de_generacion_ia, user) == 1

        with pytest.raises(HTTPException) as exc:
            async with gen.lugar():
                pytest.fail("no había lugar")

    assert exc.value.status_code == 503
    assert exc.value.headers["Retry-After"] == "30"
    assert await _usadas(redis_de_generacion_ia, user) == 0
    assert generacion_ia._en_curso == set()


async def test_con_lugar_se_toma_y_se_devuelve(monkeypatch: pytest.MonkeyPatch) -> None:
    semaforo = asyncio.Semaphore(1)
    monkeypatch.setattr(ai_clients, "_generation_semaphore", semaforo)

    async with GeneracionIA(_user()) as gen:
        await gen.admitir()
        async with gen.lugar():
            assert semaforo.locked()

    assert not semaforo.locked()


# ── Largo de unidad_tematica ─────────────────────────────────────────


def test_unidad_tematica_tiene_largo_maximo() -> None:
    _ejercicio(unidad_tematica="x" * 30)
    with pytest.raises(ValidationError):
        _ejercicio(unidad_tematica="x" * 31)
