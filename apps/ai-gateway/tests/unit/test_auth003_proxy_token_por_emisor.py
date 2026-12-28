"""El proxy de LLM con token por servicio emisor (ANV5-AUTH-003).

`/complete`, `/stream` y `/budget` solo aceptan un token interno. Con el token
propio de un emisor cargado, ese emisor entra con el suyo y no con el de otro.
"""

from __future__ import annotations

import pytest
from ai_gateway.auth import require_service_token
from ai_gateway.config import Settings, settings
from fastapi import HTTPException
from platform_observability.arranque import ArranqueInseguroError

COMPARTIDO = "token-compartido-para-tests"
TOKEN_TUTOR = "token-propio-del-tutor"
TOKEN_CLASSIFIER = "token-propio-del-classifier"


@pytest.fixture(autouse=True)
def _produccion(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "internal_service_token", COMPARTIDO)
    monkeypatch.setattr(settings, "internal_token_solo_por_servicio", False)
    monkeypatch.setattr(settings, "internal_service_token_tutor", TOKEN_TUTOR)
    monkeypatch.setattr(settings, "internal_service_token_classifier", TOKEN_CLASSIFIER)
    monkeypatch.setattr(settings, "internal_service_token_content", "token-propio-del-content")


async def _status(token: str | None, emisor: str | None) -> int:
    with pytest.raises(HTTPException) as exc:
        await require_service_token(x_internal_service_token=token, x_internal_service_name=emisor)
    return exc.value.status_code


async def test_el_emisor_entra_con_su_token() -> None:
    await require_service_token(
        x_internal_service_token=TOKEN_TUTOR, x_internal_service_name="tutor"
    )


async def test_el_emisor_no_entra_con_el_token_de_otro() -> None:
    assert await _status(TOKEN_CLASSIFIER, "tutor") == 401


async def test_un_servicio_que_no_usa_el_proxy_no_entra_con_su_token() -> None:
    # El content-service no llama al ai-gateway.
    assert await _status("token-propio-del-content", "content") == 403


async def test_el_compartido_sigue_valiendo_y_se_apaga_con_solo_por_servicio(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await require_service_token(x_internal_service_token=COMPARTIDO, x_internal_service_name=None)
    monkeypatch.setattr(settings, "internal_token_solo_por_servicio", True)
    assert await _status(COMPARTIDO, None) == 401


async def test_sin_token_es_401() -> None:
    assert await _status(None, None) == 401


def test_arranca_sin_el_compartido_si_hay_tokens_por_servicio() -> None:
    Settings(
        _env_file=None,
        environment="production",
        internal_service_token="",
        internal_service_token_tutor=TOKEN_TUTOR,
    )


def test_no_arranca_sin_ningun_token() -> None:
    with pytest.raises(ArranqueInseguroError):
        Settings(_env_file=None, environment="production", internal_service_token="")
