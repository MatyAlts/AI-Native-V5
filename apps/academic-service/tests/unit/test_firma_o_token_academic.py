"""Procedencia con `REQUIRE_GATEWAY_SIGNATURE` prendido: firma del gateway O token.

Las llamadas que vienen por el api-gateway traen su firma HMAC; las llamadas
directas de otros servicios no la tienen y prueban su procedencia con el token
de service-account (`X-Internal-Service-Token`). Sin ninguna de las dos, 401.
"""

from __future__ import annotations

import time

import pytest
from academic_service.auth.dependencies import get_current_user
from academic_service.config import settings
from fastapi import HTTPException
from platform_observability import sign_headers

SECRETO = "secreto-del-gateway-para-tests"
TOKEN = "token-de-servicio-para-tests"
USER_ID = "b1b1b1b1-0001-0001-0001-000000000001"
TENANT_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
ROLES = "docente"


@pytest.fixture
def flag_prendido(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "require_gateway_signature", True)
    monkeypatch.setattr(settings, "gateway_shared_secret", SECRETO)
    monkeypatch.setattr(settings, "internal_service_token", TOKEN)


async def _usuario(**extra: str | None):
    headers: dict[str, str | None] = {
        "x_user_id": USER_ID,
        "x_tenant_id": TENANT_ID,
        "x_user_email": "x@demo-uni.edu",
        "x_user_roles": ROLES,
        "x_gateway_signature": None,
        "x_gateway_ts": None,
        "x_internal_service_token": None,
    }
    headers.update(extra)
    return await get_current_user(authorization=None, **headers)


async def test_con_el_token_de_servicio_pasa_sin_firma(flag_prendido: None) -> None:
    user = await _usuario(x_internal_service_token=TOKEN)
    assert str(user.id) == USER_ID


async def test_con_la_firma_del_gateway_pasa_sin_token(flag_prendido: None) -> None:
    ts = int(time.time())
    user = await _usuario(
        x_gateway_signature=sign_headers(SECRETO, USER_ID, TENANT_ID, ROLES, ts),
        x_gateway_ts=str(ts),
    )
    assert str(user.id) == USER_ID


@pytest.mark.parametrize("token", [None, "", "otro-token"])
async def test_sin_firma_y_sin_token_valido_es_401(flag_prendido: None, token: str | None) -> None:
    with pytest.raises(HTTPException) as exc:
        await _usuario(x_internal_service_token=token)
    assert exc.value.status_code == 401


async def test_con_token_sin_configurar_no_hay_bypass(
    flag_prendido: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "internal_service_token", "")
    with pytest.raises(HTTPException) as exc:
        await _usuario(x_internal_service_token="")
    assert exc.value.status_code == 401


async def test_con_el_flag_apagado_no_exige_nada(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "require_gateway_signature", False)
    user = await _usuario()
    assert str(user.id) == USER_ID
