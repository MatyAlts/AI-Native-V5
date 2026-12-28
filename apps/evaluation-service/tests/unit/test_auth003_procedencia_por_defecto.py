"""Procedencia por defecto y token por servicio emisor (ANV5-AUTH-003).

Con `GATEWAY_SHARED_SECRET` cargado y fuera de desarrollo, el evaluation-service exige
la firma del gateway sin que nadie prenda `REQUIRE_GATEWAY_SIGNATURE`. Un
pedido directo de otro servicio entra con el token de ESE servicio y solo con
los roles que ese servicio puede declarar acá.
"""

from __future__ import annotations

import inspect
import time
from typing import Any

import pytest
from evaluation_service.auth.dependencies import get_current_user
from evaluation_service.config import settings
from fastapi import HTTPException
from platform_observability import sign_headers

SECRETO = "secreto-del-gateway-para-tests"
COMPARTIDO = "token-compartido-para-tests"
TOKEN_EMISOR = "token-propio-del-emisor"
TOKEN_DE_OTRO = "token-propio-de-otro-servicio"
USER_ID = "b1b1b1b1-0001-0001-0001-000000000001"
TENANT_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"

EMISOR = "tutor"
OTRO_EMISOR = "execution"
ROLES_PERMITIDOS = "estudiante"
ROLES_DE_MAS = "estudiante,correccion_ia"


@pytest.fixture
def produccion(monkeypatch: pytest.MonkeyPatch) -> None:
    """La configuración de un despliegue que no declaró `REQUIRE_GATEWAY_SIGNATURE`."""
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "require_gateway_signature", None)
    monkeypatch.setattr(settings, "gateway_shared_secret", SECRETO)
    monkeypatch.setattr(settings, "internal_service_token", COMPARTIDO)
    monkeypatch.setattr(settings, "internal_token_solo_por_servicio", False)
    monkeypatch.setattr(settings, f"internal_service_token_{EMISOR}", "")
    monkeypatch.setattr(settings, f"internal_service_token_{OTRO_EMISOR}", "")


@pytest.fixture
def tokens_por_emisor(produccion: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, f"internal_service_token_{EMISOR}", TOKEN_EMISOR)
    monkeypatch.setattr(settings, f"internal_service_token_{OTRO_EMISOR}", TOKEN_DE_OTRO)


async def _pedir(**headers: str | None) -> Any:
    """Llama a la dependency con los headers dados; el resto va ausente."""
    kwargs: dict[str, Any] = dict.fromkeys(inspect.signature(get_current_user).parameters)
    kwargs.update(
        x_user_id=USER_ID,
        x_tenant_id=TENANT_ID,
        x_user_email="x@demo-uni.edu",
        x_user_roles=ROLES_PERMITIDOS,
    )
    kwargs.update(headers)
    return await get_current_user(**kwargs)


async def _status(**headers: str | None) -> int:
    with pytest.raises(HTTPException) as exc:
        await _pedir(**headers)
    return exc.value.status_code


async def test_sin_firma_ni_token_es_401_con_la_configuracion_por_defecto(
    produccion: None,
) -> None:
    assert await _status() == 401


async def test_con_la_firma_del_gateway_entra(produccion: None) -> None:
    ts = int(time.time())
    firma = sign_headers(SECRETO, USER_ID, TENANT_ID, "docente", ts)
    await _pedir(x_user_roles="docente", x_gateway_signature=firma, x_gateway_ts=str(ts))


async def test_en_desarrollo_sigue_entrando_sin_firma(
    produccion: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "environment", "development")
    await _pedir()


async def test_require_gateway_signature_en_false_es_la_via_de_escape(
    produccion: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "require_gateway_signature", False)
    await _pedir()


async def test_el_token_compartido_sigue_valiendo(produccion: None) -> None:
    await _pedir(x_internal_service_token=COMPARTIDO)


async def test_el_token_compartido_se_rechaza_en_modo_solo_por_servicio(
    tokens_por_emisor: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "internal_token_solo_por_servicio", True)
    assert await _status(x_internal_service_token=COMPARTIDO) == 401


async def test_el_emisor_entra_con_su_token_y_sus_roles(tokens_por_emisor: None) -> None:
    await _pedir(x_internal_service_token=TOKEN_EMISOR, x_internal_service_name=EMISOR)


async def test_el_emisor_no_puede_declarar_un_rol_fuera_de_su_tabla(
    tokens_por_emisor: None,
) -> None:
    status = await _status(
        x_internal_service_token=TOKEN_EMISOR,
        x_internal_service_name=EMISOR,
        x_user_roles=ROLES_DE_MAS,
    )
    assert status == 403


async def test_el_emisor_no_puede_usar_el_token_de_otro(tokens_por_emisor: None) -> None:
    status = await _status(x_internal_service_token=TOKEN_DE_OTRO, x_internal_service_name=EMISOR)
    assert status == 401
