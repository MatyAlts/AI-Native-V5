"""Abrir un episodio es de quien está inscripto en la comisión del TP.

`open_episode` validaba el TP con la cuenta de servicio del tutor (que entra a
cualquier comisión) y no miraba a quien abría: una cuenta cualquiera podía
abrir episodios en una comisión ajena, con su material y su clave de modelo.

El rol del token no distingue a nadie: en producción toda cuenta trae
`estudiante` y `docente`. Lo decide el academic-service, que es el dueño de
`inscripciones` y de `usuarios_comision`.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import HTTPException
from tutor_service.services.academic_client import AcademicClient
from tutor_service.services.session import SessionManager
from tutor_service.services.tutor_core import TutorCore

_spec = importlib.util.spec_from_file_location(
    "validacion_tp", Path(__file__).with_name("test_open_episode_tarea_practica_validation.py")
)
assert _spec is not None and _spec.loader is not None
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)

redis_client = base.redis_client

TENANT = uuid4()
COMISION = uuid4()
TP = uuid4()
CUENTA = uuid4()

# Los roles con los que llega cualquier cuenta en producción.
ROLES_DE_PRODUCCION = frozenset({"estudiante", "docente"})


@pytest.fixture
def ctr() -> base.FakeCTRClient:
    return base.FakeCTRClient()


@pytest.fixture
def academic() -> AsyncMock:
    mock = AsyncMock()
    mock.get_tarea_practica.return_value = base._make_tp(TENANT, COMISION)
    mock.get_comision.return_value = None
    return mock


@pytest.fixture
def evaluation() -> AsyncMock:
    mock = AsyncMock()
    mock.declaracion_pendiente.return_value = None
    return mock


@pytest.fixture
def tutor(redis_client, ctr, academic, evaluation) -> TutorCore:
    return TutorCore(
        governance=base.FakeGovernanceClient(),
        content=base.FakeContentClient(),
        ai_gateway=base.FakeAIGatewayClient(),
        ctr=ctr,
        sessions=SessionManager(redis_client),
        academic=academic,
        evaluation=evaluation,
    )


async def _abrir(tutor: TutorCore, roles: frozenset[str] = ROLES_DE_PRODUCCION) -> UUID:
    return await tutor.open_episode(
        tenant_id=TENANT,
        comision_id=COMISION,
        student_pseudonym=CUENTA,
        problema_id=TP,
        curso_config_hash="c" * 64,
        classifier_config_hash="b" * 64,
        caller_roles=roles,
    )


# ── open_episode ───────────────────────────────────────────────────────


async def test_cuenta_sin_inscripcion_recibe_403_y_no_se_abre_nada(
    tutor: TutorCore, academic: AsyncMock, evaluation: AsyncMock, ctr, redis_client
) -> None:
    academic.tiene_acceso_a_comision.return_value = False

    with pytest.raises(HTTPException) as exc:
        await _abrir(tutor)

    assert exc.value.status_code == 403
    assert ctr.published_events == []
    assert await redis_client.keys("*") == []
    # A una cuenta ajena no se le llega a decir qué le falta declarar.
    evaluation.declaracion_pendiente.assert_not_awaited()


async def test_el_rol_docente_del_token_no_alcanza(tutor: TutorCore, academic: AsyncMock) -> None:
    academic.tiene_acceso_a_comision.return_value = False

    with pytest.raises(HTTPException) as exc:
        await _abrir(tutor, frozenset({"docente"}))

    assert exc.value.status_code == 403


async def test_quien_tiene_acceso_abre_y_se_pregunta_por_la_persona(
    tutor: TutorCore, academic: AsyncMock, ctr
) -> None:
    academic.tiene_acceso_a_comision.return_value = True

    await _abrir(tutor)

    academic.tiene_acceso_a_comision.assert_awaited_once_with(
        comision_id=COMISION, tenant_id=TENANT, user_id=CUENTA
    )
    assert [e["event_type"] for e in ctr.published_events] == ["episodio_abierto"]


async def test_si_el_academic_no_responde_no_se_abre(
    tutor: TutorCore, academic: AsyncMock, ctr
) -> None:
    academic.tiene_acceso_a_comision.side_effect = httpx.ConnectError("caido")

    with pytest.raises(HTTPException) as exc:
        await _abrir(tutor)

    assert exc.value.status_code == 503
    assert ctr.published_events == []


async def test_la_supervision_abre_sin_consultar(tutor: TutorCore, academic: AsyncMock) -> None:
    academic.tiene_acceso_a_comision.return_value = False

    await _abrir(tutor, frozenset({"docente_admin"}))

    academic.tiene_acceso_a_comision.assert_not_awaited()


async def test_la_validacion_del_tp_sigue_yendo_primero(
    tutor: TutorCore, academic: AsyncMock
) -> None:
    academic.get_tarea_practica.return_value = None

    with pytest.raises(HTTPException) as exc:
        await _abrir(tutor)

    assert exc.value.status_code == 404
    academic.tiene_acceso_a_comision.assert_not_awaited()


# ── El cliente ─────────────────────────────────────────────────────────


def _cliente(status: int, pedidos: list[httpx.Request]) -> AcademicClient:
    def _responder(request: httpx.Request) -> httpx.Response:
        pedidos.append(request)
        return httpx.Response(status, json={"data": []})

    cliente = AcademicClient("http://academic")
    cliente._client = httpx.AsyncClient(transport=httpx.MockTransport(_responder))
    return cliente


@pytest.mark.parametrize(("status", "esperado"), [(200, True), (403, False), (404, False)])
async def test_el_cliente_traduce_la_respuesta(status: int, esperado: bool) -> None:
    cliente = _cliente(status, [])

    assert await cliente.tiene_acceso_a_comision(COMISION, TENANT, CUENTA) is esperado


async def test_el_cliente_levanta_ante_un_error_del_servidor() -> None:
    cliente = _cliente(500, [])

    with pytest.raises(httpx.HTTPStatusError):
        await cliente.tiene_acceso_a_comision(COMISION, TENANT, CUENTA)


async def test_el_cliente_pregunta_con_la_identidad_de_la_persona() -> None:
    """Con la cuenta de servicio del tutor la respuesta sería siempre 200."""
    pedidos: list[httpx.Request] = []
    cliente = _cliente(200, pedidos)

    await cliente.tiene_acceso_a_comision(COMISION, TENANT, CUENTA)

    (pedido,) = pedidos
    assert pedido.url.path == f"/api/v1/comisiones/{COMISION}/inscripciones"
    assert pedido.headers["X-User-Id"] == str(CUENTA)
    assert pedido.headers["X-Tenant-Id"] == str(TENANT)
    assert pedido.headers["X-User-Roles"] == "estudiante"
