"""Guarda: toda consulta SQL a `usuarios_comision` mira la vigencia.

`usuarios_comision` decide quién es staff de una comisión. El criterio de
vigencia vive en `platform_contracts.academic.membresia`; acá está la red que
avisa cuando alguien escribe una consulta nueva y se lo olvida.

`consultas_sin_vigencia(src)` recorre el código de un servicio y devuelve las
consultas en texto (`text("... FROM usuarios_comision ...")`) que no arman su
`WHERE` con `ASIGNACION_VIGENTE_SQL` o `asignacion_vigente_sql(...)`.

Mira el árbol del código, no el texto: una cadena partida en varias líneas con
un tramo `f"..."` es un solo nodo, así que la consulta y el predicado se
evalúan juntos aunque estén en renglones distintos.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

_USA_LA_TABLA = re.compile(r"\b(FROM|JOIN)\s+usuarios_comision\b", re.IGNORECASE)
_PREDICADOS = {"ASIGNACION_VIGENTE_SQL", "asignacion_vigente_sql"}


def _texto_fijo(nodo: ast.AST) -> str:
    """El texto literal de una cadena, sin las partes interpoladas."""
    if isinstance(nodo, ast.Constant) and isinstance(nodo.value, str):
        return nodo.value
    if isinstance(nodo, ast.JoinedStr):
        return "".join(_texto_fijo(v) for v in nodo.values)
    return ""


def _usa_el_predicado(nodo: ast.AST) -> bool:
    return any(isinstance(sub, ast.Name) and sub.id in _PREDICADOS for sub in ast.walk(nodo))


def _funcion_que_contiene(arbol: ast.AST, linea: int) -> str:
    nombre = "<módulo>"
    for sub in ast.walk(arbol):
        if isinstance(sub, ast.FunctionDef | ast.AsyncFunctionDef):
            fin = sub.end_lineno or sub.lineno
            if sub.lineno <= linea <= fin:
                nombre = sub.name
    return nombre


def consultas_sin_vigencia(src: Path, *, excepciones: frozenset[str] = frozenset()) -> list[str]:
    """Consultas a `usuarios_comision` de `src` que no usan el predicado.

    `excepciones` son nombres de función cuya consulta no autoriza nada (por
    ejemplo, la baja que hace un administrador). Cada una se declara con su
    motivo en el test del servicio.

    Devuelve `["ruta:línea (función)"]`; vacío si todas cumplen.
    """
    faltan: list[str] = []
    for archivo in sorted(src.rglob("*.py")):
        if "alembic" in archivo.parts:
            continue
        arbol = ast.parse(archivo.read_text(encoding="utf-8"))
        # Los nodos de más afuera primero: una cadena con f-string contiene
        # constantes sueltas que no hay que mirar por separado.
        vistos: set[int] = set()
        for nodo in ast.walk(arbol):
            if not isinstance(nodo, ast.JoinedStr | ast.Constant):
                continue
            if id(nodo) in vistos:
                continue
            for sub in ast.walk(nodo):
                vistos.add(id(sub))
            if not _USA_LA_TABLA.search(_texto_fijo(nodo)):
                continue
            funcion = _funcion_que_contiene(arbol, nodo.lineno)
            if funcion in excepciones or _usa_el_predicado(nodo):
                continue
            faltan.append(f"{archivo.relative_to(src)}:{nodo.lineno} ({funcion})")
    return faltan
