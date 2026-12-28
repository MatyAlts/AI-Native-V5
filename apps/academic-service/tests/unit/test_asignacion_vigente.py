"""Las consultas de membresía del academic-service miran la vigencia.

Una asignación de `usuarios_comision` vale mientras no esté borrada y no haya
pasado su `fecha_hasta`. Antes solo se miraba el borrado: un docente con la
asignación vencida seguía siendo staff hasta que un administrador borrara la
fila.

- `asignacion_vigente()` genera el mismo criterio que usan los demás servicios
  en SQL (`platform_contracts.academic.membresia`).
- `comisiones_del_usuario`, `materias_del_usuario` y `list_for_user` lo usan.
- Guarda: ninguna otra función filtra `UsuarioComision.deleted_at` a mano,
  salvo las dos que no autorizan nada.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import academic_service
from academic_service.services import comision_service
from academic_service.services.comision_service import (
    ComisionService,
    asignacion_vigente,
    comisiones_del_usuario,
    materias_del_usuario,
)
from sqlalchemy.dialects import postgresql

SRC = Path(academic_service.__file__).resolve().parent

# Funciones que tocan `UsuarioComision.deleted_at` sin pasar por el predicado,
# con su motivo. Ninguna decide si alguien puede ver o tocar algo.
EXCEPCIONES = {
    "asignacion_vigente": "es el predicado",
    "list_docentes": "listado con el que el administrador gestiona asignaciones, vencidas incluidas",
    "remove_docente": "la baja de un administrador también alcanza a una asignación vencida",
}


def _sql(stmt: Any) -> str:
    return " ".join(str(stmt.compile(dialect=postgresql.dialect())).split())


class _Sesion:
    def __init__(self) -> None:
        self.sentencias: list[str] = []

    async def execute(self, stmt: Any, *a: Any, **k: Any) -> MagicMock:
        self.sentencias.append(_sql(stmt))
        r = MagicMock()
        r.all.return_value = []
        r.scalars.return_value.all.return_value = []
        return r


VIGENCIA = (
    "usuarios_comision.deleted_at IS NULL AND "
    "(usuarios_comision.fecha_hasta IS NULL OR usuarios_comision.fecha_hasta >= CURRENT_DATE)"
)


def test_el_predicado_es_el_mismo_criterio_que_el_sql_compartido() -> None:
    from platform_contracts.academic.membresia import asignacion_vigente_sql

    generado = _sql(asignacion_vigente())
    assert generado == VIGENCIA
    assert generado == asignacion_vigente_sql("usuarios_comision")


async def test_comisiones_del_usuario_mira_la_vigencia() -> None:
    ses = _Sesion()
    await comisiones_del_usuario(ses, uuid4())  # type: ignore[arg-type]
    assert VIGENCIA in ses.sentencias[0]


async def test_materias_del_usuario_mira_la_vigencia() -> None:
    ses = _Sesion()
    await materias_del_usuario(ses, uuid4())  # type: ignore[arg-type]
    assert VIGENCIA in ses.sentencias[0]


async def test_mis_comisiones_no_lista_las_de_asignacion_vencida() -> None:
    ses = _Sesion()
    await ComisionService(ses).list_for_user(uuid4())  # type: ignore[arg-type]
    assert VIGENCIA in ses.sentencias[0]


async def test_el_listado_de_docentes_sigue_trayendo_las_vencidas() -> None:
    """Es el listado del administrador: tiene que poder ver una asignación
    vencida para renovarla o darla de baja."""
    ses = _Sesion()
    svc = ComisionService(ses)  # type: ignore[arg-type]

    async def _existe(_id: Any) -> MagicMock:
        return MagicMock()

    svc.repo.get_or_404 = _existe  # type: ignore[method-assign]
    await svc.list_docentes(uuid4())
    assert "fecha_hasta" not in ses.sentencias[0].split("WHERE", 1)[1]


def test_ninguna_otra_funcion_filtra_el_borrado_de_la_asignacion_a_mano() -> None:
    """Quien escribe `UsuarioComision.deleted_at.is_(None)` en vez de
    `asignacion_vigente()` se está olvidando de `fecha_hasta`."""
    a_mano: list[str] = []
    for archivo in sorted(SRC.rglob("*.py")):
        arbol = ast.parse(archivo.read_text(encoding="utf-8"))
        for funcion in ast.walk(arbol):
            if not isinstance(funcion, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            if funcion.name in EXCEPCIONES:
                continue
            for nodo in ast.walk(funcion):
                if (
                    isinstance(nodo, ast.Attribute)
                    and nodo.attr == "deleted_at"
                    and isinstance(nodo.value, ast.Name)
                    and nodo.value.id == "UsuarioComision"
                ):
                    a_mano.append(f"{archivo.relative_to(SRC)}:{nodo.lineno} ({funcion.name})")
    assert a_mano == []


def test_las_excepciones_existen() -> None:
    """Si una función exceptuada se renombra o se borra, la lista se achica."""
    fuente = Path(comision_service.__file__).read_text(encoding="utf-8")
    for nombre in EXCEPCIONES:
        assert f"def {nombre}(" in fuente, nombre
