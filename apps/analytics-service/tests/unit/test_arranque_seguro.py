"""Fuera de desarrollo, analytics-service no arranca con configuración insegura."""

from __future__ import annotations

from typing import Any

import pytest
from analytics_service.config import Settings
from platform_observability.arranque import ArranqueInseguroError

CLAVE = "clave-que-no-se-imprime"
COMPLETA: dict[str, Any] = {
    "environment": "production",
    "academic_db_url": f"postgresql+asyncpg://a:{CLAVE}@postgres:5432/academic_main",
    "ctr_store_url": f"postgresql+asyncpg://c:{CLAVE}@postgres:5432/ctr_store",
    "classifier_db_url": f"postgresql+asyncpg://k:{CLAVE}@postgres:5432/classifier_db",
    "export_worker_salt": "0123456789abcdef0123456789abcdef",
    "enforce_comision_access": True,
}


@pytest.fixture(autouse=True)
def _sin_variables_del_entorno(monkeypatch: pytest.MonkeyPatch) -> None:
    for nombre in (
        "ENVIRONMENT",
        "ACADEMIC_DB_URL",
        "CTR_STORE_URL",
        "CLASSIFIER_DB_URL",
        "EXPORT_WORKER_SALT",
        "ENFORCE_COMISION_ACCESS",
    ):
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
        ({"academic_db_url": ""}, "ACADEMIC_DB_URL"),
        ({"ctr_store_url": ""}, "CTR_STORE_URL"),
        ({"classifier_db_url": ""}, "CLASSIFIER_DB_URL"),
        ({"enforce_comision_access": False}, "ENFORCE_COMISION_ACCESS"),
        ({"export_worker_salt": ""}, "EXPORT_WORKER_SALT"),
        ({"export_worker_salt": "corta"}, "EXPORT_WORKER_SALT"),
        (
            {"export_worker_salt": "default_dev_salt_change_in_production_please"},
            "EXPORT_WORKER_SALT",
        ),
        (
            {"export_worker_salt": "dev_salt_change_in_production_min_16_chars"},
            "EXPORT_WORKER_SALT",
        ),
    ],
)
def test_nombra_la_variable_y_no_muestra_valores(cambios: dict[str, Any], variable: str) -> None:
    with pytest.raises(ArranqueInseguroError) as e:
        _settings(**cambios)
    assert variable in str(e.value)
    assert CLAVE not in str(e.value)
    assert CLAVE not in repr(e.value)


def test_el_export_usa_la_sal_de_la_configuracion(monkeypatch: pytest.MonkeyPatch) -> None:
    from analytics_service import config
    from analytics_service.services.export import get_worker_salt

    monkeypatch.setattr(config, "settings", _settings())
    assert get_worker_salt() == COMPLETA["export_worker_salt"]
