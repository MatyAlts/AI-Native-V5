"""Fuera de desarrollo, content-service no arranca con configuración insegura."""

from __future__ import annotations

from typing import Any

import pytest
from content_service.config import Settings
from platform_observability.arranque import ArranqueInseguroError

CLAVE = "clave-que-no-se-imprime"
COMPLETA: dict[str, Any] = {
    "environment": "production",
    "content_db_url": f"postgresql+asyncpg://c:{CLAVE}@postgres:5432/content_db",
    "s3_access_key": "propio",
    "s3_secret_key": CLAVE,
    "academic_service_url": "http://academic-service:8002",
}


@pytest.fixture(autouse=True)
def _sin_variables_del_entorno(monkeypatch: pytest.MonkeyPatch) -> None:
    for nombre in (
        "ENVIRONMENT",
        "CONTENT_DB_URL",
        "STORAGE",
        "S3_ACCESS_KEY",
        "S3_SECRET_KEY",
        "ACADEMIC_SERVICE_URL",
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
        ({"content_db_url": Settings.model_fields["content_db_url"].default}, "CONTENT_DB_URL"),
        ({"content_db_url": ""}, "CONTENT_DB_URL"),
        # Sin ella no se puede comprobar quién sube material.
        ({"academic_service_url": ""}, "ACADEMIC_SERVICE_URL"),
    ],
)
def test_nombra_la_variable_y_no_muestra_valores(cambios: dict[str, Any], variable: str) -> None:
    with pytest.raises(ArranqueInseguroError) as e:
        _settings(**cambios)
    assert variable in str(e.value)
    assert CLAVE not in str(e.value)
    assert CLAVE not in repr(e.value)


@pytest.mark.parametrize("storage", ["s3", ""])
def test_con_storage_real_no_acepta_las_claves_de_fabrica(
    monkeypatch: pytest.MonkeyPatch, storage: str
) -> None:
    monkeypatch.setenv("STORAGE", storage)
    with pytest.raises(ArranqueInseguroError) as e:
        _settings(s3_secret_key="minioadmin")
    assert "S3_SECRET_KEY" in str(e.value)
    assert "S3_ACCESS_KEY" not in str(e.value)


def test_con_storage_real_no_acepta_las_claves_de_ejemplo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("STORAGE", "s3")
    with pytest.raises(ArranqueInseguroError) as e:
        _settings(s3_secret_key="CAMBIAR")
    assert "S3_SECRET_KEY" in str(e.value)


def test_sin_storage_real_las_claves_no_importan(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STORAGE", "mock")
    _settings(s3_access_key="minioadmin", s3_secret_key="minioadmin")
