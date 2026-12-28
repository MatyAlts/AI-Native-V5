"""ANV5-AUTH-002: la membresía docente solo se ata con un email confiable.

`POST /api/v1/users/me/profile` vincula las asignaciones docentes cargadas por
email. Para vincular hace falta que el email venga en la firma versión 2 del
gateway y que el gateway lo haya dado por verificado. Además solo se atan
asignaciones sin dueño: una ya atada a otro usuario no cambia de manos.
"""

from __future__ import annotations

import logging
import time
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
import structlog
from academic_service.auth import User
from academic_service.auth.dependencies import (
    avisar_si_el_email_no_se_puede_comprobar,
    get_current_user,
)
from academic_service.config import settings
from academic_service.models.transversal import AuditLog
from academic_service.routes import student_profiles as ruta
from academic_service.schemas.student_profile import StudentProfileUpsert
from fastapi import HTTPException
from platform_observability import sign_headers, sign_headers_v2
from sqlalchemy.dialects import postgresql
from sqlalchemy.sql.dml import Update
from sqlalchemy.sql.selectable import Select

TENANT = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
USER_ID = "b1b1b1b1-0001-0001-0001-000000000001"
EMAIL = "docente.real@utn.edu.ar"
ROLES = "docente,estudiante"
SECRETO = "secreto-del-gateway-para-tests"
TOKEN = "token-de-servicio-para-tests"


def _user(*, confiable: bool) -> User:
    return User(
        id=UUID(USER_ID),
        tenant_id=TENANT,
        email=EMAIL,
        roles=frozenset({"estudiante", "docente"}),
        realm=str(TENANT),
        email_confiable=confiable,
    )


class _Db:
    """Sesión falsa: guarda las sentencias y devuelve ids fijos."""

    def __init__(self, vinculadas: list[UUID], ajenas: list[UUID]) -> None:
        self.sentencias: list[Any] = []
        self.agregados: list[Any] = []
        self._vinculadas = vinculadas
        self._ajenas = ajenas
        self.commit = AsyncMock()

    async def execute(self, stmt: Any, *_a: Any, **_k: Any) -> MagicMock:
        self.sentencias.append(stmt)
        res = MagicMock()
        if isinstance(stmt, Update):
            res.scalars.return_value.all.return_value = self._vinculadas
        elif isinstance(stmt, Select):
            res.scalars.return_value.all.return_value = self._ajenas
        return res

    def add(self, obj: Any) -> None:
        self.agregados.append(obj)


def _sql(stmt: Any) -> str:
    return str(
        stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})
    ).lower()


async def _llamar(
    user: User, *, vinculadas: list[UUID] | None = None, ajenas: list[UUID] | None = None
) -> _Db:
    db = _Db(vinculadas or [], ajenas or [])
    await ruta.upsert_my_profile(StudentProfileUpsert(full_name="X", email=EMAIL), user, db)  # type: ignore[arg-type]
    return db


def _vinculos(db: _Db) -> list[str]:
    return [_sql(s) for s in db.sentencias if isinstance(s, Update)]


# ── upsert_my_profile ─────────────────────────────────────────────────────


async def test_con_email_no_confiable_no_se_vincula_y_el_perfil_se_guarda() -> None:
    db = await _llamar(_user(confiable=False))
    assert _vinculos(db) == []
    assert db.agregados == []
    assert any("student_profiles" in _sql(s) for s in db.sentencias), "el perfil se guarda igual"
    db.commit.assert_awaited_once()


async def test_solo_se_atan_asignaciones_sin_duenio() -> None:
    """Una fila ya atada a otro `user_id` no entra en el UPDATE."""
    db = await _llamar(_user(confiable=True))
    vinculos = _vinculos(db)
    assert len(vinculos) == 1
    assert "usuarios_comision.user_id is null" in vinculos[0]
    assert EMAIL in vinculos[0]
    assert str(TENANT) in vinculos[0]


async def test_cada_vinculacion_queda_en_el_log_de_auditoria() -> None:
    fila_1, fila_2 = uuid4(), uuid4()
    db = await _llamar(_user(confiable=True), vinculadas=[fila_1, fila_2])
    auditorias = [a for a in db.agregados if isinstance(a, AuditLog)]
    assert [a.resource_id for a in auditorias] == [fila_1, fila_2]
    for a in auditorias:
        assert a.action == "usuario_comision.vincular_por_email"
        assert a.resource_type == "usuario_comision"
        assert a.user_id == UUID(USER_ID)
        assert a.tenant_id == TENANT
        assert a.changes == {"after": {"user_id": USER_ID}}


async def test_asignacion_ya_atada_a_otro_usuario_no_se_toca_y_se_avisa() -> None:
    ajena = uuid4()
    with structlog.testing.capture_logs() as logs:
        db = await _llamar(_user(confiable=True), ajenas=[ajena])
    assert db.agregados == [], "no se vinculó nada, no hay auditoría"
    avisos = [e for e in logs if e["event"] == "usuario_comision_email_ya_atado_a_otro_usuario"]
    assert len(avisos) == 1
    assert avisos[0]["log_level"] == "warning"
    assert avisos[0]["asignaciones"] == [str(ajena)]
    assert EMAIL not in str(avisos[0]), "el aviso no lleva el email"


# ── get_current_user: cuándo el email es confiable ────────────────────────


@pytest.fixture
def produccion(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "require_gateway_signature", False)
    monkeypatch.setattr(settings, "gateway_shared_secret", SECRETO)
    monkeypatch.setattr(settings, "internal_service_token", TOKEN)
    monkeypatch.setattr(settings, "gateway_signature_accept_legacy", True)


