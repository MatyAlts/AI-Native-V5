"""Rotar el código de invitación de una comisión.

No había forma de cambiarlo: un código difundido de más seguía sirviendo para
siempre.

- El staff de la comisión y la supervisión lo rotan; el código anterior deja
  de ser el de la comisión.
- Quien no es staff de ESA comisión recibe 403 y el código no cambia.
- Queda auditado sin los códigos.
- La respuesta trae el código nuevo.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from academic_service.auth.dependencies import User
from academic_service.models import AuditLog, Comision
from academic_service.routes import comisiones as ruta
from academic_service.services import comision_service
from academic_service.services.comision_service import ComisionService
from fastapi import HTTPException

TENANT = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
VIEJO = "VIEJO1"
ROLES_DE_PRODUCCION = frozenset({"estudiante", "docente"})


def _user(roles: frozenset[str] = ROLES_DE_PRODUCCION) -> User:
    return User(
        id=uuid4(), tenant_id=TENANT, email="alguien@utn.edu.ar", roles=roles, realm=str(TENANT)
    )


def _comision() -> Comision:
    c = Comision(id=uuid4(), tenant_id=TENANT)
    c.invite_code = VIEJO
    c.deleted_at = None
    return c


class _Sesion:
    def __init__(self, en_uso: list[str] | None = None) -> None:
        self.en_uso = set(en_uso or [])
        self.agregados: list[Any] = []
        self.add = MagicMock(side_effect=self.agregados.append)
        self.flush = AsyncMock()

    async def execute(self, stmt: Any, *a: Any, **k: Any) -> MagicMock:
        codigo = next(iter(stmt.compile().params.values()))
        r = MagicMock()
        r.scalar_one_or_none.return_value = uuid4() if codigo in self.en_uso else None
        return r


def _servicio(
    monkeypatch: pytest.MonkeyPatch, comision: Comision, *, staff_de: set[UUID], ses: _Sesion
) -> ComisionService:
    async def _comisiones(_session: Any, _user_id: UUID) -> set[UUID]:
        return staff_de

    monkeypatch.setattr(comision_service, "comisiones_del_usuario", _comisiones)
    svc = ComisionService(ses)  # type: ignore[arg-type]
    svc.repo.get_or_404 = AsyncMock(return_value=comision)  # type: ignore[method-assign]
    return svc


async def test_el_staff_de_la_comision_rota_el_codigo(monkeypatch: pytest.MonkeyPatch) -> None:
    comision = _comision()
    ses = _Sesion()
    svc = _servicio(monkeypatch, comision, staff_de={comision.id}, ses=ses)
    user = _user()

    out = await svc.rotar_invite_code(comision.id, user)

    assert out is comision
    assert comision.invite_code != VIEJO
    assert len(comision.invite_code) == 6

    auditorias = [a for a in ses.agregados if isinstance(a, AuditLog)]
    assert [a.action for a in auditorias] == ["comision.invite_code_rotated"]
    assert auditorias[0].user_id == user.id
    # Ni el código viejo ni el nuevo quedan en la auditoría.
    registrado = str(auditorias[0].changes)
    assert VIEJO not in registrado
    assert comision.invite_code not in registrado


async def test_quien_no_es_staff_de_esa_comision_recibe_403_y_no_cambia_nada(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    comision = _comision()
    ses = _Sesion()
    # Staff de OTRA comisión: el rol `docente` lo trae toda cuenta.
    svc = _servicio(monkeypatch, comision, staff_de={uuid4()}, ses=ses)

    with pytest.raises(HTTPException) as exc:
        await svc.rotar_invite_code(comision.id, _user())

    assert exc.value.status_code == 403
    assert comision.invite_code == VIEJO
    assert ses.agregados == []
    svc.repo.get_or_404.assert_not_awaited()  # type: ignore[attr-defined]


@pytest.mark.parametrize("rol", ["superadmin", "docente_admin"])
async def test_la_supervision_rota_sin_ser_staff(monkeypatch: pytest.MonkeyPatch, rol: str) -> None:
    comision = _comision()
    svc = _servicio(monkeypatch, comision, staff_de=set(), ses=_Sesion())

    await svc.rotar_invite_code(comision.id, _user(frozenset({rol})))

    assert comision.invite_code != VIEJO


async def test_un_codigo_que_ya_usa_otra_comision_se_descarta(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    comision = _comision()
    candidatos = iter(["OCUPA1", "OCUPA2", "LIBRE3"])
    monkeypatch.setattr(comision_service, "_generate_invite_code", lambda: next(candidatos))
    ses = _Sesion(en_uso=["OCUPA1", "OCUPA2"])
    svc = _servicio(monkeypatch, comision, staff_de={comision.id}, ses=ses)

    await svc.rotar_invite_code(comision.id, _user())

    assert comision.invite_code == "LIBRE3"


async def test_la_ruta_devuelve_el_codigo_nuevo(monkeypatch: pytest.MonkeyPatch) -> None:
    comision_id = uuid4()
    rotada = MagicMock()
    servicio = MagicMock()
    servicio.rotar_invite_code = AsyncMock(return_value=rotada)
    monkeypatch.setattr(ruta, "ComisionService", lambda _db: servicio)
    salida = MagicMock(id=comision_id)
    salida.model_copy = MagicMock(return_value=salida)
    monkeypatch.setattr(ruta.ComisionOut, "model_validate", lambda _obj: salida)
    user = _user()

    out = await ruta.rotate_invite_code(comision_id, user=user, db=MagicMock())

    servicio.rotar_invite_code.assert_awaited_once_with(comision_id, user)
    assert out is salida
    # No se redactó el código: la única copia posible es la del tenant, y un
    # `docente` lo conserva.
    salida.model_copy.assert_not_called()
