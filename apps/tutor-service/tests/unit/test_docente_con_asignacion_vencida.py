"""Para el tutor, un docente con la asignación vencida no es staff.

El listado de docentes del academic-service trae también las asignaciones
vencidas (lo usa el administrador para gestionarlas). Quien lo usa para
autorizar mira `fecha_hasta`.
"""

from __future__ import annotations

from datetime import date
from uuid import uuid4

import pytest
from tutor_service.services.orden_ejercicios import es_docente_de_la_comision

HOY = date(2026, 12, 28)
YO = uuid4()


def _docente(**campos: object) -> dict[str, object]:
    return {"user_id": str(YO), "rol": "titular", "fecha_desde": "2026-03-01", **campos}


def test_sin_fecha_de_fin_es_staff() -> None:
    assert es_docente_de_la_comision(YO, [_docente(fecha_hasta=None)], hoy=HOY)
    assert es_docente_de_la_comision(YO, [_docente()], hoy=HOY)


def test_con_la_asignacion_vencida_no_es_staff() -> None:
    assert not es_docente_de_la_comision(YO, [_docente(fecha_hasta="2026-12-27")], hoy=HOY)


def test_el_ultimo_dia_todavia_es_staff() -> None:
    assert es_docente_de_la_comision(YO, [_docente(fecha_hasta="2026-12-28")], hoy=HOY)


def test_una_asignacion_vigente_alcanza_aunque_haya_otra_vencida() -> None:
    docentes = [_docente(fecha_hasta="2026-06-30"), _docente(fecha_hasta=None)]
    assert es_docente_de_la_comision(YO, docentes, hoy=HOY)


def test_la_vencida_de_otro_no_me_saca() -> None:
    docentes = [
        {"user_id": str(uuid4()), "fecha_hasta": "2026-01-01"},
        _docente(fecha_hasta="2027-03-01"),
    ]
    assert es_docente_de_la_comision(YO, docentes, hoy=HOY)


@pytest.mark.parametrize("fecha", ["no-es-fecha", "", "2026-13-40"])
def test_una_fecha_ilegible_cuenta_como_vencida(fecha: str) -> None:
    assert not es_docente_de_la_comision(YO, [_docente(fecha_hasta=fecha)], hoy=HOY)


def test_acepta_la_fecha_con_hora() -> None:
    assert es_docente_de_la_comision(YO, [_docente(fecha_hasta="2026-12-28T00:00:00")], hoy=HOY)


def test_quien_no_figura_sigue_sin_ser_staff() -> None:
    assert not es_docente_de_la_comision(uuid4(), [_docente()], hoy=HOY)
    assert not es_docente_de_la_comision(YO, [{"user_id": None}], hoy=HOY)
