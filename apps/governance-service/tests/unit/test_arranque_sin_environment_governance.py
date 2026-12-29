"""Sin ``ENVIRONMENT`` el governance-service asume produccion."""

from __future__ import annotations

import pytest
from governance_service.config import Settings
from platform_observability.identidad_servicios import firma_exigida


@pytest.fixture(autouse=True)
def _sin_entorno_declarado(monkeypatch: pytest.MonkeyPatch) -> None:
    for nombre in ("ENVIRONMENT", "REQUIRE_GATEWAY_SIGNATURE"):
        monkeypatch.delenv(nombre, raising=False)


def test_sin_environment_asume_produccion() -> None:
    assert Settings(_env_file=None).environment == "production"


def test_sin_environment_exige_la_firma_entre_servicios() -> None:
    assert firma_exigida(Settings(_env_file=None, gateway_shared_secret="x" * 32))


def test_con_environment_development_no_exige_la_firma(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "development")
    ajustes = Settings(_env_file=None, gateway_shared_secret="x" * 32)

    assert ajustes.environment == "development"
    assert not firma_exigida(ajustes)
