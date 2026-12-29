"""`build_storage` no usa las credenciales de fábrica de MinIO fuera de desarrollo."""

from __future__ import annotations

import pytest
from platform_observability.arranque import ArranqueInseguroError
from platform_ops.storage import MockStorage, S3Storage, build_storage
from structlog.testing import capture_logs


@pytest.fixture(autouse=True)
def _entorno_limpio(monkeypatch: pytest.MonkeyPatch) -> None:
    for nombre in ("ENVIRONMENT", "STORAGE", "S3_ACCESS_KEY", "S3_SECRET_KEY"):
        monkeypatch.delenv(nombre, raising=False)


def _construir() -> object:
    return build_storage("S3_BUCKET_PRUEBA", "prueba")


@pytest.mark.parametrize("entorno", [None, "", "production", "staging"])
def test_sin_claves_falla_diciendo_cuales(
    monkeypatch: pytest.MonkeyPatch, entorno: str | None
) -> None:
    if entorno is not None:
        monkeypatch.setenv("ENVIRONMENT", entorno)
    with pytest.raises(ArranqueInseguroError) as e:
        _construir()
    assert "S3_ACCESS_KEY" in str(e.value)
    assert "S3_SECRET_KEY" in str(e.value)


@pytest.mark.parametrize("valor", ["", "minioadmin", "CAMBIAR", "CHANGE_ME_MINIO_ROOT_USER"])
def test_nombra_solo_la_que_falta_y_no_muestra_valores(
    monkeypatch: pytest.MonkeyPatch, valor: str
) -> None:
    monkeypatch.setenv("S3_ACCESS_KEY", "usuario-propio")
    monkeypatch.setenv("S3_SECRET_KEY", valor)
    with pytest.raises(ArranqueInseguroError) as e:
        _construir()
    assert "S3_SECRET_KEY" in str(e.value)
    assert "S3_ACCESS_KEY" not in str(e.value)
    assert "usuario-propio" not in str(e.value)


def test_en_desarrollo_usa_la_de_fabrica_y_avisa(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "development")
    with capture_logs() as logs:
        storage = _construir()
    assert isinstance(storage, S3Storage | MockStorage)
    assert [x["log_level"] for x in logs] == ["warning"]
    assert logs[0]["variables"] == ["S3_ACCESS_KEY", "S3_SECRET_KEY"]


def test_con_claves_propias_arranca_sin_aviso(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("S3_ACCESS_KEY", "usuario-propio")
    monkeypatch.setenv("S3_SECRET_KEY", "clave-de-prueba")
    with capture_logs() as logs:
        storage = _construir()
    assert logs == []
    if isinstance(storage, S3Storage):
        assert (storage.access_key, storage.secret_key) == ("usuario-propio", "clave-de-prueba")


class _ClienteSinPermiso:
    def head_bucket(self, **_: str) -> None:
        raise RuntimeError("403 Forbidden")

    def create_bucket(self, **_: str) -> None:
        raise RuntimeError("AccessDenied")


def test_si_no_puede_crear_el_bucket_lo_dice_en_el_log(monkeypatch: pytest.MonkeyPatch) -> None:
    boto3 = pytest.importorskip("boto3")
    monkeypatch.setattr(boto3, "client", lambda *a, **k: _ClienteSinPermiso())
    storage = S3Storage("http://127.0.0.1:9000", "usuario-propio", "clave-de-prueba", "prueba")
    with capture_logs() as logs:
        storage._ensure_client()
    assert [(x["log_level"], x["event"], x["bucket"]) for x in logs] == [
        ("error", "storage_bucket_no_disponible", "prueba")
    ]
    assert "AccessDenied" in logs[0]["error"]
    assert "clave-de-prueba" not in str(logs)


def test_con_storage_mock_no_pide_claves(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STORAGE", "mock")
    assert isinstance(_construir(), MockStorage)
