"""Declaracion "¿Estás listo para el TP?" de una unidad (HU-085).

El docente escribe en la unidad una lista de "sé hacer X" (`Unidad.
declaraciones`). El alumno las marca al pie de la Introduccion y, si marco
todas, queda guardado en `declaraciones_unidad`; eso habilita los TP de la
unidad en web-student. No se registra lectura: lo unico obligatorio es la
declaracion. El campus no muestra como link los TP no empezados (ver
`tpHabilitado`) y, desde HU-089, el servidor tambien bloquea: evaluation-service
lee esta tabla y responde 403 `declaracion_pendiente` al crear la entrega
(`routes/entregas.py::_unidad_con_declaracion_pendiente`), y tutor-service le
pregunta antes de abrir un episodio. Quien ya tiene entrega propia sigue.
"""

from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from academic_service.models import DeclaracionUnidad, Unidad


def _conjunto(textos: Iterable[str]) -> set[str]:
    return {t.strip() for t in textos if t.strip()}


def declaracion_completa(declaraciones_unidad: list[str] | None, marcadas: Iterable[str]) -> bool:
    """True si el alumno marco TODAS las declaraciones de la unidad.

    Mismo conjunto, sin importar el orden ni los espacios de los bordes. Una
    marcada que no esta en la unidad tambien la deja incompleta (el alumno
    declaro otra cosa). Sin declaraciones en la unidad no hay nada que
    declarar: True.
    """
    esperadas = _conjunto(declaraciones_unidad or [])
    if not esperadas:
        return True
    return _conjunto(marcadas) == esperadas


class DeclaracionService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def de_alumno(self, unidad_id: UUID, student_pseudonym: UUID) -> DeclaracionUnidad | None:
        result = await self.session.execute(
            select(DeclaracionUnidad).where(
                DeclaracionUnidad.unidad_id == unidad_id,
                DeclaracionUnidad.student_pseudonym == student_pseudonym,
            )
        )
        return result.scalar_one_or_none()

    async def declarar(
        self, unidad: Unidad, student_pseudonym: UUID, marcadas: list[str]
    ) -> DeclaracionUnidad:
        """Guarda la declaracion. 422 si faltan; idempotente si ya estaba."""
        if not declaracion_completa(unidad.declaraciones, marcadas):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Para declarar hay que marcar todas las casillas de la unidad.",
            )
        # ON CONFLICT DO NOTHING: declarar dos veces (doble clic, dos pestañas)
        # no falla y conserva la fecha de la primera.
        stmt = (
            insert(DeclaracionUnidad)
            .values(
                tenant_id=unidad.tenant_id,
                unidad_id=unidad.id,
                student_pseudonym=student_pseudonym,
                declaraciones=sorted(_conjunto(marcadas)),
            )
            .on_conflict_do_nothing(constraint="uq_declaracion_unidad_alumno")
        )
        await self.session.execute(stmt)
        await self.session.flush()
        existente = await self.de_alumno(unidad.id, student_pseudonym)
        if existente is None:  # pragma: no cover - recien insertada o ya estaba
            raise HTTPException(
                status.HTTP_500_INTERNAL_SERVER_ERROR, "No se guardo la declaracion"
            )
        return existente

    async def de_unidad(self, unidad_id: UUID) -> list[DeclaracionUnidad]:
        result = await self.session.execute(
            select(DeclaracionUnidad)
            .where(DeclaracionUnidad.unidad_id == unidad_id)
            .order_by(DeclaracionUnidad.created_at.asc())
        )
        return list(result.scalars().all())
