"""Filtrado del contenido sensible de ejercicios / TPs (A0.3).

Los ejercicios y las TPs monolíticas guardan, además del enunciado que ve
el alumno, material de SOLUCIÓN y de conducción del tutor: test cases
ocultos (`is_public=false`, con la respuesta esperada `expected`), pistas /
anti-soluciones (`respuesta_pista`), banco socrático, misconceptions con su
pregunta diagnóstica, heurística de cierre, anti-patrones y `tutor_rules`.

Ese material NO debe viajar al ALUMNO (rompe la evaluación honesta y el
"probar código"): un estudiante podía leer la solución vía
`GET /tareas-practicas/{id}/ejercicios`, `GET /ejercicios/{id}` o el detalle
de la TP monolítica. El staff y las cuentas de servicio siguen viendo todo (el
docente para corregir, el tutor-service para inyectar contexto socrático al
LLM — ADR-048/049).

Quién es staff lo decide la membresía en `usuarios_comision`, no el rol. El
banco de ejercicios (`/ejercicios`) se lee por materia: solo su staff vigente,
la supervisión y las cuentas de servicio; el resto recibe 403 (HU-120). El
saneo de ejercicios queda para las TPs (`sanitize_ejercicio_for_student`).

Este módulo centraliza el criterio y el saneo para que ambos routers
(`tareas_practicas.py`, `ejercicios.py`) apliquen exactamente la misma
política.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException, status
from platform_contracts.academic.ejercicio import EjercicioRead
from sqlalchemy.ext.asyncio import AsyncSession

from academic_service.auth.dependencies import User
from academic_service.schemas.tarea_practica import TareaPracticaOut
from academic_service.services.comision_service import (
    materias_del_usuario,
    tiene_asignacion_vigente,
)

# Roles que ven el contenido pedagógico COMPLETO (con datos de solución) sin
# que se les pida membresía: la supervisión del tenant y las cuentas de
# servicio. El rol `docente` NO está: con Clerk lo trae toda cuenta, así que no
# distingue a un docente de un alumno (ANV5-AUTHZ-002). Un docente lee el
# banco por ser staff vigente de la materia del ejercicio, no por el rol; eso
# lo decide `puede_ver_contenido_completo` (HU-120, ANV5-AUTHZ-011).
#
# `tutor_service`: el tutor-service inyecta pistas / misconceptions / tests
# ocultos al system message del LLM (ADR-048/049), por eso necesita el objeto
# entero aunque no sea docente ni alumno de la comisión.
#
# `execution_service` (ADR-059, epic java-execution-engine): mismo caso que
# `tutor_service`. Necesita los test cases OCULTOS para ejecutarlos server-side
# — que es justamente la propiedad que la ejecución en el navegador no podía
# dar. La diferencia con el alumno es de dirección: el execution-service los
# ejecuta pero NUNCA los devuelve en su respuesta, y hay un test dedicado que lo
# verifica (tarea 3.5 de la change). Agregar un rol acá es una decisión de
# seguridad: el que entra ve las soluciones de todo el banco.
FULL_CONTENT_ROLES: frozenset[str] = frozenset(
    {
        "docente_admin",
        "superadmin",
        "tutor_service",
        "execution_service",
    }
)


async def puede_ver_contenido_completo(
    session: AsyncSession, user: User, materia_id: UUID | None
) -> bool:
    """True si el caller puede leer un ejercicio de `materia_id` del banco.

    El banco se lee por materia (HU-120, ANV5-AUTHZ-011). Pasa:

    - quien trae un rol de `FULL_CONTENT_ROLES` (supervisión y cuentas de
      servicio), sin consultar membresía;
    - el staff VIGENTE de una comisión de `materia_id` (`materias_del_usuario`);
    - con `materia_id=None` (ejercicio sin materia), cualquiera con alguna
      asignación vigente (`tiene_asignacion_vigente`).

    Quien no pasa no recibe el ejercicio: las rutas del banco responden 403.
    Ya no hay vista saneada del banco; la del alumno existe solo dentro de una
    TP publicada de su comisión (`GET /tareas-practicas/{id}/ejercicios`).
    Antes de la HU-120 alcanzaba con ser staff de CUALQUIER comisión, así que
    un docente de otra materia leía los casos ocultos de todo el banco.
    """
    if user.roles & FULL_CONTENT_ROLES:
        return True
    if materia_id is None:
        return await tiene_asignacion_vigente(session, user.id)
    return materia_id in await materias_del_usuario(session, user.id)


async def assert_puede_leer_ejercicio(
    session: AsyncSession, user: User, materia_id: UUID | None
) -> None:
    """Lanza 403 si `user` no puede leer un ejercicio de `materia_id` (HU-120)."""
    if not await puede_ver_contenido_completo(session, user, materia_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tenes acceso: el banco de esta materia es de su equipo docente.",
        )


async def materias_legibles(session: AsyncSession, user: User) -> set[UUID] | None:
    """Materias del banco que `user` puede listar; `None` es el banco entero.

    `None` para los roles de `FULL_CONTENT_ROLES`. Para el resto, las materias
    donde es staff vigente; los ejercicios sin materia se suman aparte en la
    consulta. Lanza 403 si no tiene ninguna asignación vigente: sin ella no
    lee nada del banco (HU-120).
    """
    if user.roles & FULL_CONTENT_ROLES:
        return None
    materias = await materias_del_usuario(session, user.id)
    if not materias and not await tiene_asignacion_vigente(session, user.id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tenes acceso al banco de ejercicios (no sos docente asignado).",
        )
    return materias


def sanitize_ejercicio_for_student(ej: EjercicioRead) -> EjercicioRead:
    """Vista del Ejercicio para el ALUMNO — sin datos de solución (A0.3).

    Quita:
      - test cases ocultos (`is_public=false`): traen `expected` (respuesta
        esperada) y el `code` del test. El alumno solo conserva los públicos,
        que necesita para "probar código" honesto (F1).
      - `respuesta_pista`: anti-soluciones / pistas de resolución.
      - `misconceptions`: confusiones anticipadas + pregunta diagnóstica.
      - `banco_preguntas`: banco socrático estratificado (guion del tutor).
      - `heuristica_cierre`, `anti_patrones`, `tutor_rules`: reglas internas
        de cómo el tutor conduce el episodio.

    Conserva enunciado, código inicial, prerequisitos, dificultad, unidad
    temática, rúbrica y SOLO los test cases públicos.
    """
    return ej.model_copy(
        update={
            "test_cases": [tc for tc in ej.test_cases if tc.is_public],
            "respuesta_pista": [],
            "misconceptions": [],
            "banco_preguntas": None,
            "heuristica_cierre": None,
            "anti_patrones": [],
            "tutor_rules": None,
        }
    )


def sanitize_tarea_practica_for_student(tp: TareaPracticaOut) -> TareaPracticaOut:
    """Vista de la TP monolítica para el ALUMNO — sin test cases ocultos (A0.3).

    `TareaPractica.test_cases` es JSONB no tipado (`list[dict]`); se filtran los
    que no son `is_public=True` (traen `expected` y el `code` del test oculto).
    Fail-closed: un test sin la clave `is_public` se trata como oculto. Los
    públicos quedan intactos para "probar código".
    """
    return tp.model_copy(
        update={
            "test_cases": [tc for tc in tp.test_cases if tc.get("is_public") is True],
        }
    )
