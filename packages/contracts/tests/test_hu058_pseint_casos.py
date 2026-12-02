"""Aceptacion HU-058 (orquestador, antes de construir; el constructor no la
modifica). Criterios acordados con Juani el 29/11/2026.

C02  Un ejercicio PSeInt solo acepta casos de entrada y salida (`stdin_stdout`):
     crear o editar uno con un caso `pytest_assert` o `junit_assert` es un
     error de validacion que nombra a PSeInt. Esos casos comparan el codigo por
     dentro (dependen del nombre de variables o funciones) y ademas PSeInt no
     los puede correr: en Probar siempre fallan.
N01  Python sigue aceptando `pytest_assert` (lo usan los ejercicios de funciones).
N02  Leer un ejercicio PSeInt viejo con un caso de otro tipo no se rompe: la
     regla vale para escribir, no para leer.
"""

from __future__ import annotations

import pytest
from platform_contracts.academic import EjercicioCreate
from platform_contracts.academic.ejercicio import EjercicioRead, EjercicioUpdate
from pydantic import ValidationError


def _caso(tipo: str) -> dict:
    return {"id": "c1", "name": "caso", "type": tipo, "code": "3", "expected": "6", "weight": 1.0}


def _ejercicio(**extra) -> dict:
    base = {
        "titulo": "Doble de un numero",
        "enunciado_md": "Lee un numero y escribi el doble.",
        "unidad_tematica": "secuenciales",
    }
    return {**base, **extra}


@pytest.mark.parametrize("tipo", ["pytest_assert", "junit_assert"])
def test_c02_crear_pseint_con_caso_que_no_es_de_entrada_y_salida_falla(tipo: str) -> None:
    with pytest.raises(ValidationError) as e:
        EjercicioCreate(**_ejercicio(language="pseint", test_cases=[_caso(tipo)]))
    assert "pseint" in str(e.value).lower()


def test_c02_editar_a_pseint_con_caso_assert_falla() -> None:
    with pytest.raises(ValidationError) as e:
        EjercicioUpdate(language="pseint", test_cases=[_caso("pytest_assert")])
    assert "pseint" in str(e.value).lower()


def test_c02_pseint_con_entrada_y_salida_es_valido() -> None:
    ej = EjercicioCreate(**_ejercicio(language="pseint", test_cases=[_caso("stdin_stdout")]))
    assert ej.test_cases[0].type == "stdin_stdout"


def test_n01_python_sigue_aceptando_pytest_assert() -> None:
    ej = EjercicioCreate(**_ejercicio(language="python", test_cases=[_caso("pytest_assert")]))
    assert ej.test_cases[0].type == "pytest_assert"


def test_n02_leer_un_pseint_viejo_con_assert_no_se_rompe() -> None:
    campos = EjercicioRead.model_fields
    datos = _ejercicio(language="pseint", test_cases=[_caso("pytest_assert")])
    # completar los campos obligatorios propios de la lectura con valores neutros
    import uuid
    from datetime import UTC, datetime

    extra = {
        "id": uuid.uuid4(),
        "tenant_id": uuid.uuid4(),
        "created_by": uuid.uuid4(),
        "created_at": datetime.now(UTC),
        "updated_at": datetime.now(UTC),
        "created_via_ai": False,
        "deleted_at": None,
    }
    datos.update({k: v for k, v in extra.items() if k in campos})
    ej = EjercicioRead(**datos)
    assert ej.language == "pseint"
