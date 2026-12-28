"""Aceptacion HU-108 · La correccion con IA tiene su propio cupo de ejecuciones.

Piloto 08/12/2026: la correccion con IA corre las pruebas de cada ejercicio
con la identidad del docente, y gastaba la MISMA cuota que un alumno (30
ejecuciones cada 10 minutos, una por ejercicio). Con TPs de 6 a 10 ejercicios,
eso son 3 a 5 entregas cada 10 minutos: el lote se cortaba con SANDBOX_QUOTA.

No se puede separar por rol de staff: con Clerk TODA cuenta trae
`estudiante,docente` (`clerk_base_roles`), asi que un cupo grande para
"docente" se lo daria a cualquier alumno. La senal es un rol interno,
`correccion_ia`, que solo agrega el evaluation-service al pedir la corrida, y
que el api-gateway borra de cualquier pedido externo (pisa `X-User-Roles` con
los roles del token).

Cupo decidido por Juani el 08/12/2026: 150 cada 10 minutos por docente.

C01  Una corrida de correccion (`correccion_ia`) no gasta el cupo de 30: pasada
     la corrida 30, sigue ejecutando.
C02  El cupo de la correccion es de 150 por ventana: la 151 recibe 429.
C03  Los dos contadores son independientes: un docente que gasto sus 30 como
     alumno puede corregir, y corregir no le gasta los 30.
N01  Una cuenta de Clerk sin `correccion_ia` (trae `estudiante,docente`) sigue
     con 30: la 31 recibe 429.
N02  Si el contador no responde, la correccion tampoco ejecuta (503): el cupo
     nuevo falla cerrado igual que el de siempre.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from execution_service.auth import User
from execution_service.config import settings
from execution_service.routes import executions as ruta
from execution_service.services import quotas
from execution_service.services.academic_client import Ejercicio, TestCase
from fastapi import BackgroundTasks, HTTPException

TENANT = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
COMISION = UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")

CLERK = frozenset({"estudiante", "docente"})
CORRECCION = frozenset({"estudiante", "docente", "correccion_ia"})


class _Redis:
    """Contadores en memoria, uno por clave, con la forma de pipeline real."""

    def __init__(self, *, falla: bool = False) -> None:
        self.falla = falla
        self.valores: dict[str, int] = {}

    def pipeline(self, transaction: bool = True) -> _Pipe:
        return _Pipe(self)

    async def decrby(self, key: str, amount: int) -> int:
        self.valores[key] = self.valores.get(key, 0) - amount
        return self.valores[key]


class _Pipe:
    def __init__(self, store: _Redis) -> None:
        self._store = store
        self._incr: list[tuple[str, int]] = []

    async def __aenter__(self) -> _Pipe:
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    def incrby(self, key: str, amount: int) -> None:
        self._incr.append((key, amount))

    def expire(self, key: str, seconds: int, nx: bool = False) -> None:
        return None

    async def execute(self) -> list[Any]:
        if self._store.falla:
            raise ConnectionError("redis caido")
        out: list[Any] = []
        for k, n in self._incr:
            self._store.valores[k] = self._store.valores.get(k, 0) + n
            out.extend([self._store.valores[k], True])
        return out


class _Academic:
    """Ejercicio de UN caso: cada pedido consume una unidad, como cuando el
    cupo se contaba por pedido."""

    async def get_ejercicio(
        self, ejercicio_id: UUID, tenant_id: UUID, *, como: User | None = None
    ) -> Ejercicio:
        caso = TestCase(
            id="c1",
            name="caso",
            type="stdin_stdout",
            code="",
            expected="hola",
            is_public=True,
            weight=1.0,
        )
        return Ejercicio(id=ejercicio_id, language="java", inicial_codigo=None, test_cases=[caso])


@pytest.fixture
def redis_falso(monkeypatch: pytest.MonkeyPatch) -> _Redis:
    r = _Redis()
    monkeypatch.setattr(quotas.redis, "from_url", lambda *a, **k: r)
    monkeypatch.setattr(settings, "execution_enabled", True)
    monkeypatch.setattr(settings, "execution_enabled_comisiones", "")
    # Los cupos con los que se escribio esta historia (por pedido). El default
    # cambio de unidad: ahora cuenta casos ejecutados.
    monkeypatch.setattr(settings, "execution_quota_max_per_window", 30)
    monkeypatch.setattr(settings, "execution_quota_correccion_max_per_window", 150)
    monkeypatch.setattr(ruta.execution_store, "put", AsyncMock())
    monkeypatch.setattr(ruta, "AcademicClient", _Academic)
    # Aca se prueba SOLO el cupo. Las corridas no llegan a ejecutarse (nadie
    # corre las tareas de fondo), asi que el tope de corridas a la vez y la
    # cola del servicio se dejan afuera.
    monkeypatch.setattr(ruta, "tomar_turno", AsyncMock(return_value=True))
    monkeypatch.setattr(settings, "execution_max_in_flight", 10_000)
    monkeypatch.setattr(ruta, "_en_curso", 0)
    return r


def _usuario(user_id: UUID, roles: frozenset[str]) -> User:
    return User(id=user_id, tenant_id=TENANT, email="docente@utn.edu.ar", roles=roles)


async def _pedir(user: User) -> int:
    req = ruta.ExecutionRequest(
        ejercicio_id=uuid4(), source_code="print('hola')", comision_id=COMISION
    )
    try:
        await ruta.request_execution(req, BackgroundTasks(), user=user)
    except HTTPException as e:
        return e.status_code
    return 202


async def _pedir_n(user: User, n: int) -> list[int]:
    return [await _pedir(user) for _ in range(n)]


async def test_C01_la_correccion_no_gasta_el_cupo_de_30(redis_falso: _Redis) -> None:
    docente = _usuario(uuid4(), CORRECCION)
    codigos = await _pedir_n(docente, 40)
    assert codigos == [202] * 40, codigos


async def test_C02_el_cupo_de_la_correccion_es_150(redis_falso: _Redis) -> None:
    docente = _usuario(uuid4(), CORRECCION)
    codigos = await _pedir_n(docente, 151)
    assert codigos[:150] == [202] * 150, codigos.index(429) if 429 in codigos else codigos
    assert codigos[150] == 429


async def test_C03_los_dos_contadores_son_independientes(redis_falso: _Redis) -> None:
    yo = uuid4()
    como_alumno = _usuario(yo, CLERK)
    corrigiendo = _usuario(yo, CORRECCION)

    assert await _pedir_n(como_alumno, 30) == [202] * 30
    assert await _pedir(como_alumno) == 429
    # Gasto sus 30 como alumno y la correccion sigue andando.
    assert await _pedir_n(corrigiendo, 20) == [202] * 20

    otro = uuid4()
    assert await _pedir_n(_usuario(otro, CORRECCION), 50) == [202] * 50
    # Corregir no le gasto nada de los 30.
    assert await _pedir_n(_usuario(otro, CLERK), 30) == [202] * 30


async def test_N01_una_cuenta_de_clerk_sigue_con_30(redis_falso: _Redis) -> None:
    cuenta = _usuario(uuid4(), CLERK)
    codigos = await _pedir_n(cuenta, 31)
    assert codigos[:30] == [202] * 30
    assert codigos[30] == 429


async def test_N02_sin_contador_la_correccion_no_ejecuta(redis_falso: _Redis) -> None:
    redis_falso.falla = True
    assert await _pedir(_usuario(uuid4(), CORRECCION)) == 503
    assert await _pedir(_usuario(uuid4(), CLERK)) == 503
