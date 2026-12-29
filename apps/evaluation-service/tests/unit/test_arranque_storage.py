"""evaluation-service no arranca sin credenciales propias de MinIO."""

from __future__ import annotations

import pytest
from evaluation_service.config import settings
from evaluation_service.main import app
from evaluation_service.services import correccion_pdf
from fastapi.testclient import TestClient
from platform_observability.arranque import ArranqueInseguroError


@pytest.fixture(autouse=True)
def _entorno_limpio(monkeypatch: pytest.MonkeyPatch) -> None:
    for nombre in ("ENVIRONMENT", "STORAGE", "S3_ACCESS_KEY", "S3_SECRET_KEY"):
        monkeypatch.delenv(nombre, raising=False)
    monkeypatch.setattr(correccion_pdf, "_storage", None, raising=False)
    # Como en un despliegue sin ENVIRONMENT: el default no cuenta como declarado.
    declaradas = settings.model_fields_set - {"environment"}
    monkeypatch.setattr(settings, "__pydantic_fields_set__", declaradas)


def _arrancar() -> None:
    with TestClient(app):
        pass


def test_sin_claves_no_arranca_y_las_nombra() -> None:
    with pytest.raises(ArranqueInseguroError) as e:
        _arrancar()
    assert "S3_ACCESS_KEY" in str(e.value)
    assert "S3_SECRET_KEY" in str(e.value)


def test_con_claves_propias_arranca(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("S3_ACCESS_KEY", "usuario-propio")
    monkeypatch.setenv("S3_SECRET_KEY", "clave-de-prueba")
    _arrancar()


def test_con_el_motor_nativo_arranca_sin_claves(monkeypatch: pytest.MonkeyPatch) -> None:
    # El storage solo guarda los PDF de Active-IA: con el motor nativo (el de
    # produccion) no se usa, y exigir sus claves al arrancar tiraba el servicio.
    monkeypatch.setattr(settings, "correccion_motor", "nativa")
    _arrancar()
