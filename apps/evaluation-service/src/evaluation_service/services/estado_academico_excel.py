"""Arma el .xlsx del estado académico (HU-115): una hoja para mirar y otra para Moodle."""

from __future__ import annotations

import io
import re
from datetime import date

from openpyxl import Workbook
from openpyxl.cell.cell import Cell
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from evaluation_service.services.estado_academico import (
    CORREGIDO,
    DEVUELTO,
    EN_CURSO,
    ENTREGADO,
    SIN_EMPEZAR,
    EstadoAcademico,
    FilaAlumno,
    SituacionTp,
    promedio,
)

HOJA_ESTADO = "Estado académico"
HOJA_MOODLE = "Notas para Moodle"

# Paleta de DESIGN.md.
_TINTA, _GRIS, _AZUL, _NOCHE = "0F172A", "64748B", "2563EB", "111827"
_FONDO, _BORDE, _BORDE_FUERTE, _BLANCO = "F8FAFC", "E2E8F0", "CBD5E1", "FFFFFF"
_AVISO_FONDO, _AVISO_TEXTO = "FFF8E7", "854D0E"
# estado -> (fondo, texto). El color acompaña al texto, nunca lo reemplaza.
_COLORES = {
    CORREGIDO: ("ECFDF3", "065F46"),
    ENTREGADO: ("DBEAFE", "1D4ED8"),
    DEVUELTO: ("FDECEC", "7F1D1D"),
    EN_CURSO: (_AVISO_FONDO, _AVISO_TEXTO),
    SIN_EMPEZAR: ("F1F5F9", _GRIS),
}

_FILA_TPS, _FILA_ENCABEZADO = 7, 8
_PRIMERA_COL_TP = 3
_POR_TP = (("Estado", 14), ("Ejercicios", 14), ("Nota", 10))

# Lo que el XML de Excel no admite: openpyxl rechaza los primeros (daría 500) y
# deja pasar U+FFFE/U+FFFF, que dejan el archivo ilegible.
_NO_IMPRIMIBLES = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


def armar_excel(datos: EstadoAcademico, hoy: date) -> bytes:
    libro = Workbook()
    ws = libro.worksheets[0]
    ws.title = HOJA_ESTADO
    _hoja_estado(ws, datos, hoy)
    _hoja_moodle(libro.create_sheet(HOJA_MOODLE), datos)
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


# ── Hoja para mirar ───────────────────────────────────────────────────────


def _hoja_estado(ws: Worksheet, datos: EstadoAcademico, hoy: date) -> None:
    ultima_col = _PRIMERA_COL_TP + len(datos.titulos) * len(_POR_TP) + 1
    ultima_fila = _FILA_ENCABEZADO + len(datos.alumnos)

    _texto(ws.cell(1, 1), f"Estado académico · {datos.comision}").font = _fuente(
        _TINTA, 16, negrita=True
    )
    _texto(ws.cell(2, 1), f"Al {hoy:%d/%m/%Y}").font = _fuente(_GRIS, 10)
    ws.row_dimensions[1].height = 26
    _resumen(ws, datos)
    _encabezado(ws, datos.titulos, ultima_col)
    for fila, alumno in enumerate(datos.alumnos, start=_FILA_ENCABEZADO + 1):
        _fila_alumno(ws, fila, alumno, ultima_col)

    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 34
    ws.auto_filter.ref = f"A{_FILA_ENCABEZADO}:{get_column_letter(ultima_col)}{ultima_fila}"
    ws.freeze_panes = f"B{_FILA_ENCABEZADO + 1}"
    ws.sheet_view.showGridLines = False
    ws.sheet_properties.tabColor = _AZUL
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = f"{_FILA_TPS}:{_FILA_ENCABEZADO}"


