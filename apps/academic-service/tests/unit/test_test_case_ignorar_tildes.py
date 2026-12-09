"""ignorar-tildes-en-tests · la opcion del caso sobrevive el camino del academic-service.

El caso guarda `ignorar_tildes` en el JSONB (sin migracion) y el valor tiene que
llegar intacto a quien corrige: el alumno (vista saneada), el docente y el
execution-service (que lee `GET /ejercicios/{id}` completo). Si un schema lo
descartara en el camino, la opcion se perderia sin error y el caso volveria a
fallar por las tildes.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from academic_service.services.content_visibility import sanitize_ejercicio_for_student
from platform_contracts.academic.ejercicio import EjercicioCreate, EjercicioRead
from platform_contracts.academic.ejercicio import TestCaseSchema as SchemaCaso

_CASO = {
    "id": "t1",
    "name": "pide el numero",
    "type": "stdin_stdout",
    "code": "7",
    "expected": "Ingrese el número: El doble es 14",
    "is_public": True,
    "weight": 1.0,
}


def test_un_caso_viejo_sin_la_opcion_lee_false() -> None:
    assert SchemaCaso.model_validate(_CASO).ignorar_tildes is False


def test_la_opcion_prendida_se_conserva_al_guardar() -> None:
    """Lo que se persiste en el JSONB es el `model_dump` del create."""
    ej = EjercicioCreate.model_validate(
        {
            "titulo": "Doble",
            "enunciado_md": "Pedí un número",
            "unidad_tematica": "secuenciales",
            "test_cases": [{**_CASO, "ignorar_tildes": True}],
        }
    )
    guardado = ej.model_dump(mode="json")["test_cases"][0]
    assert guardado["ignorar_tildes"] is True


def test_la_opcion_llega_a_la_vista_del_alumno() -> None:
    ej = EjercicioRead.model_validate(
        {
            "id": uuid4(),
            "tenant_id": uuid4(),
            "created_by": uuid4(),
            "created_via_ai": False,
            "created_at": datetime.now(UTC),
            "titulo": "Doble",
            "enunciado_md": "Pedí un número",
            "unidad_tematica": "secuenciales",
            "test_cases": [{**_CASO, "ignorar_tildes": True}],
        }
    )
    visto = sanitize_ejercicio_for_student(ej).model_dump(mode="json")["test_cases"]
    assert visto[0]["ignorar_tildes"] is True
