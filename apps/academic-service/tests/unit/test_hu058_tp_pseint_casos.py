"""Aceptacion HU-058 (orquestador, antes de construir; el constructor no la
modifica). Criterios acordados con Juani el 29/11/2026.

C03  Una TP PSeInt solo acepta casos de entrada y salida: crearla con un caso
     `pytest_assert` o `junit_assert` es un error de validacion que nombra a
     PSeInt.
N01  Una TP Python sigue aceptando `pytest_assert`.
"""

from __future__ import annotations

import uuid

import pytest
from academic_service.schemas.tarea_practica import TareaPracticaCreate
from pydantic import ValidationError


def _tp(language: str, tipo: str) -> dict:
    return {
        "comision_id": uuid.uuid4(),
        "codigo": "TP1",
        "titulo": "Primer TP",
        "enunciado": "Resolve los ejercicios.",
        "language": language,
        "test_cases": [
            {
                "id": "c1",
                "name": "caso",
                "type": tipo,
                "code": "3",
                "expected": "6",
                "is_public": True,
                "weight": 1.0,
            }
        ],
    }


@pytest.mark.parametrize("tipo", ["pytest_assert", "junit_assert"])
def test_c03_tp_pseint_con_caso_que_no_es_de_entrada_y_salida_falla(tipo: str) -> None:
    with pytest.raises(ValidationError) as e:
        TareaPracticaCreate(**_tp("pseint", tipo))
    assert "pseint" in str(e.value).lower()


def test_c03_tp_pseint_con_entrada_y_salida_es_valida() -> None:
    tp = TareaPracticaCreate(**_tp("pseint", "stdin_stdout"))
    assert tp.language == "pseint"


def test_n01_tp_python_sigue_aceptando_pytest_assert() -> None:
    tp = TareaPracticaCreate(**_tp("python", "pytest_assert"))
    assert tp.test_cases[0]["type"] == "pytest_assert"