def _resumen(ws: Worksheet, datos: EstadoAcademico) -> None:
    situaciones = [t for a in datos.alumnos for t in a.tps]
    general = promedio([n for a in datos.alumnos for n in a.notas])
    tarjetas: list[tuple[str, int | float | str]] = [
        ("Alumnos", len(datos.alumnos)),
        ("Entregas", sum(a.entregados for a in datos.alumnos)),
        ("Sin corregir", sum(t.estado == ENTREGADO for t in situaciones)),
        ("Promedio", "Sin notas" if general is None else general),
    ]
    ws.row_dimensions[5].height = 24
    for col, (rotulo, valor) in enumerate(tarjetas, start=1):
        arriba, abajo = ws.cell(4, col), ws.cell(5, col)
        _texto(arriba, rotulo).font = _fuente(_GRIS, 9)
        abajo.value = valor
        abajo.font = _fuente(_TINTA, 11 if isinstance(valor, str) else 15, negrita=True)
        if isinstance(valor, float):
            abajo.number_format = "0.00"
        for celda in (arriba, abajo):
            celda.fill = _relleno(_FONDO)
            celda.alignment = Alignment(horizontal="left", vertical="center", indent=1)
        arriba.border = Border(top=Side("medium", color=_AZUL))
        abajo.border = Border(bottom=Side("thin", color=_BORDE))


def _encabezado(ws: Worksheet, titulos: list[str], ultima_col: int) -> None:
    ws.row_dimensions[_FILA_TPS].height = 34
    ws.row_dimensions[_FILA_ENCABEZADO].height = 22
    rotulos = ["Alumno", "Email"]
    for n, titulo in enumerate(titulos):
        col = _PRIMERA_COL_TP + n * len(_POR_TP)
        _texto(ws.cell(_FILA_TPS, col), titulo)
        ws.merge_cells(start_row=_FILA_TPS, end_row=_FILA_TPS, start_column=col, end_column=col + 2)
        for i, (rotulo, ancho) in enumerate(_POR_TP):
            rotulos.append(rotulo)
            ws.column_dimensions[get_column_letter(col + i)].width = ancho
    rotulos += ["Entregados", "Promedio"]
    for col in (ultima_col - 1, ultima_col):
        # Sin TP estas dos columnas caen bajo las tarjetas del resumen.
        ws.column_dimensions[get_column_letter(col)].width = 14

    for col, rotulo in enumerate(rotulos, start=1):
        arriba, celda = ws.cell(_FILA_TPS, col), ws.cell(_FILA_ENCABEZADO, col)
        _texto(celda, rotulo)
        arriba.fill = celda.fill = _relleno(_NOCHE)
        arriba.font = _fuente(_BLANCO, 11, negrita=True)
        celda.font = _fuente(_BORDE_FUERTE, 10, negrita=True)
        arriba.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        celda.alignment = Alignment(
            horizontal="left" if col < _PRIMERA_COL_TP else "center",
            vertical="center",
            indent=1 if col < _PRIMERA_COL_TP else 0,
        )
        arriba.border = celda.border = Border(left=_separador(col, ultima_col, "374151"))


def _fila_alumno(ws: Worksheet, fila: int, alumno: FilaAlumno, ultima_col: int) -> None:
    ws.row_dimensions[fila].height = 20
    for col in range(1, ultima_col + 1):
        celda = ws.cell(fila, col)
        celda.font = _fuente(_TINTA, 10)
        celda.alignment = Alignment(
            horizontal="left" if col < _PRIMERA_COL_TP else "center",
            vertical="center",
            indent=1 if col < _PRIMERA_COL_TP else 0,
        )
        celda.border = Border(
            bottom=Side("thin", color=_BORDE), left=_separador(col, ultima_col, _BORDE_FUERTE)
        )

    _texto(ws.cell(fila, 1), alumno.nombre).font = _fuente(_TINTA, 10, negrita=True)
    email = _texto(ws.cell(fila, 2), alumno.email or "Sin mail")
    email.font = _fuente(_GRIS, 10)
    if alumno.email is None:
        email.font = _fuente(_AVISO_TEXTO, 10, negrita=True)
        email.fill = _relleno("FDE68A")
    for n, situacion in enumerate(alumno.tps):
        _celdas_tp(ws, fila, _PRIMERA_COL_TP + n * len(_POR_TP), situacion)
    _texto(ws.cell(fila, ultima_col - 1), f"{alumno.entregados}/{len(alumno.tps)}")
    final = ws.cell(fila, ultima_col)
    final.value = alumno.promedio
    final.number_format = "0.00"
    final.font = _fuente(_TINTA, 10, negrita=True)


