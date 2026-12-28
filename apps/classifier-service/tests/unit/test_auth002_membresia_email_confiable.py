"""ANV5-AUTH-002: la membresía del estudio se ata solo con un email confiable.

El primer uso ata la membresía (localizada por email) al `user_id` del caller.
Para eso el email tiene que venir en la firma versión 2 del gateway y estar
verificado. Una membresía ya atada no depende del email, y una atada a otro
usuario no cambia de manos.
"""

from __future__ import annotations

import logging
import time
from typing import Any
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest
from classifier_service.auth import (
    User,
    avisar_si_el_email_no_se_puede_comprobar,
    get_current_user,
)
from classifier_service.config import settings
from classifier_service.routes import estudio
from platform_observability import sign_headers, sign_headers_v2
from sqlalchemy.dialects import postgresql

TENANT = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
USER_ID = "b1b1b1b1-0001-0001-0001-000000000001"
EMAIL = "codificadora@utn.edu.ar"
ROLES = "docente,estudiante"
SECRETO = "secreto-del-gateway-para-tests"


def _user(*, confiable: bool) -> User:
    return User(
        id=UUID(USER_ID),
        tenant_id=UUID(TENANT),
        email=EMAIL,
        roles=frozenset({"docente", "estudiante"}),
        realm=TENANT,
        email_confiable=confiable,
    )


class _Membresia:
    def __init__(self, user_id: UUID | None) -> None:
        self.id = uuid4()
        self.user_id = user_id


class _Sesion:
    """Sesión falsa: el UPDATE condicional ata si la membresía no tenía dueño."""

    def __init__(self, membresia: _Membresia) -> None:
        self.membresia = membresia
        self.sentencias: list[str] = []

    async def execute(self, stmt: Any) -> MagicMock:
        self.sentencias.append(
            str(stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
        )
        res = MagicMock()
        res.scalar_one_or_none.return_value = None
        if self.membresia.user_id is None:
            self.membresia.user_id = UUID(USER_ID)
            res.scalar_one_or_none.return_value = self.membresia.id
        return res

    async def refresh(self, _obj: Any) -> None:
        return None


async def _atar(membresia: _Membresia, user: User) -> tuple[bool, _Sesion]:
    sesion = _Sesion(membresia)
    ok = await estudio._atar_o_verificar(sesion, membresia, user)  # type: ignore[arg-type]
    return ok, sesion


async def test_primer_uso_con_email_no_confiable_no_ata(caplog: pytest.LogCaptureFixture) -> None:
    membresia = _Membresia(None)
    with caplog.at_level(logging.WARNING):
        ok, sesion = await _atar(membresia, _user(confiable=False))
    assert ok is False
    assert membresia.user_id is None
    assert sesion.sentencias == [], "no se escribió nada"
    assert any(r.message == "estudio_membresia_no_atada_email_no_confiable" for r in caplog.records)
    assert EMAIL not in caplog.text


async def test_primer_uso_con_email_confiable_ata_y_lo_registra(
    caplog: pytest.LogCaptureFixture,
) -> None:
    membresia = _Membresia(None)
    with caplog.at_level(logging.INFO):
        ok, sesion = await _atar(membresia, _user(confiable=True))
    assert ok is True
    assert membresia.user_id == UUID(USER_ID)
    assert len(sesion.sentencias) == 1
    assert "user_id IS NULL" in sesion.sentencias[0]
    registros = [r for r in caplog.records if r.message == "estudio_membresia_atada"]
    assert len(registros) == 1
    assert registros[0].membresia_id == str(membresia.id)  # type: ignore[attr-defined]
    assert registros[0].user_id == USER_ID  # type: ignore[attr-defined]


async def test_membresia_atada_a_otro_usuario_no_se_reata(
    caplog: pytest.LogCaptureFixture,
) -> None:
    otro = uuid4()
    membresia = _Membresia(otro)
    with caplog.at_level(logging.WARNING):
        ok, sesion = await _atar(membresia, _user(confiable=True))
    assert ok is False
    assert membresia.user_id == otro
    assert sesion.sentencias == []
    assert any(r.message == "estudio_membresia_user_id_distinto" for r in caplog.records)


async def test_membresia_ya_atada_al_caller_no_depende_del_email() -> None:
    membresia = _Membresia(UUID(USER_ID))
    ok, sesion = await _atar(membresia, _user(confiable=False))
    assert ok is True
    assert sesion.sentencias == []


# ── get_current_user: cuándo el email es confiable ────────────────────────


@pytest.fixture
def produccion(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "require_gateway_signature", False)
    monkeypatch.setattr(settings, "gateway_shared_secret", SECRETO)


async def _usuario(**extra: str | None) -> User:
    headers: dict[str, str | None] = {
        "x_tenant_id": TENANT,
        "x_user_id": USER_ID,
        "x_user_email": EMAIL,
        "x_user_roles": ROLES,
        "x_gateway_signature": None,
        "x_gateway_ts": None,
        "x_gateway_signature_v2": None,
        "x_user_email_verified": None,
    }
    headers.update(extra)
    return await get_current_user(**headers)


def _v2(ts: int, *, email: str = EMAIL, verificado: bool = True) -> dict[str, str]:
    """Lo que manda el gateway nuevo: la firma v2 aparte y la vieja en su header."""
    return {
        "x_gateway_signature": sign_headers(SECRETO, USER_ID, TENANT, ROLES, ts),
        "x_gateway_signature_v2": sign_headers_v2(
            SECRETO, USER_ID, TENANT, ROLES, ts, email, verificado
        ),
        "x_gateway_ts": str(ts),
        "x_user_email_verified": "true" if verificado else "false",
    }


async def test_firma_v2_verificada_deja_el_email_confiable(produccion: None) -> None:
    assert (await _usuario(**_v2(int(time.time())))).email_confiable


async def test_email_no_cubierto_o_no_verificado_no_es_confiable(produccion: None) -> None:
    ts = int(time.time())
    sin_firma = await _usuario()
    vieja = await _usuario(
        x_gateway_signature=sign_headers(SECRETO, USER_ID, TENANT, ROLES, ts),
        x_gateway_ts=str(ts),
    )
    sin_verificar = await _usuario(**_v2(ts, verificado=False))
    cambiado = await _usuario(**_v2(ts, email="otra@gmail.com"))
    declarado = await _usuario(x_user_email_verified="true")
    for user in (sin_firma, vieja, sin_verificar, cambiado, declarado):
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
    assert not (await _usuario()).email_confiable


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
