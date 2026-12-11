"""HU-115: bordes del Excel que la aceptación no cubre."""

from __future__ import annotations

import io
import uuid
from datetime import UTC, date, datetime
from typing import Any

import pytest
from evaluation_service.services.estado_academico import (
    EstadoAcademico,
    FilaAlumno,
    FilaEntrega,
    FilaTp,
    SituacionTp,
    armar_columnas,
    armar_estado,
)
from evaluation_service.services.estado_academico_excel import armar_excel
from openpyxl import load_workbook
from openpyxl.workbook.workbook import Workbook

ALUMNO = uuid.uuid4()


def _tp(titulo: str, estado: str = "published", **kw: Any) -> FilaTp:
    base: dict[str, Any] = {
        "id": uuid.uuid4(),
        "padre": None,
        "codigo": titulo,
        "titulo": titulo,
        "estado": estado,
        "version": 1,
        "creada": datetime.now(UTC),
        "borrada": False,
        "orden_unidad": 1,
    }
    return FilaTp(**{**base, **kw})


def _entrega(tp: FilaTp, estado: str, **kw: Any) -> FilaEntrega:
    return FilaEntrega(tp.id, ALUMNO, estado, [{"orden": 1, "completado": True}], **kw)


def _estado(tps: list[FilaTp], entregas: list[FilaEntrega]) -> EstadoAcademico:
    return armar_estado("C", tps, {t.id: {1} for t in tps}, [(ALUMNO, "Ana", None)], entregas)


def _abrir(datos: EstadoAcademico) -> Workbook:
    return load_workbook(io.BytesIO(armar_excel(datos, date(2026, 12, 11))))


def test_una_version_borrada_no_parte_la_cadena_ni_sale() -> None:
    v1 = _tp("v1", "archived")
    v2 = _tp("v2", "archived", padre=v1.id, version=2, borrada=True)
    v3 = _tp("v3", padre=v2.id, version=3)
    (columna,) = armar_columnas([v1, v2, v3], set())
    assert [t.titulo for t in columna.versiones] == ["v3", "v1"]


def test_el_tp_sin_unidad_va_al_final() -> None:
    tps = [_tp("A", orden_unidad=None), _tp("C", orden_unidad=0), _tp("B", orden_unidad=0)]
    assert [c.vigente.titulo for c in armar_columnas(tps, set())] == ["B", "C", "A"]


def test_un_borrador_de_la_version_nueva_no_tapa_lo_corregido_en_la_vieja() -> None:
    v1 = _tp("v1", "archived")
    v2 = _tp("v2", padre=v1.id, version=2)
    datos = _estado([v1, v2], [_entrega(v2, "draft"), _entrega(v1, "graded", nota=8.0)])
    assert datos.alumnos[0].tps[0].nota == 8.0


def test_manda_la_entrega_de_la_version_nueva_aunque_no_tenga_nota() -> None:
    v1 = _tp("v1", "archived")
    v2 = _tp("v2", padre=v1.id, version=2)
    datos = _estado([v1, v2], [_entrega(v1, "graded", nota=8.0), _entrega(v2, "submitted")])
    assert datos.alumnos[0].tps[0].estado == "Entregado"
    assert datos.alumnos[0].tps[0].nota is None


def test_corregido_con_la_calificacion_borrada_no_lleva_nota_ni_comentario() -> None:
    tp = _tp("TP")
    situacion = _estado([tp], [_entrega(tp, "graded", comentario="x")]).alumnos[0].tps[0]
    assert (situacion.estado, situacion.nota, situacion.comentario) == ("Corregido", None, None)


def test_orden_alfabetico_y_alumnos_sin_perfil_distinguibles() -> None:
    a, b = uuid.UUID(int=1), uuid.UUID(int=2)  # mismos 8 caracteres iniciales
    inscriptos = [
        (a, None, None),
        (b, " ", " "),
        (uuid.uuid4(), "Zoe", None),
        (uuid.uuid4(), "álvaro", None),
    ]
    alumnos = armar_estado("C", [], {}, inscriptos, []).alumnos
    nombres = [x.nombre for x in alumnos]
    assert nombres[0] == f"Alumno sin nombre ({a})"
    assert nombres[1] == f"Alumno sin nombre ({b})"
    assert nombres[2:] == ["álvaro", "Zoe"]
    assert all(x.email is None for x in alumnos)


def test_titulos_repetidos_no_repiten_encabezado_en_moodle() -> None:
    datos = _estado([_tp(t, codigo=str(n)) for n, t in enumerate(("TP", "tp", "TP (2)"))], [])
    enc = [c.value for c in _abrir(datos)["Notas para Moodle"][1]]
    assert len({str(e).casefold() for e in enc}) == len(enc) == 8


@pytest.mark.parametrize("texto", ["=1+1", "+54 9 261", "-1", "@SUM(A1)", "#N/A"])
def test_todo_texto_queda_como_texto(texto: str) -> None:
    tp = SituacionTp(estado="Corregido", nota=7.0, comentario=texto)
    libro = _abrir(EstadoAcademico(texto, [texto], [FilaAlumno(texto, texto, [tp])]))
    tipos = {c.data_type for ws in libro for f in ws.iter_rows() for c in f if c.value is not None}
    assert tipos == {"s", "n"}
    assert [c.value for c in libro["Notas para Moodle"][2]] == [texto, texto, 7, texto]


def test_caracteres_de_control_no_rompen_el_archivo() -> None:
    tp = SituacionTp(estado="Corregido", nota=7.0, comentario="a\x00b\x08c￾d")
    libro = _abrir(EstadoAcademico("C", ["TP\x1b"], [FilaAlumno("Ana\x07", "a@x.com", [tp])]))
    assert [c.value for c in libro["Notas para Moodle"][2]] == ["a@x.com", "Ana", 7, "abcd"]


def test_una_comision_sin_tp_ni_alumnos_da_un_excel_valido() -> None:
    libro = _abrir(EstadoAcademico("C", [], []))
    assert libro["Estado académico"].auto_filter.ref == "A8:D8"
    assert libro["Notas para Moodle"].max_row == 1
