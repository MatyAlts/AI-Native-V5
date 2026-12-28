"""Una corrida con `episode_id` solo corre el ejercicio de ese episodio, y solo
para su dueño (ANV5-SBX-003).

El servicio lee el ejercicio con una cuenta de servicio que ve los casos
ocultos. Antes el `episode_id` no ataba nada: con cualquier episodio, o sin
ninguno, se podia pedir cualquier ejercicio del tenant y correrlo contra sus
casos ocultos.

- Con episodio: el episodio tiene que ser de quien pide, no estar cerrado, y el
  ejercicio pedido tiene que ser el del episodio. Lo que se rechaza no lee el
  ejercicio, no gasta cuota y no deja el turno tomado.
- Si el tutor-service no responde, 503 y no se ejecuta.
- Sin episodio: el ejercicio se lee con la identidad de quien pide (el
  academic-service decide si ve los casos ocultos). La correccion con IA sigue
  con la cuenta de servicio.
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
from execution_service.services import academic_client, quotas, tutor_client
from execution_service.services.academic_client import AcademicClient, Ejercicio, TestCase
from execution_service.services.tutor_client import (
    EpisodioAjenoError,
    EpisodioDelUsuario,
    EpisodioNoEncontradoError,
    TutorClient,
    TutorUnavailableError,
)
from fastapi import BackgroundTasks, HTTPException

TENANT = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
COMISION = UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")
TP = UUID("dddddddd-dddd-dddd-dddd-dddddddddddd")
EJERCICIO = UUID("eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee")
OTRO_EJERCICIO = UUID("ffffffff-ffff-ffff-ffff-ffffffffffff")
CLERK = frozenset({"estudiante", "docente"})


class _Entorno:
    """Tutor y academic falsos, con registro de lo que se les pidio."""

    def __init__(self, redis) -> None:
        self.redis = redis
        self.dueno: UUID = uuid4()
        self.estado = "open"
        self.ejercicio_del_episodio: UUID | None = EJERCICIO
        self.tutor_caido = False
        # Cuantas consultas responde "no existe" antes de encontrarlo (el CTR
        # todavia no guardo el `episodio_abierto`).
        self.faltan_por_aparecer = 0
        self.esperas: list[float] = []
        self.lecturas: list[tuple[UUID, User | None]] = []
        self.consultas_al_tutor = 0

    async def get_episodio(
        self, *, episode_id: UUID, user_id: UUID, tenant_id: UUID
    ) -> EpisodioDelUsuario:
        self.consultas_al_tutor += 1
        if self.tutor_caido:
            raise TutorUnavailableError("tutor no responde")
        if self.faltan_por_aparecer > 0:
            self.faltan_por_aparecer -= 1
            raise EpisodioNoEncontradoError("todavia no esta")
        if user_id != self.dueno:
            raise EpisodioAjenoError("ajeno")
        return EpisodioDelUsuario(
            estado=self.estado, tarea_practica_id=TP, ejercicio_id=self.ejercicio_del_episodio
        )

    async def get_ejercicio(
        self, ejercicio_id: UUID, tenant_id: UUID, *, como: User | None = None
    ) -> Ejercicio:
        self.lecturas.append((ejercicio_id, como))
        casos = [
            TestCase(
                id=f"c{i}",
                name=f"caso {i}",
                type="stdin_stdout",
                code="",
                expected="x",
                is_public=i == 0,
                weight=1.0,
            )
            for i in range(3)
        ]
        return Ejercicio(id=ejercicio_id, language="java", inicial_codigo=None, test_cases=casos)

    async def usados(self, user: User) -> int:
        return int(await self.redis.get(quotas._key(TENANT, user.id)) or 0)

    async def turnos(self, user: User) -> int:
        clave = quotas._key_turno(TENANT, user.id, correccion=False)
        return int(await self.redis.get(clave) or 0)


@pytest.fixture
async def entorno(monkeypatch: pytest.MonkeyPatch):
    r = fakeredis.aioredis.FakeRedis(decode_responses=True)
    e = _Entorno(r)
    monkeypatch.setattr(quotas.redis, "from_url", lambda *a, **k: r)
    monkeypatch.setattr(settings, "execution_enabled", True)
    monkeypatch.setattr(settings, "execution_enabled_comisiones", "")
    monkeypatch.setattr(ruta.execution_store, "put", AsyncMock())
    monkeypatch.setattr(ruta, "AcademicClient", lambda: e)
    monkeypatch.setattr(ruta, "TutorClient", lambda: e)
    monkeypatch.setattr(ruta, "_en_curso", 0)
    monkeypatch.setattr(settings, "execution_episodio_reintento_esperas", "0.5,1.0")

    async def _sin_dormir(segundos: float) -> None:
        e.esperas.append(segundos)

    monkeypatch.setattr(ruta, "_esperar", _sin_dormir)
    yield e
    await r.aclose()


def _usuario(user_id: UUID | None = None, roles: frozenset[str] = CLERK) -> User:
    return User(id=user_id or uuid4(), tenant_id=TENANT, email="alguien@utn.edu.ar", roles=roles)


async def _pedir(user: User, *, ejercicio_id: UUID = EJERCICIO, **campos) -> tuple[int, int]:
    """Devuelve el status y cuantas tareas de fondo quedaron encoladas."""
    req = ruta.ExecutionRequest(
        ejercicio_id=ejercicio_id, source_code="class Main {}", comision_id=COMISION, **campos
    )
    tareas = BackgroundTasks()
    try:
        await ruta.request_execution(req, tareas, user=user)
    except HTTPException as e:
        return e.status_code, len(tareas.tasks)
    return 202, len(tareas.tasks)


async def _nada_paso(entorno: _Entorno, user: User, encoladas: int) -> None:
    """No se ejecuto, no se leyo el ejercicio, no se gasto cuota ni turno."""
    assert encoladas == 0
    assert entorno.lecturas == []
    assert await entorno.usados(user) == 0
    assert await entorno.turnos(user) == 0
    assert ruta._en_curso == 0


# ── Con episodio ─────────────────────────────────────────────────────


async def test_el_ejercicio_del_episodio_propio_se_ejecuta(entorno: _Entorno) -> None:
    user = _usuario(entorno.dueno)

    codigo, encoladas = await _pedir(user, episode_id=uuid4())

    assert codigo == 202
    assert encoladas == 1
    # Con la cuenta de servicio: dentro del episodio corren los casos ocultos.
    assert entorno.lecturas == [(EJERCICIO, None)]
    assert await entorno.usados(user) == 3


async def test_un_ejercicio_que_no_es_el_del_episodio_no_se_ejecuta(entorno: _Entorno) -> None:
    user = _usuario(entorno.dueno)

    codigo, encoladas = await _pedir(user, ejercicio_id=OTRO_EJERCICIO, episode_id=uuid4())

    assert codigo == 403
    await _nada_paso(entorno, user, encoladas)


async def test_el_episodio_de_otro_usuario_no_sirve(entorno: _Entorno) -> None:
    intruso = _usuario()

    codigo, encoladas = await _pedir(intruso, episode_id=uuid4())

    assert codigo == 404
    await _nada_paso(entorno, intruso, encoladas)


async def test_un_episodio_sin_ejercicio_no_habilita_ninguno(entorno: _Entorno) -> None:
    """El episodio de una TP sin ejercicios no tiene ejercicio que correr."""
    entorno.ejercicio_del_episodio = None
    user = _usuario(entorno.dueno)

    codigo, encoladas = await _pedir(user, episode_id=uuid4())

    assert codigo == 403
    await _nada_paso(entorno, user, encoladas)


async def test_un_episodio_cerrado_no_ejecuta(entorno: _Entorno) -> None:
    entorno.estado = "closed"
    user = _usuario(entorno.dueno)

    codigo, encoladas = await _pedir(user, episode_id=uuid4())

    assert codigo == 409
    await _nada_paso(entorno, user, encoladas)


@pytest.mark.parametrize("estado", ["paused", "integrity_compromised"])
async def test_un_episodio_que_se_puede_retomar_ejecuta(entorno: _Entorno, estado: str) -> None:
    """Retomar no emite evento: el CTR sigue diciendo `paused` un rato."""
    entorno.estado = estado
    user = _usuario(entorno.dueno)

    codigo, _ = await _pedir(user, episode_id=uuid4())

    assert codigo == 202


async def test_si_el_tutor_no_responde_no_se_ejecuta(entorno: _Entorno) -> None:
    entorno.tutor_caido = True
    user = _usuario(entorno.dueno)

    codigo, encoladas = await _pedir(user, episode_id=uuid4())

    assert codigo == 503
    await _nada_paso(entorno, user, encoladas)


# ── Episodio que el CTR todavia no guardo ────────────────────────────


async def test_el_segundo_intento_encuentra_el_episodio_y_la_corrida_sigue(
    entorno: _Entorno,
) -> None:
    entorno.faltan_por_aparecer = 1
    user = _usuario(entorno.dueno)

    codigo, encoladas = await _pedir(user, episode_id=uuid4())

    assert codigo == 202
    assert encoladas == 1
    assert entorno.consultas_al_tutor == 2
    assert entorno.esperas == [0.5]
    assert await entorno.usados(user) == 3


async def test_el_tercer_intento_tambien_vale(entorno: _Entorno) -> None:
    entorno.faltan_por_aparecer = 2
    user = _usuario(entorno.dueno)

    codigo, _ = await _pedir(user, episode_id=uuid4())

    assert codigo == 202
    assert entorno.esperas == [0.5, 1.0]


async def test_despues_de_tres_intentos_es_404(entorno: _Entorno) -> None:
    entorno.faltan_por_aparecer = 99
    user = _usuario(entorno.dueno)

    codigo, encoladas = await _pedir(user, episode_id=uuid4())

    assert codigo == 404
    assert entorno.consultas_al_tutor == 3
    assert entorno.esperas == [0.5, 1.0]
    await _nada_paso(entorno, user, encoladas)


async def test_el_episodio_ajeno_y_el_tutor_caido_no_se_reintentan(entorno: _Entorno) -> None:
    codigo, _ = await _pedir(_usuario(), episode_id=uuid4())
    assert codigo == 404
    assert entorno.consultas_al_tutor == 1

    entorno.tutor_caido = True
    codigo, _ = await _pedir(_usuario(entorno.dueno), episode_id=uuid4())
    assert codigo == 503
    assert entorno.consultas_al_tutor == 2
    assert entorno.esperas == []


async def test_un_episodio_cerrado_no_se_reintenta(entorno: _Entorno) -> None:
    entorno.estado = "closed"

    codigo, _ = await _pedir(_usuario(entorno.dueno), episode_id=uuid4())

    assert codigo == 409
    assert entorno.consultas_al_tutor == 1
    assert entorno.esperas == []


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [("0.5,1.0", [0.5, 1.0]), ("", []), ("x, 2", [2.0]), ("1,1,1,1", [1.0, 1.0]), ("0,-1,60", [])],
)
def test_esperas_configuradas(monkeypatch: pytest.MonkeyPatch, valor: str, esperado) -> None:
    monkeypatch.setattr(settings, "execution_episodio_reintento_esperas", valor)

    assert settings.esperas_reintento_episodio() == esperado


async def test_el_rol_de_la_correccion_no_saltea_la_comprobacion(entorno: _Entorno) -> None:
    intruso = _usuario(roles=CLERK | {"correccion_ia"})

    codigo, encoladas = await _pedir(intruso, episode_id=uuid4())

    assert codigo == 404
    assert encoladas == 0
    assert entorno.lecturas == []


# ── Sin episodio ─────────────────────────────────────────────────────


async def test_sin_episodio_el_ejercicio_se_lee_como_quien_pide(entorno: _Entorno) -> None:
    """Sin episodio no se usa la cuenta de servicio: el academic-service decide
    si quien pide ve los casos ocultos."""
    user = _usuario()

    codigo, _ = await _pedir(user)

    assert codigo == 202
    assert entorno.lecturas == [(EJERCICIO, user)]
    assert entorno.consultas_al_tutor == 0


async def test_la_correccion_con_ia_sigue_con_la_cuenta_de_servicio(entorno: _Entorno) -> None:
    user = _usuario(roles=CLERK | {"correccion_ia"})

    codigo, _ = await _pedir(user)

    assert codigo == 202
    assert entorno.lecturas == [(EJERCICIO, None)]


# ── Clientes ─────────────────────────────────────────────────────────


def _transporte(monkeypatch: pytest.MonkeyPatch, modulo, responder) -> list[httpx.Request]:
    """Reemplaza `httpx.AsyncClient` del modulo por uno que no sale a la red."""
    vistos: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        vistos.append(request)
        return responder(request)

    real = httpx.AsyncClient

    def _cliente(**kwargs):
        return real(transport=httpx.MockTransport(_handler), **kwargs)

    monkeypatch.setattr(modulo.httpx, "AsyncClient", _cliente)
    return vistos


async def test_el_tutor_se_consulta_con_la_identidad_del_usuario(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user_id, episodio = uuid4(), uuid4()
    vistos = _transporte(
        monkeypatch,
        tutor_client,
        lambda _r: httpx.Response(
            200,
            json={
                "estado": "open",
                "tarea_practica_id": str(TP),
                "ejercicio_id": str(EJERCICIO),
            },
        ),
    )

    ep = await TutorClient("http://tutor").get_episodio(
        episode_id=episodio, user_id=user_id, tenant_id=TENANT
    )

    assert ep == EpisodioDelUsuario(estado="open", tarea_practica_id=TP, ejercicio_id=EJERCICIO)
    assert vistos[0].url.path == f"/api/v1/episodes/{episodio}"
    assert vistos[0].headers["X-User-Id"] == str(user_id)
    assert vistos[0].headers["X-User-Roles"] == "estudiante"


@pytest.mark.parametrize("status", [403, 404])
async def test_episodio_ajeno_o_inexistente(monkeypatch: pytest.MonkeyPatch, status: int) -> None:
    _transporte(monkeypatch, tutor_client, lambda _r: httpx.Response(status, json={}))

    with pytest.raises(EpisodioNoEncontradoError) as error:
        await TutorClient("http://tutor").get_episodio(
            episode_id=uuid4(), user_id=uuid4(), tenant_id=TENANT
        )

    # Solo el 403 es "ajeno": es el que la ruta no reintenta.
    assert isinstance(error.value, EpisodioAjenoError) == (status == 403)


@pytest.mark.parametrize(
    "respuesta",
    [
        httpx.Response(500, json={}),
        httpx.Response(401, json={}),
        httpx.Response(200, json={"estado": "open"}),
        httpx.Response(200, json=[]),
        httpx.Response(200, text="no es json"),
    ],
)
async def test_una_respuesta_que_no_sirve_es_tutor_caido(
    monkeypatch: pytest.MonkeyPatch, respuesta: httpx.Response
) -> None:
    _transporte(monkeypatch, tutor_client, lambda _r: respuesta)

    with pytest.raises(TutorUnavailableError):
        await TutorClient("http://tutor").get_episodio(
            episode_id=uuid4(), user_id=uuid4(), tenant_id=TENANT
        )


async def test_tutor_inalcanzable(monkeypatch: pytest.MonkeyPatch) -> None:
    def _falla(_r: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("sin red")

    _transporte(monkeypatch, tutor_client, _falla)

    with pytest.raises(TutorUnavailableError):
        await TutorClient("http://tutor").get_episodio(
            episode_id=uuid4(), user_id=uuid4(), tenant_id=TENANT
        )


async def test_academic_recibe_la_identidad_de_quien_pide_sin_roles_de_servicio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    vistos = _transporte(
        monkeypatch,
        academic_client,
        lambda r: httpx.Response(
            200, json={"id": r.url.path.rsplit("/", 1)[-1], "language": "java", "test_cases": []}
        ),
    )
    user = _usuario(
        roles=frozenset({"estudiante", "docente", "execution_service", "tutor_service"})
    )

    await AcademicClient("http://academic").get_ejercicio(EJERCICIO, TENANT, como=user)
    await AcademicClient("http://academic").get_ejercicio(EJERCICIO, TENANT)

    assert vistos[0].headers["X-User-Id"] == str(user.id)
    assert vistos[0].headers["X-User-Roles"] == "docente,estudiante"
    assert vistos[1].headers["X-User-Id"] == academic_client.EXECUTION_SERVICE_USER_ID
    assert vistos[1].headers["X-User-Roles"] == "execution_service"
