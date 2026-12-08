"""Apoyo de HU-108 · `reabrir_para_reintento` sobre una `done` con un caso cortado.

La aceptación (`test_hu108_correccion_cortada.py`) mira la ruta de punta a
punta con la base mockeada. Acá se fija lo que ella no ve: la guarda atómica
del UPDATE (el estado LEÍDO va en el WHERE), qué limpia cada rama, y que el
`rowcount` decide.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from evaluation_service.models.correcciones_ia import CorreccionIA
from evaluation_service.services.correccion_ia import (
    motivo_de_reintento,
    reabrir_para_reintento,
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.sql.dml import Update


def _correccion(estado: str, casos: list[dict[str, Any]]) -> CorreccionIA:
    return CorreccionIA(
        id=uuid4(),
        tenant_id=uuid4(),
        entrega_id=uuid4(),
        orden=1,
        disparado_por=uuid4(),
        rubrica_id="nativa:abc",
        estado=estado,
        nota_100=Decimal("40.00") if estado == "done" else None,
        tests_snapshot={"casos": casos},
        pdf_storage_key="correcciones/x/y/z/tok.pdf",
        external_entrega_id="ext-1",
        motor="nativa",
        prompt_version="v1",
        prompt_hash="h",
        modelo="m",
    )


def _db(rowcount: int = 1) -> tuple[MagicMock, list[Update]]:
    updates: list[Update] = []
    db = MagicMock()

    async def _execute(stmt: Any, *a: Any, **k: Any) -> Any:
        updates.append(stmt)
        return MagicMock(rowcount=rowcount)

    db.execute = AsyncMock(side_effect=_execute)
    db.refresh = AsyncMock()
    return db, updates


def _where(stmt: Update) -> str:
    return str(
        stmt.whereclause.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )


def _valores(stmt: Update) -> dict[str, Any]:
    return {c.key: v.value for c, v in stmt._values.items()}


@pytest.mark.parametrize(
    ("estado", "casos", "esperado"),
    [
        ("error", [], "error"),
        ("done", [{"estado": "error"}, {"estado": "pass"}], "caso_cortado"),
        ("done", [{"estado": "pass"}, {"estado": "fail"}], None),
        ("done", [], None),
        ("running", [{"estado": "error"}], None),
        ("pending", [{"estado": "error"}], None),
    ],
)
def test_motivo_de_reintento(
    estado: str, casos: list[dict[str, Any]], esperado: str | None
) -> None:
    assert motivo_de_reintento(_correccion(estado, casos)) == esperado


async def test_una_done_cortada_lleva_done_en_el_where_y_limpia_la_corrida_vieja() -> None:
    c = _correccion("done", [{"estado": "error"}])
    db, updates = _db()
    assert await reabrir_para_reintento(db, c) is True
    assert len(updates) == 1
    assert "correcciones_ia.estado = 'done'" in _where(updates[0])
    v = _valores(updates[0])
    assert v["estado"] == "pending"
    assert v["nota_100"] is None
    assert v["tests_snapshot"] == {}
    for campo in ("motor", "prompt_version", "prompt_hash", "modelo"):
        assert v[campo] is None, campo
    # Lo que el derecho al olvido necesita para borrar la corrida vieja.
    assert "pdf_storage_key" not in v
    assert "external_entrega_id" not in v
    assert "external_correccion_id" not in v


async def test_una_error_sigue_igual_que_antes() -> None:
    c = _correccion("error", [{"estado": "error"}])
    db, updates = _db()
    assert await reabrir_para_reintento(db, c) is True
    assert "correcciones_ia.estado = 'error'" in _where(updates[0])
    assert set(_valores(updates[0])) == {
        "estado",
        "nota_100",
        "desglose",
        "error_code",
        "error_detail",
        "started_at",
        "finished_at",
    }


async def test_si_otro_request_la_reabrio_primero_no_se_reabre_dos_veces() -> None:
    c = _correccion("done", [{"estado": "error"}])
    db, _ = _db(rowcount=0)
    assert await reabrir_para_reintento(db, c) is False
    db.refresh.assert_not_awaited()


async def test_una_done_sin_casos_cortados_no_toca_la_base() -> None:
    c = _correccion("done", [{"estado": "fail"}])
    db, updates = _db()
    assert await reabrir_para_reintento(db, c) is False
    assert updates == []
