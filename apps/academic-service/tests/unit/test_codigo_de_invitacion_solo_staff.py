"""El codigo de invitacion de una comision lo ve su staff, no cualquier rol.

EL BUG (auditoria de seguridad 2026-12-21, ANV5-AUTHZ-004)
----------------------------------------------------------
`_redact_invite_code` decidia por rol y la lista incluia `docente`, que con
Clerk trae TODA cuenta: el codigo nunca se ocultaba. Ademas `GET /comisiones`
devolvia todas las comisiones del tenant a quien tuviera `comision:read`
(lo tienen `docente` y `estudiante`). Con el codigo, una cuenta se inscribe
sola en cualquier comision.

EL ARREGLO
----------
- El codigo se muestra solo a la supervision (`superadmin`, `docente_admin`) o
  a quien es staff de ESA comision (`usuarios_comision`).
- El listado general devuelve lista vacia a quien no es supervision, igual que
  el listado de TPs sin `comision_id`.
- Desde HU-121 (ANV5-AUTHZ-013) el detalle mismo exige membresia
  (`assert_comision_access`): quien no es staff ni alumno inscripto recibe 403
  y ni siquiera llega a la redaccion del codigo. El alumno inscripto lee la
  comision, pero sin el codigo.

Los usuarios llevan los roles que emite el gateway en produccion
(`estudiante,docente`). Son unitarios (sesion y servicio son dobles) y viven
en `tests/unit/`, que es lo que corre el CI.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from academic_service.auth.dependencies import User
from academic_service.routes import comisiones as ruta
from academic_service.schemas import ComisionUpdate
from academic_service.schemas.comision import ComisionJoinRequest
from academic_service.services.rate_limit import RateLimitResult
from fastapi import HTTPException

TENANT = uuid4()
COM_PROPIA = uuid4()
COM_AJENA = uuid4()

# Lo que el gateway inyecta HOY para CUALQUIER usuario logueado con Clerk.
ROLES_DE_PRODUCCION = frozenset({"estudiante", "docente"})


def _user(roles: frozenset[str] = ROLES_DE_PRODUCCION) -> User:
    return User(
        id=uuid4(),
        tenant_id=TENANT,
        email="alguien@utn.edu.ar",
        roles=roles,
        realm=str(TENANT),
    )


def _session(*staff_de: UUID) -> MagicMock:
    """Doble de la sesion.

    Con el servicio reemplazado, la unica consulta que llega es la de
    membresia (`comisiones_del_usuario`). `staff_de` son las comisiones que
    devuelve: vacio = el usuario no es staff de nada.
    """
    session = MagicMock()
    session.execute = AsyncMock(
        return_value=MagicMock(all=MagicMock(return_value=[(c,) for c in staff_de]))
    )
    return session


def _comision(comision_id: UUID) -> SimpleNamespace:
    return SimpleNamespace(
        id=comision_id,
        tenant_id=TENANT,
        materia_id=uuid4(),
        periodo_id=uuid4(),
        codigo="A",
        nombre="Comision A",
        cupo_maximo=50,
        horario={},
        ai_budget_monthly_usd=Decimal("100.00"),
        curso_config_hash=None,
        invite_code="ABC123",
        created_at=datetime(2026, 3, 1, tzinfo=UTC),
        deleted_at=None,
        materia=None,
    )


@pytest.fixture
def servicio(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Reemplaza `ComisionService` en la ruta."""
    svc = MagicMock()
    svc.get = AsyncMock(side_effect=_comision)
    svc.update = AsyncMock(side_effect=lambda cid, _data, _user: _comision(cid))
    svc.list = AsyncMock(return_value=[_comision(COM_PROPIA), _comision(COM_AJENA)])
    svc.list_for_user = AsyncMock(return_value=[_comision(COM_PROPIA)])
    svc.join_by_invite_code = AsyncMock(return_value=_comision(COM_AJENA))
    monkeypatch.setattr(ruta, "ComisionService", lambda _db: svc)
    return svc


async def _listar(user: User, session: MagicMock) -> Any:
    return await ruta.list_comisiones(
        limit=50, cursor=None, materia_id=None, periodo_id=None, user=user, db=session
    )


# ── Detalle ───────────────────────────────────────────────────────────


async def test_sin_membresia_el_detalle_da_403(servicio: MagicMock) -> None:
    """Antes de HU-121 devolvia la comision sin el codigo; hoy ni la devuelve."""
    with pytest.raises(HTTPException) as exc:
        await ruta.get_comision(COM_AJENA, user=_user(), db=_session())

    assert exc.value.status_code == 403
    servicio.get.assert_not_awaited()


