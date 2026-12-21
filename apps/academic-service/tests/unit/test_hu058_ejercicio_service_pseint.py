"""HU-058 (apoyo del constructor): el PATCH parcial de un ejercicio PSeInt.

`EjercicioUpdate` solo ve lo que trae el payload. Si el PATCH manda solo
`test_cases` sobre un ejercicio que ya es PSeInt (o solo `language="pseint"`
sobre uno con casos assert), la regla se cruza contra lo guardado en el
servicio y responde 422 con el mismo mensaje.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from academic_service.services.ejercicio_service import EjercicioService
from fastapi import HTTPException
from platform_contracts.academic.ejercicio import EjercicioUpdate


def _caso(tipo: str) -> dict:
    return {"id": "c1", "name": "caso", "type": tipo, "code": "3", "expected": "6", "weight": 1.0}


def _servicio(guardado: SimpleNamespace) -> EjercicioService:
    session = MagicMock()
    session.flush = AsyncMock()
    session.refresh = AsyncMock()
    svc = EjercicioService(session)
    svc.repo = MagicMock()
    svc.repo.get_or_404 = AsyncMock(return_value=guardado)
    return svc


def _usuario() -> SimpleNamespace:
    # Supervisión: estos tests prueban la regla de PSeInt, no la membresía,
    # que tiene los suyos en `test_escritura_exige_membresia.py`.
    return SimpleNamespace(
        id=uuid.uuid4(), tenant_id=uuid.uuid4(), roles=frozenset({"docente_admin"})
    )


@pytest.mark.asyncio
async def test_patch_solo_casos_assert_sobre_ejercicio_pseint_da_422() -> None:
    guardado = SimpleNamespace(
        tenant_id=uuid.uuid4(),
        materia_id=None,
        language="pseint",
        test_cases=[_caso("stdin_stdout")],
    )
    svc = _servicio(guardado)
    with pytest.raises(HTTPException) as e:
        await svc.update(
            uuid.uuid4(), EjercicioUpdate(test_cases=[_caso("pytest_assert")]), _usuario()
        )
    assert e.value.status_code == 422
    assert "pseint" in str(e.value.detail).lower()
    assert guardado.test_cases[0]["type"] == "stdin_stdout"


@pytest.mark.asyncio
async def test_patch_solo_language_pseint_sobre_casos_assert_da_422() -> None:
    guardado = SimpleNamespace(
        tenant_id=uuid.uuid4(),
        materia_id=None,
        language="python",
        test_cases=[_caso("pytest_assert")],
    )
    svc = _servicio(guardado)
    with pytest.raises(HTTPException) as e:
        await svc.update(uuid.uuid4(), EjercicioUpdate(language="pseint"), _usuario())
    assert e.value.status_code == 422
    assert "pseint" in str(e.value.detail).lower()
    assert guardado.language == "python"


@pytest.mark.asyncio
async def test_patch_casos_assert_sobre_ejercicio_python_sigue_andando() -> None:
    guardado = SimpleNamespace(
        tenant_id=uuid.uuid4(),
        materia_id=None,
        language="python",
        test_cases=[_caso("stdin_stdout")],
    )
    svc = _servicio(guardado)
    await svc.update(uuid.uuid4(), EjercicioUpdate(test_cases=[_caso("pytest_assert")]), _usuario())
    assert guardado.test_cases[0]["type"] == "pytest_assert"
