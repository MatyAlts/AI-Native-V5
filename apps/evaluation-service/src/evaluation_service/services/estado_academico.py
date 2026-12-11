"""Datos del Excel de estado académico de una comisión (HU-115).

Seis consultas fijas, sin importar cuántos alumnos o TP haya. `inscripciones`,
`student_profiles`, `comisiones`, `unidades`, `tareas_practicas` y
`tp_ejercicios` son del academic-service: viven en la misma base
(`academic_main`) y se leen por SQL crudo, igual que en `routes/entregas.py`.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import and_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from evaluation_service.models.entregas import Calificacion, Entrega

SIN_EMPEZAR = "Sin empezar"
EN_CURSO = "En curso"
ENTREGADO = "Entregado"
DEVUELTO = "Devuelto"
CORREGIDO = "Corregido"


@dataclass(frozen=True)
class FilaTp:
    """Una versión de un TP."""

    id: UUID
    padre: UUID | None
    codigo: str
    titulo: str
    estado: str
    version: int
    creada: datetime
    borrada: bool
    orden_unidad: int | None


@dataclass(frozen=True)
class FilaEntrega:
    tp: UUID
    alumno: UUID
    estado: str
    ejercicios: list[dict[str, Any]]
    nota: float | None = None
    comentario: str | None = None


@dataclass(frozen=True)
class ColumnaTp:
    """Una cadena de versiones: en el Excel es un solo TP."""

    vigente: FilaTp
    # De la más nueva a la más vieja.
    versiones: list[FilaTp]


@dataclass(frozen=True)
class SituacionTp:
    """Cómo viene un alumno en un TP."""

    estado: str = SIN_EMPEZAR
    completados: int = 0
    total: int = 0
    nota: float | None = None
    comentario: str | None = None


@dataclass(frozen=True)
class FilaAlumno:
    nombre: str
    email: str | None
    tps: list[SituacionTp] = field(default_factory=list)

    @property
    def entregados(self) -> int:
        return sum(t.estado in (ENTREGADO, CORREGIDO) for t in self.tps)

    @property
    def notas(self) -> list[float]:
        return [t.nota for t in self.tps if t.nota is not None]

    @property
    def promedio(self) -> float | None:
        return promedio(self.notas)


@dataclass(frozen=True)
class EstadoAcademico:
    comision: str
    titulos: list[str]
    alumnos: list[FilaAlumno]


def promedio(notas: list[float]) -> float | None:
    return round(sum(notas) / len(notas), 2) if notas else None


async def cargar_estado_academico(
    db: AsyncSession, comision_id: UUID, tenant_id: UUID
) -> EstadoAcademico | None:
    """El estado de la comisión, o `None` si no existe en el tenant."""
    params = {"c": comision_id}
    comision = (
        await db.execute(
            text(
                "SELECT nombre, codigo FROM comisiones "
                "WHERE id = :c AND tenant_id = :t AND deleted_at IS NULL"
            ),
            {"c": comision_id, "t": tenant_id},
        )
    ).first()
    if comision is None:
        return None

    # Vienen también las borradas: hacen falta para seguir la cadena de
    # versiones, pero `armar_columnas` las descarta.
    tps = [
        FilaTp(*r)
        for r in await db.execute(
            text(
                "SELECT tp.id, tp.parent_tarea_id, tp.codigo, tp.titulo, tp.estado, "
                "tp.version, tp.created_at, tp.deleted_at IS NOT NULL, u.orden "
                "FROM tareas_practicas tp "
                "LEFT JOIN unidades u ON u.id = tp.unidad_id AND u.deleted_at IS NULL "
                "WHERE tp.comision_id = :c"
            ),
            params,
        )
    ]

    ordenes: dict[UUID, set[int]] = defaultdict(set)
    for tp_id, orden in await db.execute(
        text(
            "SELECT te.tarea_practica_id, te.orden FROM tp_ejercicios te "
            "JOIN tareas_practicas tp ON tp.id = te.tarea_practica_id "
            "WHERE tp.comision_id = :c"
        ),
        params,
    ):
        ordenes[tp_id].add(orden)

    inscriptos = [
        (r[0], r[1], r[2])
        for r in await db.execute(
            text(
                "SELECT i.student_pseudonym, p.full_name, p.email FROM inscripciones i "
                "LEFT JOIN student_profiles p ON p.student_pseudonym = i.student_pseudonym "
                "WHERE i.comision_id = :c AND i.deleted_at IS NULL"
            ),
            params,
        )
    ]

    # Por el ORM y no por SQL crudo: así el JSONB vuelve como lista.
    filas = await db.execute(
        select(
            Entrega.tarea_practica_id,
            Entrega.student_pseudonym,
            Entrega.estado,
            Entrega.ejercicio_estados,
            Calificacion.nota_final,
            Calificacion.feedback_general,
        )
        .outerjoin(
            Calificacion,
            and_(Calificacion.entrega_id == Entrega.id, Calificacion.deleted_at.is_(None)),
        )
        .where(
            Entrega.tarea_practica_id.in_([t.id for t in tps]),
            Entrega.deleted_at.is_(None),
        )
    )
    entregas = [
        FilaEntrega(tp, alumno, estado, ejs, None if nota is None else float(nota), comentario)
        for tp, alumno, estado, ejs, nota, comentario in filas
    ]
    return armar_estado(comision.nombre or comision.codigo, tps, ordenes, inscriptos, entregas)


def armar_estado(
    comision: str,
    tps: list[FilaTp],
    ordenes: dict[UUID, set[int]],
    inscriptos: list[tuple[UUID, str | None, str | None]],
    entregas: list[FilaEntrega],
) -> EstadoAcademico:
    columnas = armar_columnas(tps, {e.tp for e in entregas if e.estado != "draft"})
    por_alumno_y_tp = {(e.alumno, e.tp): e for e in entregas}
    alumnos = []
    for uid, nombre, email in _ordenar_alumnos(inscriptos):
        situaciones = [
            _situacion(
                [e for v in col.versiones if (e := por_alumno_y_tp.get((uid, v.id)))],
                col,
                ordenes,
            )
            for col in columnas
        ]
        alumnos.append(FilaAlumno(nombre, email, situaciones))
    return EstadoAcademico(
        comision, _sin_repetir([_una_linea(c.vigente.titulo) for c in columnas]), alumnos
    )


def armar_columnas(tps: list[FilaTp], con_entregas: set[UUID]) -> list[ColumnaTp]:
    """Una columna por cadena de versiones, en el orden de las unidades.

    Sale si alguna versión está publicada, o archivada con alguna entrega hecha.
    """
    por_id = {t.id: t for t in tps}
    cadenas: dict[UUID, list[FilaTp]] = defaultdict(list)
    for tp in tps:
        if not tp.borrada:
            cadenas[_raiz(tp, por_id)].append(tp)

    columnas = []
    for cadena in cadenas.values():
        versiones = sorted(cadena, key=lambda t: (t.version, t.creada), reverse=True)
        publicadas = [t for t in versiones if t.estado == "published"]
        archivadas = [t for t in versiones if t.estado == "archived"]
        if publicadas or any(t.id in con_entregas for t in archivadas):
            columnas.append(ColumnaTp((publicadas or archivadas)[0], versiones))

    def clave(col: ColumnaTp) -> tuple[bool, int, str]:
        tp = col.vigente
        return (tp.orden_unidad is None, tp.orden_unidad or 0, tp.codigo)

    return sorted(columnas, key=clave)


def _raiz(tp: FilaTp, por_id: dict[UUID, FilaTp]) -> UUID:
    vistos = {tp.id}
    while tp.padre in por_id and tp.padre not in vistos:
        tp = por_id[tp.padre]
        vistos.add(tp.id)
    return tp.id


def _situacion(
    entregas: list[FilaEntrega], columna: ColumnaTp, ordenes: dict[UUID, set[int]]
) -> SituacionTp:
    """`entregas`: las del alumno en esa cadena, de la versión más nueva a la más vieja."""
    if not entregas:
        return SituacionTp(total=len(ordenes.get(columna.vigente.id, ())))
    entrega = next((e for e in entregas if e.estado != "draft"), entregas[0])

    hechos = {e.get("orden", 0) for e in entrega.ejercicios if e.get("completado")}
    # Un TP sin ejercicios declarados se mide contra lo que guardó la entrega.
    esperados = ordenes.get(entrega.tp) or {e.get("orden", 0) for e in entrega.ejercicios}

    estado = {"graded": CORREGIDO, "submitted": ENTREGADO, "returned": DEVUELTO}.get(
        entrega.estado, EN_CURSO if hechos else SIN_EMPEZAR
    )
    # La nota sólo es firme si está corregida: `submitted` con calificación es
    # una reentrega, y `returned` la tiene que rehacer el alumno.
    firme = estado == CORREGIDO and entrega.nota is not None
    return SituacionTp(
        estado=estado,
        completados=len(hechos & esperados),
        total=len(esperados),
        nota=entrega.nota if firme else None,
        comentario=(_una_linea(entrega.comentario or "") or None) if firme else None,
    )


def _ordenar_alumnos(
    inscriptos: list[tuple[UUID, str | None, str | None]],
) -> list[tuple[UUID, str, str | None]]:
    sin_nombre = [uid for uid, nombre, _ in inscriptos if not (nombre or "").strip()]
    # 8 caracteres alcanzan para leerlo; si dos coinciden, va el id entero.
    largo = 8 if len({str(u)[:8] for u in sin_nombre}) == len(sin_nombre) else 36
    filas = [
        (
            uid,
            _una_linea(nombre or "") or f"Alumno sin nombre ({str(uid)[:largo]})",
            _una_linea(email or "") or None,
        )
        for uid, nombre, email in inscriptos
    ]
    return sorted(filas, key=lambda f: (_sin_tildes(f[1]), str(f[0])))


def _sin_tildes(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", texto) if not unicodedata.combining(c)
    ).casefold()


def _una_linea(texto: str) -> str:
    return re.sub(r"\s+", " ", texto).strip()


def _sin_repetir(titulos: Iterable[str]) -> list[str]:
    """Agrega « (2)», « (3)»… a los títulos repetidos: Moodle mapea por encabezado."""
    salida: list[str] = []
    usados: set[str] = set()
    for titulo in titulos:
        candidato, n = titulo, 1
        while candidato.casefold() in usados:
            n += 1
            candidato = f"{titulo} ({n})"
        usados.add(candidato.casefold())
        salida.append(candidato)
    return salida
