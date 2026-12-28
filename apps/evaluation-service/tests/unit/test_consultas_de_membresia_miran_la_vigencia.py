"""Toda consulta a `usuarios_comision` de este servicio mira la vigencia.

Una asignación vale mientras no esté borrada y no haya pasado su
`fecha_hasta` (`platform_contracts.academic.membresia`). Antes cada consulta
escribía el criterio a mano y varias se olvidaban de `fecha_hasta`: un docente
con la asignación vencida conservaba el acceso.

Si este test falla, hay una consulta nueva (o tocada) que no arma su `WHERE`
con `ASIGNACION_VIGENTE_SQL` o `asignacion_vigente_sql(...)`.
"""

from __future__ import annotations

from pathlib import Path

import evaluation_service
from platform_test_utils.vigencia import consultas_sin_vigencia

SRC = Path(evaluation_service.__file__).resolve().parent


def test_consultas_de_membresia_miran_la_vigencia() -> None:
    assert consultas_sin_vigencia(SRC) == []


def test_el_servicio_tiene_consultas_que_revisar(tmp_path: Path) -> None:
    """La guarda no pasa por no encontrar nada: reconoce una consulta sin el
    predicado y este servicio tiene al menos una consulta a la tabla."""
    (tmp_path / "malo.py").write_text(
        'SQL = "SELECT 1 FROM usuarios_comision WHERE user_id = :u AND deleted_at IS NULL"\n',
        encoding="utf-8",
    )
    assert consultas_sin_vigencia(tmp_path) == ["malo.py:1 (<módulo>)"]

    con_tabla = [
        p
        for p in SRC.rglob("*.py")
        if "FROM usuarios_comision" in p.read_text(encoding="utf-8")
        or "JOIN usuarios_comision" in p.read_text(encoding="utf-8")
    ]
    assert con_tabla, "este servicio ya no consulta usuarios_comision: borrar esta guarda"
