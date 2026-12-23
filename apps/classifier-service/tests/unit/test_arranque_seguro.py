"""Fuera de desarrollo, classifier-service no arranca con configuración insegura."""

from __future__ import annotations

from typing import Any

import pytest
from classifier_service.config import Settings
from platform_observability.arranque import ArranqueInseguroError

CLAVE = "clave-que-no-se-imprime"
COMPLETA: dict[str, Any] = {
    "environment": "production",
    "classifier_db_url": f"postgresql+asyncpg://k:{CLAVE}@postgres:5432/classifier_db",
    "academic_db_url": f"postgresql+asyncpg://a:{CLAVE}@postgres:5432/academic_main",
}


@pytest.fixture(autouse=True)
def _sin_variables_del_entorno(monkeypatch: pytest.MonkeyPatch) -> None:
    for nombre in ("ENVIRONMENT", "CLASSIFIER_DB_URL", "ACADEMIC_DB_URL"):
        monkeypatch.delenv(nombre, raising=False)


def _settings(**cambios: Any) -> Settings:
    return Settings(_env_file=None, **{**COMPLETA, **cambios})  # type: ignore[call-arg]


@pytest.mark.parametrize("entorno", ["production", "staging", ""])
def test_con_todo_configurado_arranca(entorno: str) -> None:
    assert _settings(environment=entorno).environment == entorno


def test_en_desarrollo_arranca_con_los_defaults() -> None:
    Settings(_env_file=None, environment="development")  # type: ignore[call-arg]


@pytest.mark.parametrize("entorno", ["production", "prod", "staging", ""])
def test_los_defaults_no_arrancan_fuera_de_desarrollo(entorno: str) -> None:
    with pytest.raises(ArranqueInseguroError):
        Settings(_env_file=None, environment=entorno)  # type: ignore[call-arg]


def test_sin_declarar_environment_se_trata_como_produccion() -> None:
    with pytest.raises(ArranqueInseguroError):
        Settings(_env_file=None)  # type: ignore[call-arg]


@pytest.mark.parametrize(
    ("cambios", "variable"),
    [
        (
            {"classifier_db_url": Settings.model_fields["classifier_db_url"].default},
            "CLASSIFIER_DB_URL",
        ),
        ({"academic_db_url": ""}, "ACADEMIC_DB_URL"),
    ],
)
def test_nombra_la_variable_y_no_muestra_valores(cambios: dict[str, Any], variable: str) -> None:
    with pytest.raises(ArranqueInseguroError) as e:
        _settings(**cambios)
    assert variable in str(e.value)
    assert CLAVE not in str(e.value)
    assert CLAVE not in repr(e.value)
