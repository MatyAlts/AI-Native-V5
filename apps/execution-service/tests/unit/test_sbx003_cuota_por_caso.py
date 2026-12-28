"""Cuota por caso, una corrida a la vez por usuario y cola acotada.

Con una unidad por pedido, treinta pedidos contra un ejercicio de diez casos
eran trescientas corridas del sandbox, y una sola cuenta podia mandarlos todos
juntos y ocupar los lugares.

- N casos consumen N unidades; un pedido que no entra no gasta nada.
- Un usuario tiene una corrida a la vez (tres la correccion con IA).
- Pasado el tope de corridas en curso del servicio, 503 sin gastar nada.
- El filtro por comision no exime al rol `docente`, que trae toda cuenta.
"""

from __future__ import annotations

from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import fakeredis.aioredis
import pytest
from execution_service.auth import User
from execution_service.config import settings
from execution_service.routes import executions as ruta
from execution_service.services import quotas
from execution_service.services.academic_client import (
    AcademicUnavailableError,
    Ejercicio,
    TestCase,
)
from execution_service.services.executor import casos_a_ejecutar
from fastapi import BackgroundTasks, HTTPException

TENANT = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
COMISION = UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")
CLERK = frozenset({"estudiante", "docente"})
CORRECCION = frozenset({"estudiante", "docente", "correccion_ia"})


def _ejercicio(casos: int, *, language: str = "java", tipo: str = "stdin_stdout") -> Ejercicio:
    return Ejercicio(
        id=uuid4(),
        language=language,
        inicial_codigo=None,
        test_cases=[
            TestCase(
                id=f"c{i}",
                name=f"caso {i}",
                type=tipo,
                code="",
                expected="x",
                is_public=i == 0,
                weight=1.0,
            )
            for i in range(casos)
        ],
    )


class _Entorno:
    def __init__(self, redis) -> None:
        self.redis = redis
        self.ejercicio = _ejercicio(1)
        self.academic_caido = False

    async def get_ejercicio(
        self, ejercicio_id: UUID, tenant_id: UUID, *, como: User | None = None
    ) -> Ejercicio:
        if self.academic_caido:
            raise AcademicUnavailableError("academic no responde")
        return self.ejercicio

    async def usados(self, user: User) -> int:
        valor = await self.redis.get(quotas._key(TENANT, user.id))
        return int(valor or 0)

    async def en_curso(self, user: User, *, correccion: bool = False) -> int:
        valor = await self.redis.get(quotas._key_turno(TENANT, user.id, correccion=correccion))
        return int(valor or 0)


@pytest.fixture
async def entorno(monkeypatch: pytest.MonkeyPatch):
    r = fakeredis.aioredis.FakeRedis(decode_responses=True)
    e = _Entorno(r)
    monkeypatch.setattr(quotas.redis, "from_url", lambda *a, **k: r)
    monkeypatch.setattr(settings, "execution_enabled", True)
    monkeypatch.setattr(settings, "execution_enabled_comisiones", "")
    monkeypatch.setattr(ruta.execution_store, "put", AsyncMock())
    monkeypatch.setattr(ruta, "AcademicClient", lambda: e)
    monkeypatch.setattr(ruta, "_en_curso", 0)
    yield e
    await r.aclose()


def _usuario(roles: frozenset[str] = CLERK) -> User:
    return User(id=uuid4(), tenant_id=TENANT, email="alguien@utn.edu.ar", roles=roles)


async def _pedir(user: User, **campos) -> tuple[int, BackgroundTasks]:
    req = ruta.ExecutionRequest(
        ejercicio_id=uuid4(), source_code="class Main {}", comision_id=COMISION, **campos
    )
    tareas = BackgroundTasks()
    try:
        await ruta.request_execution(req, tareas, user=user)
    except HTTPException as e:
        return e.status_code, tareas
    return 202, tareas


async def _terminar(tareas: BackgroundTasks, monkeypatch: pytest.MonkeyPatch) -> None:
    """Corre la tarea de fondo con la ejecucion real reemplazada."""

    async def _nada(*args, **kwargs) -> None:
        antes = kwargs.get("antes_de_publicar")
        if antes is not None:
            await antes()

    monkeypatch.setattr(ruta, "_run_and_store", _nada)
    await tareas()


# ── Cuota por caso ───────────────────────────────────────────────────


async def test_n_casos_consumen_n_unidades(entorno: _Entorno) -> None:
    entorno.ejercicio = _ejercicio(7)
    user = _usuario()

    codigo, _ = await _pedir(user)

    assert codigo == 202
    assert await entorno.usados(user) == 7


async def test_la_corrida_libre_consume_una_unidad(entorno: _Entorno) -> None:
    entorno.ejercicio = _ejercicio(7)
    user = _usuario()

    await _pedir(user, modo="libre")

    assert await entorno.usados(user) == 1


