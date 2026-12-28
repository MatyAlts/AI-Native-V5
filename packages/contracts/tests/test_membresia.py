"""El predicado de vigencia de `usuarios_comision`."""

from __future__ import annotations

import pytest
from platform_contracts.academic.membresia import (
    ASIGNACION_VIGENTE_SQL,
    asignacion_vigente_sql,
)


def test_exige_no_borrada_y_no_vencida() -> None:
    assert "deleted_at IS NULL" in ASIGNACION_VIGENTE_SQL
    assert "fecha_hasta IS NULL OR fecha_hasta >= CURRENT_DATE" in ASIGNACION_VIGENTE_SQL


def test_el_or_va_entre_parentesis() -> None:
    """Pegado con `AND` a otra condición, el `OR` no puede soltarse."""
    assert "(fecha_hasta IS NULL OR fecha_hasta >= CURRENT_DATE)" in ASIGNACION_VIGENTE_SQL


def test_sin_alias_es_la_constante() -> None:
    assert asignacion_vigente_sql() == ASIGNACION_VIGENTE_SQL


def test_con_alias_califica_las_columnas() -> None:
    assert asignacion_vigente_sql("uc") == (
        "uc.deleted_at IS NULL AND (uc.fecha_hasta IS NULL OR uc.fecha_hasta >= CURRENT_DATE)"
    )


@pytest.mark.parametrize("alias", ["uc; DROP TABLE x", "u c", "1uc", "uc.x"])
def test_un_alias_que_no_es_un_nombre_se_rechaza(alias: str) -> None:
    with pytest.raises(ValueError):
        asignacion_vigente_sql(alias)
