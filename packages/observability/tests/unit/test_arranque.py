"""Validación de arranque: qué cuenta como desarrollo y qué dice el error."""

from __future__ import annotations

import pytest
from platform_observability.arranque import (
    ArranqueInseguroError,
    es_desarrollo,
    exigir_configuracion,
)


@pytest.mark.parametrize("valor", ["development", "dev", "test", "testing", " Development "])
def test_desarrollo_es_una_lista_cerrada(valor: str) -> None:
    assert es_desarrollo(valor)


@pytest.mark.parametrize("valor", ["", " ", "production", "prod", "staging", "develop", "local"])
def test_todo_lo_demas_se_trata_como_produccion(valor: str) -> None:
    assert not es_desarrollo(valor)


def test_en_desarrollo_no_exige_nada() -> None:
    exigir_configuracion("x-service", "development", ["ALGO: falta"])


def test_sin_problemas_no_levanta() -> None:
    exigir_configuracion("x-service", "production", [])


def test_junta_todos_los_problemas_en_un_solo_error() -> None:
    with pytest.raises(ArranqueInseguroError) as e:
        exigir_configuracion("x-service", "", ["UNA: falta", "OTRA: falta"])
    mensaje = str(e.value)
    assert "x-service" in mensaje
    assert "UNA: falta" in mensaje
    assert "OTRA: falta" in mensaje
    assert "ENVIRONMENT=development" in mensaje


def test_no_es_un_error_de_validacion_de_pydantic() -> None:
    """Pydantic envuelve los ValueError e imprime los valores recibidos: iría la
    contraseña de la base al log."""
    assert not issubclass(ArranqueInseguroError, ValueError | AssertionError)
