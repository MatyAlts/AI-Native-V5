"""Fuera de desarrollo, el api-gateway no arranca aceptando identidad sin credenciales.

El gateway es el único punto de autenticación: los servicios internos confían
en los headers `X-*` que inyecta. Con `DEV_TRUST_HEADERS=true`, o sin emisor de
tokens configurado, cualquiera elige quién es. Eso sólo vale en desarrollo.
"""

from __future__ import annotations

from typing import Any

import pytest
from api_gateway.config import Settings
from platform_observability.arranque import ArranqueInseguroError

SECRETO = "secreto-que-no-se-imprime"
COMPLETA: dict[str, Any] = {
    "environment": "production",
    "jwt_issuer": "https://clerk.ejemplo.dev",
    "gateway_shared_secret": SECRETO,
    "dev_trust_headers": False,
}


@pytest.fixture(autouse=True)
def _sin_variables_del_entorno(monkeypatch: pytest.MonkeyPatch) -> None:
    for nombre in ("ENVIRONMENT", "JWT_ISSUER", "GATEWAY_SHARED_SECRET", "DEV_TRUST_HEADERS"):
        monkeypatch.delenv(nombre, raising=False)


def _settings(**cambios: Any) -> Settings:
    return Settings(_env_file=None, **{**COMPLETA, **cambios})  # type: ignore[call-arg]


@pytest.mark.parametrize("entorno", ["production", "staging", ""])
def test_con_todo_configurado_arranca(entorno: str) -> None:
    assert _settings(environment=entorno).environment == entorno


@pytest.mark.parametrize("entorno", ["development", "dev", "test", "testing"])
def test_en_desarrollo_arranca_confiando_en_headers(entorno: str) -> None:
    Settings(_env_file=None, environment=entorno, dev_trust_headers=True)  # type: ignore[call-arg]


def test_sin_declarar_environment_se_trata_como_produccion() -> None:
    with pytest.raises(ArranqueInseguroError):
        Settings(_env_file=None)  # type: ignore[call-arg]


@pytest.mark.parametrize("entorno", ["production", "prod", "staging", "", "Producton"])
def test_no_arranca_confiando_en_headers_fuera_de_desarrollo(entorno: str) -> None:
    with pytest.raises(ArranqueInseguroError) as e:
        _settings(environment=entorno, dev_trust_headers=True)
    assert "DEV_TRUST_HEADERS" in str(e.value)


@pytest.mark.parametrize(
    ("cambios", "variable"),
    [
        ({"jwt_issuer": ""}, "JWT_ISSUER"),
        ({"gateway_shared_secret": ""}, "GATEWAY_SHARED_SECRET"),
    ],
)
def test_nombra_la_variable_que_falta(cambios: dict[str, Any], variable: str) -> None:
    with pytest.raises(ArranqueInseguroError) as e:
        _settings(**cambios)
    assert variable in str(e.value)


def test_junta_todos_los_problemas_y_no_muestra_valores() -> None:
    with pytest.raises(ArranqueInseguroError) as e:
        _settings(jwt_issuer="", dev_trust_headers=True)
    mensaje = str(e.value)
    assert "JWT_ISSUER" in mensaje
    assert "DEV_TRUST_HEADERS" in mensaje
    assert SECRETO not in mensaje
    assert SECRETO not in repr(e.value)