def _celdas_tp(ws: Worksheet, fila: int, col: int, situacion: SituacionTp) -> None:
    fondo, letra = _COLORES[situacion.estado]
    estado = _texto(ws.cell(fila, col), situacion.estado)
    estado.fill = _relleno(fondo)
    estado.font = _fuente(letra, 10)
    ejercicios = ws.cell(fila, col + 1)
    ejercicios.font = _fuente(_GRIS, 10)
    if situacion.total:
        _texto(ejercicios, f"{situacion.completados}/{situacion.total}")
    nota = ws.cell(fila, col + 2)
    nota.value = situacion.nota
    nota.number_format = "0.00"


def _separador(col: int, ultima_col: int, color: str) -> Side | None:
    """Línea a la izquierda de cada TP y de los totales."""
    abre_tp = col >= _PRIMERA_COL_TP and (col - _PRIMERA_COL_TP) % len(_POR_TP) == 0
    return Side("thin", color=color) if abre_tp and col < ultima_col else None


# ── Hoja para pegar en Moodle ─────────────────────────────────────────────


def _hoja_moodle(ws: Worksheet, datos: EstadoAcademico) -> None:
    """Plana a propósito: encabezados en la fila 1 y nada más que se pegue de más."""
    encabezados = [("Email", 34), ("Alumno", 34)]
    for titulo in datos.titulos:
        encabezados += [(f"{titulo} - Nota", 22), (f"{titulo} - Comentario", 48)]
    for col, (rotulo, ancho) in enumerate(encabezados, start=1):
        celda = _texto(ws.cell(1, col), rotulo)
        celda.font = _fuente(_BLANCO, 10, negrita=True)
        celda.fill = _relleno(_NOCHE)
        celda.alignment = Alignment(vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(col)].width = ancho
    ws.row_dimensions[1].height = 32

    for fila, alumno in enumerate(datos.alumnos, start=2):
        valores: list[str | float | None] = [alumno.email, alumno.nombre]
        for t in alumno.tps:
            valores += [t.nota, t.comentario]
        for col, valor in enumerate(valores, start=1):
            celda = ws.cell(fila, col)
            celda.font = _fuente(_TINTA, 10)
            if isinstance(valor, str):
                _texto(celda, valor)
            elif valor is not None:
                celda.value = valor
                celda.number_format = "0.00"
        if alumno.email is None:
            ws.cell(fila, 1).fill = _relleno("FDE68A")
    ws.freeze_panes = "C2"


# ── Celdas ────────────────────────────────────────────────────────────────


def _texto(celda: Cell, valor: str) -> Cell:
    """Escribe `valor` como texto, siempre.

    openpyxl convierte solo lo que empieza con `=` en fórmula (y `#N/A` en
    error): un alumno llamado `=2+3` ejecutaría algo en la máquina del docente.
    `quotePrefix` es el apóstrofo de Excel: lo mantiene como texto aunque el
    docente edite la celda.
    """
    limpio = _NO_IMPRIMIBLES.sub("", valor)
    celda.value = limpio
    celda.data_type = "s"
    if limpio.startswith(("=", "+", "-", "@")):
        celda.quotePrefix = True
    return celda


def _fuente(color: str, tam: int, *, negrita: bool = False) -> Font:
    return Font(name="Calibri", size=tam, bold=negrita, color=color)


def _relleno(color: str) -> PatternFill:
    return PatternFill("solid", fgColor=color)