async def _usuario(**extra: str | None) -> User:
    headers: dict[str, str | None] = {
        "x_user_id": USER_ID,
        "x_tenant_id": str(TENANT),
        "x_user_email": EMAIL,
        "x_user_roles": ROLES,
        "x_gateway_signature": None,
        "x_gateway_ts": None,
        "x_internal_service_token": None,
        "x_gateway_signature_v2": None,
        "x_user_email_verified": None,
    }
    headers.update(extra)
    return await get_current_user(authorization=None, **headers)


def _v2(ts: int, *, email: str = EMAIL, verificado: bool = True) -> dict[str, str]:
    """Lo que manda el gateway nuevo: la firma v2 aparte y la vieja en su header."""
    return {
        "x_gateway_signature": sign_headers(SECRETO, USER_ID, str(TENANT), ROLES, ts),
        "x_gateway_signature_v2": sign_headers_v2(
            SECRETO, USER_ID, str(TENANT), ROLES, ts, email, verificado
        ),
        "x_gateway_ts": str(ts),
        "x_user_email_verified": "true" if verificado else "false",
    }


def _v1(ts: int) -> dict[str, str]:
    return {
        "x_gateway_signature": sign_headers(SECRETO, USER_ID, str(TENANT), ROLES, ts),
        "x_gateway_ts": str(ts),
    }


async def test_firma_v2_con_email_verificado_deja_el_email_confiable(produccion: None) -> None:
    user = await _usuario(**_v2(int(time.time())))
    assert user.email_confiable
    assert user.email_para_vincular == EMAIL


async def test_firma_v2_con_email_sin_verificar_no_vincula(produccion: None) -> None:
    user = await _usuario(**_v2(int(time.time()), verificado=False))
    assert not user.email_confiable
    assert user.email_para_vincular == ""
    assert user.email == EMAIL, "el email sigue disponible para mostrarlo"


async def test_firma_vieja_aceptada_pero_el_email_no_es_confiable(
    produccion: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "require_gateway_signature", True)
    user = await _usuario(**_v1(int(time.time())))
    assert str(user.id) == USER_ID, "el pedido pasa"
    assert not user.email_confiable


async def test_firma_vieja_rechazada_con_la_transicion_apagada(
    produccion: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "require_gateway_signature", True)
    monkeypatch.setattr(settings, "gateway_signature_accept_legacy", False)
    with pytest.raises(HTTPException) as exc:
        await _usuario(**_v1(int(time.time())))
    assert exc.value.status_code == 401
    user = await _usuario(**_v2(int(time.time())))
    assert user.email_confiable


async def test_v2_invalida_se_rechaza_aunque_la_vieja_sea_valida(
    produccion: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "require_gateway_signature", True)
    firma = _v2(int(time.time()))
    firma["x_gateway_signature_v2"] = "0" * 64
    with pytest.raises(HTTPException) as exc:
        await _usuario(**firma)
    assert exc.value.status_code == 401


async def test_email_cambiado_despues_de_la_firma(
    produccion: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sin exigir firma el pedido sigue, pero el email no vincula. Exigiéndola, 401."""
    firma = _v2(int(time.time()), email="alumno@gmail.com")
    user = await _usuario(**firma)
    assert not user.email_confiable
    monkeypatch.setattr(settings, "require_gateway_signature", True)
    with pytest.raises(HTTPException) as exc:
        await _usuario(**firma)
    assert exc.value.status_code == 401


async def test_token_de_servicio_o_sin_firma_no_vuelven_confiable_el_email(
    produccion: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert not (await _usuario()).email_confiable
    monkeypatch.setattr(settings, "require_gateway_signature", True)
    user = await _usuario(x_internal_service_token=TOKEN, x_user_email_verified="true")
    assert not user.email_confiable


async def test_en_desarrollo_sin_exigir_firma_el_email_vale_como_siempre(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "environment", "development")
    monkeypatch.setattr(settings, "require_gateway_signature", False)
    assert (await _usuario()).email_confiable


# ── Servicio sin secreto: no puede comprobar nada ─────────────────────────


async def test_sin_secreto_y_sin_exigir_firma_el_email_vale_como_antes(
    produccion: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Desplegar sin `GATEWAY_SHARED_SECRET` no corta las vinculaciones."""
    monkeypatch.setattr(settings, "gateway_shared_secret", "")
    assert (await _usuario()).email_confiable


async def test_con_secreto_el_email_sin_firma_v2_no_es_confiable(produccion: None) -> None:
    assert not (await _usuario()).email_confiable
    assert (await _usuario(**_v2(int(time.time())))).email_confiable


async def test_sin_secreto_pero_exigiendo_firma_no_hay_email_confiable(
    produccion: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "gateway_shared_secret", "")
    monkeypatch.setattr(settings, "require_gateway_signature", True)
    monkeypatch.setattr(settings, "internal_service_token", "token-de-servicio-para-tests")
    user = await _usuario(x_internal_service_token="token-de-servicio-para-tests")
    assert not user.email_confiable


def test_aviso_al_arrancar_solo_sin_secreto_y_fuera_de_desarrollo(
    produccion: None, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def avisos() -> int:
        caplog.clear()
        with caplog.at_level(logging.WARNING):
            avisar_si_el_email_no_se_puede_comprobar()
        return sum("GATEWAY_SHARED_SECRET" in r.getMessage() for r in caplog.records)

    assert avisos() == 0, "con secreto no avisa"
    monkeypatch.setattr(settings, "gateway_shared_secret", "")
    assert avisos() == 1
    monkeypatch.setattr(settings, "environment", "development")
    assert avisos() == 0, "en desarrollo es lo normal"
