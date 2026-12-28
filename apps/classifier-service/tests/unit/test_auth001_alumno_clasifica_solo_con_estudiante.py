"""ANV5-AUTH-001: el alumno clasifica su episodio trayendo solo `estudiante`.

Quien pide `POST /classify_episode/{id}` al cerrar un episodio es el alumno,
desde su navegador. Hasta ahora pasaba el control de rol porque toda cuenta de
Clerk traía `docente`. Con `DOCENTE_POR_MEMBRESIA` un alumno trae solo
`estudiante`: sin ese rol en `CLASSIFY_ROLES` recibía 403 antes de llegar al
handler, el episodio no se anotaba como pendiente y quedaba sin clasificar.

El rol no decide de quién es el episodio. Lo decide el ctr-service cuando se le
pide la traza con la identidad del usuario: por eso un alumno ajeno sigue
recibiendo el 403 del CTR.
"""

from __future__ import annotations

import contextlib
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import httpx
import pytest
from classifier_service.auth import CLASSIFY_ROLES
from classifier_service.config import settings
from classifier_service.main import app
from classifier_service.models import Classification
from classifier_service.services.pipeline import compute_classifier_config_hash
from classifier_service.services.tree import DEFAULT_REFERENCE_PROFILE
from httpx import ASGITransport, AsyncClient

TENANT = UUID("00000000-0000-0000-0000-000000000001")
SOLO_ESTUDIANTE = "estudiante"


def _headers(uid: UUID) -> dict[str, str]:
    return {
        "X-User-Id": str(uid),
        "X-Tenant-Id": str(TENANT),
        "X-User-Email": "x@utn.test",
        "X-User-Roles": SOLO_ESTUDIANTE,
    }


def _sesion(episode_id: UUID) -> Any:
    existente = Classification(
        id=9,
        tenant_id=TENANT,
        episode_id=episode_id,
        comision_id=uuid4(),
        classifier_config_hash=compute_classifier_config_hash(DEFAULT_REFERENCE_PROFILE),
        appropriation="apropiacion_superficial",
        appropriation_reason="x",
        features={},
        is_current=True,
    )
    session = MagicMock()
    session.commit = AsyncMock()
    session.rollback = AsyncMock()

    async def _execute(*_a: Any, **_k: Any) -> Any:
        res = MagicMock()
        res.scalar_one_or_none = MagicMock(return_value=existente)
        return res

    session.execute = _execute
    return session


@contextlib.asynccontextmanager
async def _ts(session: Any, _tenant: UUID) -> Any:
    yield session


@pytest.fixture(autouse=True)
def _prod(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "enforce_comision_access", True)


async def _post(ctr: AsyncMock, uid: UUID) -> httpx.Response:
    ep = uuid4()
    session = _sesion(ep)
    with (
        patch("classifier_service.routes.classify_ep.tenant_session", lambda t: _ts(session, t)),
        patch("classifier_service.routes.classify_ep._fetch_episode_from_ctr", ctr),
    ):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            return await c.post(f"/api/v1/classify_episode/{ep}", headers=_headers(uid))


def test_estudiante_esta_en_los_roles_que_clasifican() -> None:
    assert "estudiante" in CLASSIFY_ROLES


async def test_el_duenio_con_solo_estudiante_pasa_el_control_de_rol() -> None:
    duenio = uuid4()
    ctr = AsyncMock(return_value={"student_pseudonym": str(duenio), "events": []})
    r = await _post(ctr, duenio)
    assert r.status_code == 200, r.text
    # Se le preguntó al CTR con la identidad del alumno: ahí está el control.
    ctr.assert_awaited_once()
    usuario = ctr.await_args.args[1]
    assert usuario.id == duenio
    assert usuario.roles == {"estudiante"}


async def test_un_alumno_ajeno_sigue_sin_poder_el_ctr_decide() -> None:
    req = httpx.Request("GET", "http://ctr/api/v1/episodes/x")
    ctr = AsyncMock(
        side_effect=httpx.HTTPStatusError(
            "x", request=req, response=httpx.Response(403, request=req)
        )
    )
    r = await _post(ctr, uuid4())
    assert r.status_code == 403
    assert "appropriation" not in r.text
