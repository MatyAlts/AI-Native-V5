"""Schemas para Unidad temática (ADR-041)."""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

# HU-033: tope del HTML del campus (bienvenida e introduccion de unidad).
# Alcanza para un resumen interactivo con su JS inline; mas largo es 422.
HTML_CAMPUS_MAX_CHARS = 512_000

# HU-085: declaraciones de "¿Estás listo para el TP?" que escribe el docente.
DECLARACIONES_MAX = 20
DECLARACION_MAX_CHARS = 300


def limpiar_declaraciones(valor: list[str] | None) -> list[str] | None:
    """Recorta cada declaracion y descarta los renglones vacios (HU-085).

    `None` queda `None` (PATCH sin tocar o "sin declaraciones"). Se valida el
    tope despues de limpiar: 20 renglones utiles de hasta 300 caracteres.
    """
    if valor is None:
        return None
    limpias = [d.strip() for d in valor if d.strip()]
    if len(limpias) > DECLARACIONES_MAX:
        raise ValueError(f"Como mucho {DECLARACIONES_MAX} declaraciones por unidad")
    for d in limpias:
        if len(d) > DECLARACION_MAX_CHARS:
            raise ValueError(
                f"Cada declaracion tiene como mucho {DECLARACION_MAX_CHARS} caracteres"
            )
    return limpias


class UnidadCreate(BaseModel):
    """Request de creación de Unidad."""

    comision_id: UUID
    nombre: str = Field(min_length=1, max_length=100)
    descripcion: str | None = Field(default=None, max_length=2000)
    orden: int = Field(default=0, ge=0)
    introduccion_html: str | None = Field(default=None, max_length=HTML_CAMPUS_MAX_CHARS)
    fecha_apertura: date | None = None
    # HU-085: lo que el alumno declara saber antes del TP. Vacio o null = sin
    # declaracion (los TP se habilitan como siempre).
    declaraciones: list[str] | None = None

    @field_validator("declaraciones")
    @classmethod
    def _limpiar_declaraciones(cls, v: list[str] | None) -> list[str] | None:
        return limpiar_declaraciones(v)


class UnidadUpdate(BaseModel):
    """Request de actualización parcial de Unidad.

    Todos los campos son opcionales — PATCH semántico.
    """

    nombre: str | None = Field(default=None, min_length=1, max_length=100)
    descripcion: str | None = None
    orden: int | None = Field(default=None, ge=0)
    introduccion_html: str | None = Field(default=None, max_length=HTML_CAMPUS_MAX_CHARS)
    # `null` explicito = sin fecha (la unidad queda abierta).
    fecha_apertura: date | None = None
    # HU-085: `[]` o `null` = sin declaracion antes del TP.
    declaraciones: list[str] | None = None

    @field_validator("declaraciones")
    @classmethod
    def _limpiar_declaraciones(cls, v: list[str] | None) -> list[str] | None:
        return limpiar_declaraciones(v)


class UnidadOut(BaseModel):
    """Response de Unidad serializado desde el ORM."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    comision_id: UUID
    nombre: str
    descripcion: str | None = None
    orden: int
    introduccion_html: str | None = None
    fecha_apertura: date | None = None
    declaraciones: list[str] | None = None
    created_by: UUID
    created_at: datetime
    updated_at: datetime | None = None
    deleted_at: datetime | None = None


class UnidadReorderItem(BaseModel):
    """Item del request de bulk-reorder."""

    id: UUID
    orden: int = Field(ge=0)


class UnidadReorderRequest(BaseModel):
    """Request de reordenamiento bulk de Unidades.

    Contiene la lista de pares (id, nuevo_orden). La transacción aplica
    todos los cambios con la constraint uq_unidad_orden DEFERRABLE para
    permitir swaps sin violar la unicidad durante la operación.
    """

    items: list[UnidadReorderItem] = Field(min_length=1)


# ── HU-085: declaracion "¿Estás listo para el TP?" ─────────────────────


class DeclaracionIn(BaseModel):
    """Lo que marco el alumno. Tiene que ser TODAS las de la unidad (o 422)."""

    marcadas: list[str] = Field(default_factory=list, max_length=DECLARACIONES_MAX)


class DeclaracionEstadoOut(BaseModel):
    """La declaracion de quien llama sobre una unidad."""

    declarada: bool
    declarada_at: datetime | None = None


class DeclaracionStaffItem(BaseModel):
    """Un alumno que ya declaro (vista del docente)."""

    student_pseudonym: UUID
    declarada_at: datetime


class DeclaracionesStaffOut(BaseModel):
    """Quienes declararon en la unidad (solo staff)."""

    data: list[DeclaracionStaffItem]
