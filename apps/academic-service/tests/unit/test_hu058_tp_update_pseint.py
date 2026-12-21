"""HU-058 (apoyo del constructor): la edición de una TP PSeInt.

`TareaPracticaUpdate` cruza `language` y `test_cases` cuando vienen juntos. Si
el PATCH trae uno solo, `TareaPracticaService.update` lo cruza contra lo
guardado y responde 422 con el mismo mensaje que la creación.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from academic_service.schemas.tarea_practica import TareaPracticaUpdate
from academic_service.services.tarea_practica_service import TareaPracticaService
from fastapi import HTTPException
from pydantic import ValidationError


def _caso(tipo: str) -> dict:
    return {
        "id": "c1",
        "name": "caso",
        "type": tipo,
        "code": "3",
        "expected": "6",
        "is_public": True,
        "weight": 1.0,
    }


def _tp_guardada(language: str, tipo: str) -> SimpleNamespace:
    return SimpleNamespace(
        tenant_id=uuid.uuid4(),
        comision_id=uuid.uuid4(),
        estado="draft",
        template_id=None,
        has_drift=False,
        fecha_inicio=None,
        fecha_fin=None,
        unidad_id=None,
        language=language,
        test_cases=[_caso(tipo)],
    )


def _servicio(guardada: SimpleNamespace) -> TareaPracticaService:
    session = MagicMock()
    session.flush = AsyncMock()
    session.refresh = AsyncMock()
    svc = TareaPracticaService(session)
    svc.repo = MagicMock()
    svc.repo.get_or_404 = AsyncMock(return_value=guardada)
    return svc


def _usuario() -> SimpleNamespace:
    # Supervisión: estos tests prueban la regla de PSeInt, no la membresía,
    # que tiene los suyos en `test_escritura_exige_membresia.py`.
    return SimpleNamespace(
        id=uuid.uuid4(), tenant_id=uuid.uuid4(), roles=frozenset({"docente_admin"})
    )


@pytest.mark.parametrize("tipo", ["pytest_assert", "junit_assert"])
def test_patch_tp_pseint_con_caso_assert_falla_en_el_schema(tipo: str) -> None:
    with pytest.raises(ValidationError) as e:
        TareaPracticaUpdate(language="pseint", test_cases=[_caso(tipo)])
    assert "pseint" in str(e.value).lower()


@pytest.mark.asyncio
async def test_patch_solo_casos_assert_sobre_tp_pseint_da_422() -> None:
    guardada = _tp_guardada("pseint", "stdin_stdout")
    svc = _servicio(guardada)
    with pytest.raises(HTTPException) as e:
        await svc.update(
            uuid.uuid4(), TareaPracticaUpdate(test_cases=[_caso("pytest_assert")]), _usuario()
        )
    assert e.value.status_code == 422
    assert "pseint" in str(e.value.detail).lower()
    assert guardada.test_cases[0]["type"] == "stdin_stdout"


@pytest.mark.asyncio
async def test_patch_solo_language_pseint_sobre_tp_con_casos_assert_da_422() -> None:
    guardada = _tp_guardada("python", "pytest_assert")
    svc = _servicio(guardada)
    with pytest.raises(HTTPException) as e:
        await svc.update(uuid.uuid4(), TareaPracticaUpdate(language="pseint"), _usuario())
    assert e.value.status_code == 422
    assert "pseint" in str(e.value.detail).lower()
    assert guardada.language == "python"


@pytest.mark.asyncio
async def test_patch_casos_assert_sobre_tp_python_sigue_andando() -> None:
    guardada = _tp_guardada("python", "stdin_stdout")
    svc = _servicio(guardada)
    await svc.update(
        uuid.uuid4(), TareaPracticaUpdate(test_cases=[_caso("pytest_assert")]), _usuario()
    )
    assert guardada.test_cases[0]["type"] == "pytest_assert"