async def test_el_alumno_inscripto_lee_la_comision_sin_el_codigo(servicio: MagicMock) -> None:
    # Consultas en orden: staff (ninguna), inscripciones (esta) y, para el
    # codigo, staff otra vez (ninguna).
    filas = [[], [(COM_AJENA,)], []]
    session = MagicMock()
    session.execute = AsyncMock(
        side_effect=[MagicMock(all=MagicMock(return_value=f)) for f in filas]
    )

    out = await ruta.get_comision(COM_AJENA, user=_user(), db=session)

    assert out.invite_code is None
    assert out.nombre == "Comision A"


async def test_el_staff_ve_el_codigo_de_su_comision(servicio: MagicMock) -> None:
    out = await ruta.get_comision(COM_PROPIA, user=_user(), db=_session(COM_PROPIA))

    assert out.invite_code == "ABC123"


async def test_ser_staff_de_una_comision_no_abre_otra(
    servicio: MagicMock,
) -> None:
    with pytest.raises(HTTPException) as exc:
        await ruta.get_comision(COM_AJENA, user=_user(), db=_session(COM_PROPIA))

    assert exc.value.status_code == 403


@pytest.mark.parametrize("rol", ["superadmin", "docente_admin"])
async def test_la_supervision_ve_el_codigo_sin_consultar_membresia(
    servicio: MagicMock, rol: str
) -> None:
    session = _session()

    out = await ruta.get_comision(COM_AJENA, user=_user(frozenset({rol})), db=session)

    assert out.invite_code == "ABC123"
    session.execute.assert_not_awaited()


@pytest.mark.parametrize("rol", ["jtp", "auxiliar"])
async def test_ningun_otro_rol_alcanza_para_leer_la_comision(servicio: MagicMock, rol: str) -> None:
    with pytest.raises(HTTPException) as exc:
        await ruta.get_comision(COM_AJENA, user=_user(frozenset({rol})), db=_session())

    assert exc.value.status_code == 403


async def test_el_tutor_lee_la_comision_sin_el_codigo(servicio: MagicMock) -> None:
    """El tutor-service la pide con `tutor_service` para leer el `tenant_id`."""
    out = await ruta.get_comision(
        COM_AJENA, user=_user(frozenset({"tutor_service"})), db=_session()
    )

    assert out.invite_code is None
    assert out.tenant_id == TENANT


# ── Listados ──────────────────────────────────────────────────────────


async def test_el_listado_general_sin_supervision_viene_vacio(servicio: MagicMock) -> None:
    out = await _listar(_user(), _session(COM_PROPIA))

    assert out.data == []
    assert out.meta.cursor_next is None
    servicio.list.assert_not_awaited()


async def test_la_supervision_lista_todas_las_comisiones_con_su_codigo(
    servicio: MagicMock,
) -> None:
    out = await _listar(_user(frozenset({"superadmin"})), _session())

    assert [c.invite_code for c in out.data] == ["ABC123", "ABC123"]


async def test_mis_comisiones_muestra_el_codigo_al_staff(servicio: MagicMock) -> None:
    """El panel docente lee el codigo de aca (`ComisionDelDocenteCard`)."""
    out = await ruta.list_my_comisiones(
        limit=50, cursor=None, user=_user(), db=_session(COM_PROPIA)
    )

    assert [c.invite_code for c in out.data] == ["ABC123"]


# ── Edicion y canje ───────────────────────────────────────────────────


async def test_la_respuesta_de_editar_no_trae_el_codigo_a_quien_no_es_staff(
    servicio: MagicMock,
) -> None:
    out = await ruta.update_comision(
        COM_AJENA, ComisionUpdate(nombre="Otro nombre"), user=_user(), db=_session()
    )

    assert out.invite_code is None


async def test_canjear_un_codigo_no_lo_devuelve_en_la_respuesta(servicio: MagicMock) -> None:
    """El alumno que se inscribe pasa a ser alumno de la comision, no staff."""
    limiter = MagicMock()
    limiter.check_actor = AsyncMock(return_value=RateLimitResult(True, 1, 10))
    limiter.code_is_exhausted = AsyncMock(return_value=RateLimitResult(True, 0, 20))

    out = await ruta.join_comision(
        ComisionJoinRequest(invite_code="ABC123"),
        request=SimpleNamespace(client=None),  # type: ignore[arg-type]
        user=_user(),
        db=_session(),
        limiter=limiter,
    )

    assert out.invite_code is None
