"""El docente que prueba un TP con "Ver como alumno" abre en cualquier orden.

Pedido del 22/12/2026: el docente (HU-022) entra con su propia cuenta,
inscripto como un alumno mas, y le tocaba el mismo orden obligatorio de los
ejercicios (HU-038). Quedan libres del orden:

  - los admins (`superadmin` / `docente_admin`), y
  - los docentes ASIGNADOS a la comision (`usuarios_comision`).

Lo que NO puede pasar nunca: eximir por el rol `docente`. El api-gateway le da
`estudiante,docente` a TODO usuario logueado (`clerk_base_roles`), asi que ese
rol lo trae cualquier alumno. Y si el academic-service no responde, se aplica
el orden (falla cerrada).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import fakeredis.aioredis
import pytest
from fastapi import HTTPException
from tutor_service.services.academic_client import TareaPracticaResponse
from tutor_service.services.clients import PromptConfig, RetrievalResult
from tutor_service.services.orden_ejercicios import es_admin, es_docente_de_la_comision
from tutor_service.services.session import SessionManager
from tutor_service.services.tutor_core import TutorCore

ROLES_DE_CUALQUIER_LOGUEADO = frozenset({"estudiante", "docente"})


# ── Reglas puras ─────────────────────────────────────────────────────


def test_el_rol_docente_no_es_admin() -> None:
    assert es_admin(ROLES_DE_CUALQUIER_LOGUEADO) is False


@pytest.mark.parametrize("rol", ["superadmin", "docente_admin"])
def test_los_roles_de_admin_si(rol: str) -> None:
    assert es_admin(ROLES_DE_CUALQUIER_LOGUEADO | {rol}) is True


def test_docente_asignado_matchea_por_user_id() -> None:
    yo = uuid4()
    docentes = [{"user_id": str(uuid4())}, {"user_id": str(yo)}]
    assert es_docente_de_la_comision(yo, docentes) is True


def test_docente_sin_loguear_no_matchea_a_nadie() -> None:
    assert es_docente_de_la_comision(uuid4(), [{"user_id": None, "email": "x@utn"}]) is False


def test_sin_docentes_no_es_docente() -> None:
    assert es_docente_de_la_comision(uuid4(), []) is False


# ── Fakes ────────────────────────────────────────────────────────────


class _FakeGov:
    async def get_prompt(self, name: str, version: str) -> PromptConfig:
        return PromptConfig(name=name, version=version, content="p", hash="a" * 64)


class _FakeContent:
    async def retrieve(self, *args: Any, **kwargs: Any) -> RetrievalResult:
        return RetrievalResult(chunks=[], chunks_used_hash="d" * 64, latency_ms=1.0)


class _FakeAI:
    async def stream(self, *args: Any, **kwargs: Any) -> AsyncIterator[dict]:
        if False:
            yield {}


class _FakeAcademic:
    """TP valida; el ejercicio pedido es el 3 (el orden se valida)."""

    def __init__(self, tenant_id: UUID, comision_id: UUID, docentes: list[dict] | Exception):
        self._tenant_id = tenant_id
        self._comision_id = comision_id
        self._docentes = docentes
        self.docentes_calls = 0

    async def get_tarea_practica(self, tarea_id: UUID, tenant_id: UUID, caller_id: UUID):
        return TareaPracticaResponse(
            id=tarea_id,
            tenant_id=self._tenant_id,
            comision_id=self._comision_id,
            estado="published",
            fecha_inicio=None,
            fecha_fin=None,
            permite_pausa=True,
        )

    async def get_comision(self, *args: Any, **kwargs: Any):
        return None

    async def tiene_acceso_a_comision(self, comision_id: UUID, tenant_id: UUID, user_id: UUID):
        return True  # quien abre está inscripto en la comisión

    async def get_ejercicio_by_id(self, *args: Any, **kwargs: Any):
        return None

    async def resolve_ejercicio_orden_in_tp(self, *args: Any, **kwargs: Any) -> int:
        return 3

    async def list_docentes_comision(
        self, comision_id: UUID, tenant_id: UUID, caller_id: UUID
    ) -> list[dict]:
        self.docentes_calls += 1
        if isinstance(self._docentes, Exception):
            raise self._docentes
        return self._docentes


class _FakeCTR:
    def __init__(self) -> None:
        self.published_events: list[dict] = []

    async def publish_event(self, event: dict, tenant_id: UUID, caller_id: UUID) -> str:
        self.published_events.append(event)
        return "msg"

    async def find_open_episode(self, *args: Any, **kwargs: Any) -> None:
        return None

    async def get_episode(self, *args: Any, **kwargs: Any) -> None:
        return None


@pytest.fixture
async def redis_client():
    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    yield client
    await client.aclose()


def _escenario(redis_client, docentes: list[dict] | Exception):
    """Tutor cuyo chequeo de orden SIEMPRE rechaza: si se llama, el episodio
    no se abre. Asi el test ve si el docente se lo salteo o no."""
    tenant_id, comision_id = uuid4(), uuid4()
    academic = _FakeAcademic(tenant_id, comision_id, docentes)
    tutor = TutorCore(
        governance=_FakeGov(),
        content=_FakeContent(),
        ai_gateway=_FakeAI(),
        ctr=_FakeCTR(),
        sessions=SessionManager(redis_client),
        academic=academic,
        default_prompt_version="v1.0.0",
        default_model="m",
    )
    llamadas: list[int] = []

    async def _rechaza(**kwargs: Any) -> None:
        llamadas.append(kwargs["ejercicio_orden"])
        raise HTTPException(status_code=422, detail="Debes completar el ejercicio 1")

    tutor._validate_ejercicio_secuencialidad = _rechaza  # type: ignore[method-assign]
    return tutor, academic, tenant_id, comision_id, llamadas


async def _abrir(tutor: TutorCore, tenant_id: UUID, comision_id: UUID, user_id: UUID, roles):
    return await tutor.open_episode(
        tenant_id=tenant_id,
        comision_id=comision_id,
        student_pseudonym=user_id,
        problema_id=uuid4(),
        curso_config_hash="c" * 64,
        classifier_config_hash="b" * 64,
        ejercicio_id=uuid4(),
        caller_roles=roles,
    )


# ── Apertura del episodio ────────────────────────────────────────────


async def test_alumno_con_rol_docente_del_gateway_sigue_con_el_orden(redis_client) -> None:
    """El caso que importa: un alumno trae `docente` en los roles y NO esta en
    `usuarios_comision`. Se le exige el orden."""
    tutor, _, tenant_id, comision_id, llamadas = _escenario(
        redis_client, [{"user_id": str(uuid4())}]
    )
    with pytest.raises(HTTPException) as exc:
        await _abrir(tutor, tenant_id, comision_id, uuid4(), ROLES_DE_CUALQUIER_LOGUEADO)
    assert exc.value.status_code == 422
    assert llamadas == [3]


async def test_docente_asignado_abre_en_cualquier_orden(redis_client) -> None:
    yo = uuid4()
    tutor, _, tenant_id, comision_id, llamadas = _escenario(redis_client, [{"user_id": str(yo)}])
    episode_id = await _abrir(tutor, tenant_id, comision_id, yo, ROLES_DE_CUALQUIER_LOGUEADO)
    assert isinstance(episode_id, UUID)
    assert llamadas == []


@pytest.mark.parametrize("rol", ["superadmin", "docente_admin"])
async def test_admin_abre_en_cualquier_orden_sin_consultar_docentes(redis_client, rol) -> None:
    tutor, academic, tenant_id, comision_id, llamadas = _escenario(redis_client, [])
    await _abrir(tutor, tenant_id, comision_id, uuid4(), ROLES_DE_CUALQUIER_LOGUEADO | {rol})
    assert llamadas == []
    assert academic.docentes_calls == 0


async def test_si_academic_falla_se_aplica_el_orden(redis_client) -> None:
    """Falla cerrada: una caida del academic no libera el orden a nadie."""
    yo = uuid4()
    tutor, _, tenant_id, comision_id, llamadas = _escenario(
        redis_client, RuntimeError("academic caido")
    )
    with pytest.raises(HTTPException):
        await _abrir(tutor, tenant_id, comision_id, yo, ROLES_DE_CUALQUIER_LOGUEADO)
    assert llamadas == [3]


async def test_sin_roles_explicitos_es_alumno(redis_client) -> None:
    """Quien llame a `open_episode` sin `caller_roles` (default) no se exime."""
    tutor, _, tenant_id, comision_id, llamadas = _escenario(redis_client, [])
    with pytest.raises(HTTPException):
        await tutor.open_episode(
            tenant_id=tenant_id,
            comision_id=comision_id,
            student_pseudonym=uuid4(),
            problema_id=uuid4(),
            curso_config_hash="c" * 64,
            classifier_config_hash="b" * 64,
            ejercicio_id=uuid4(),
        )
    assert llamadas == [3]