async def test_lenguaje_de_navegador_en_episodio_consume_una_unidad(
    entorno: _Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Dentro de un episodio el servidor no corre Python ni PSeInt."""
    # Aca se mide la cuota. Que el episodio sea del usuario y el ejercicio el
    # del episodio lo cubre `test_sbx003_ejercicio_del_episodio.py`.
    monkeypatch.setattr(ruta, "_comprobar_episodio", AsyncMock())
    entorno.ejercicio = _ejercicio(7, language="python")
    user = _usuario()

    await _pedir(user, episode_id=uuid4())

    assert await entorno.usados(user) == 1


async def test_ejercicio_sin_casos_consume_una_unidad(entorno: _Entorno) -> None:
    entorno.ejercicio = _ejercicio(0)
    user = _usuario()

    await _pedir(user)

    assert await entorno.usados(user) == 1


def test_en_python_solo_cuentan_los_casos_de_entrada_y_salida() -> None:
    mixto = _ejercicio(3, language="python")
    otros = _ejercicio(2, language="python", tipo="pytest_assert")
    ejercicio = Ejercicio(
        id=uuid4(),
        language="python",
        inicial_codigo=None,
        test_cases=[*mixto.test_cases, *otros.test_cases],
    )
    assert casos_a_ejecutar(ejercicio) == 3
    assert casos_a_ejecutar(_ejercicio(4, language="java", tipo="pytest_assert")) == 4
    assert casos_a_ejecutar(_ejercicio(4, language="cobol")) == 0


async def test_un_pedido_que_no_entra_no_gasta_cuota(
    entorno: _Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "execution_quota_max_per_window", 10)
    user = _usuario()

    entorno.ejercicio = _ejercicio(8)
    codigo, tareas = await _pedir(user)
    assert codigo == 202
    await _terminar(tareas, monkeypatch)

    # Quedan 2 unidades: uno de 8 no entra y no las consume.
    codigo, _ = await _pedir(user)
    assert codigo == 429
    assert await entorno.usados(user) == 8
    assert await entorno.en_curso(user) == 0

    # Uno de 2 casos todavia entra.
    entorno.ejercicio = _ejercicio(2)
    codigo, _ = await _pedir(user)
    assert codigo == 202
    assert await entorno.usados(user) == 10


# ── Una corrida a la vez por usuario ─────────────────────────────────


async def test_segunda_corrida_simultanea_da_429_y_no_gasta_cuota(
    entorno: _Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    user = _usuario()

    primera, tareas = await _pedir(user)
    segunda, _ = await _pedir(user)

    assert (primera, segunda) == (202, 429)
    assert await entorno.usados(user) == 1

    # Al terminar la primera, puede volver a ejecutar.
    await _terminar(tareas, monkeypatch)
    assert await entorno.en_curso(user) == 0
    tercera, _ = await _pedir(user)
    assert tercera == 202


async def test_otro_usuario_no_se_ve_afectado(entorno: _Entorno) -> None:
    assert (await _pedir(_usuario()))[0] == 202
    assert (await _pedir(_usuario()))[0] == 202


async def test_la_correccion_con_ia_corre_tres_a_la_vez(entorno: _Entorno) -> None:
    docente = _usuario(CORRECCION)

    codigos = [(await _pedir(docente))[0] for _ in range(4)]

    assert codigos == [202, 202, 202, 429]
    assert await entorno.en_curso(docente, correccion=True) == 3
    # El tope de la correccion es aparte del del editor.
    assert await entorno.en_curso(docente) == 0


async def test_el_turno_se_libera_antes_de_publicar_el_resultado(
    entorno: _Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Quien consulta el resultado y pide enseguida la corrida siguiente no
    puede chocar con su propio turno."""
    user = _usuario()
    _, tareas = await _pedir(user)
    visto: list[int] = []

    async def _put(*args, **kwargs) -> None:
        if kwargs.get("state") is ruta.ExecutionState.DONE:
            visto.append(await entorno.en_curso(user))

    async def _casos(**kwargs):
        return ruta.infrastructure_failure("prueba")

    monkeypatch.setattr(ruta.execution_store, "put", _put)
    monkeypatch.setattr(ruta, "run_cases", _casos)
    await tareas()

    assert visto == [0]
    assert ruta._en_curso == 0


async def test_si_academic_no_responde_se_suelta_el_turno(entorno: _Entorno) -> None:
    user = _usuario()
    entorno.academic_caido = True

    codigo, _ = await _pedir(user)

    assert codigo == 503
    assert await entorno.en_curso(user) == 0
    assert await entorno.usados(user) == 0
    assert ruta._en_curso == 0


async def test_sin_contador_de_turnos_no_se_ejecuta(
    entorno: _Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _Caido:
        def pipeline(self, transaction: bool = True):
            raise ConnectionError("redis caido")

    monkeypatch.setattr(quotas.redis, "from_url", lambda *a, **k: _Caido())

    codigo, _ = await _pedir(_usuario())

    assert codigo == 503


# ── Cola acotada ─────────────────────────────────────────────────────


async def test_cola_llena_da_503_sin_gastar_cuota_ni_turno(
    entorno: _Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "execution_max_in_flight", 2)
    assert (await _pedir(_usuario()))[0] == 202
    _, tareas = await _pedir(_usuario())

    tercero = _usuario()
    codigo, _ = await _pedir(tercero)

    assert codigo == 503
    assert await entorno.usados(tercero) == 0
    assert await entorno.en_curso(tercero) == 0

    # Cuando una termina, hay lugar de nuevo.
    await _terminar(tareas, monkeypatch)
    assert (await _pedir(tercero))[0] == 202


# ── Filtro por comision ──────────────────────────────────────────────


async def test_el_rol_docente_no_saltea_el_filtro_por_comision(
    entorno: _Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Con Clerk toda cuenta trae `docente`: eximir a ese rol era no filtrar."""
    monkeypatch.setattr(settings, "execution_enabled_comisiones", str(uuid4()))
    user = _usuario(CLERK)

    codigo, _ = await _pedir(user)

    assert codigo == 503
    assert await entorno.usados(user) == 0


async def test_una_comision_listada_ejecuta(
    entorno: _Entorno, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "execution_enabled_comisiones", str(COMISION))

    codigo, _ = await _pedir(_usuario())

    assert codigo == 202
