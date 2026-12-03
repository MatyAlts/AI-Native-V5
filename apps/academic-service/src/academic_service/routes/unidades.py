"""Endpoints de Unidades temáticas (ADR-041).

Agrupa 6 endpoints para gestión de Unidades por comisión:
  POST   /api/v1/unidades              — crear
  GET    /api/v1/unidades?comision_id  — listar (comision_id REQUIRED)
  GET    /api/v1/unidades/{id}         — obtener por id
  PATCH  /api/v1/unidades/{id}         — actualizar
  DELETE /api/v1/unidades/{id}         — soft-delete
  POST   /api/v1/unidades/reorder      — bulk reorder

HU-085, declaracion "¿Estás listo para el TP?":
  GET    /api/v1/unidades/{id}/declaracion   — la de quien llama
  POST   /api/v1/unidades/{id}/declaracion   — declarar (todas o 422)
  GET    /api/v1/unidades/{id}/declaraciones — quienes declararon (solo staff)

El endpoint de reorder DEBE registrarse ANTES del de `/{id}` para que
FastAPI no confunda `/reorder` con un UUID como path param.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from academic_service.auth import User, get_db, require_permission
from academic_service.schemas import ListMeta, ListResponse
from academic_service.schemas.unidad import (
    DeclaracionesStaffOut,
    DeclaracionEstadoOut,
    DeclaracionIn,
    DeclaracionStaffItem,
    UnidadCreate,
    UnidadOut,
    UnidadReorderRequest,
    UnidadUpdate,
)
from academic_service.services.comision_service import assert_comision_access
from academic_service.services.declaracion_service import DeclaracionService
from academic_service.services.unidad_service import UnidadService, unidad_para_lector

router = APIRouter(prefix="/api/v1/unidades", tags=["unidades"])

# La apertura de una unidad se cuenta en el dia de Argentina, no en el UTC del
# servidor: a las 22 h del 15/03 en Mendoza ya es 16/03 en UTC.
# Si la imagen no trae tzdata, UTC-3 fijo (Argentina no usa horario de verano).
try:
    _ZONA_CAMPUS: timezone | ZoneInfo = ZoneInfo("America/Argentina/Buenos_Aires")
except ZoneInfoNotFoundError:  # pragma: no cover - depende de la imagen
    _ZONA_CAMPUS = timezone(timedelta(hours=-3))


def _hoy_campus() -> date:
    return datetime.now(_ZONA_CAMPUS).date()


@router.post("", response_model=UnidadOut, status_code=status.HTTP_201_CREATED)
async def create_unidad(
    data: UnidadCreate,
    user: User = Depends(require_permission("unidad", "create")),
    db: AsyncSession = Depends(get_db),
) -> UnidadOut:
    """Crea una nueva Unidad temática.

    Requiere rol con `unidad:create` (docente/docente_admin/superadmin).
    Devuelve 409 si ya existe una Unidad con el mismo nombre en la comisión.
    """
    svc = UnidadService(db)
    obj = await svc.create(data, user)
    return UnidadOut.model_validate(obj)


@router.post("/reorder", response_model=list[UnidadOut])
async def reorder_unidades(
    data: UnidadReorderRequest,
    user: User = Depends(require_permission("unidad", "update")),
    db: AsyncSession = Depends(get_db),
) -> list[UnidadOut]:
    """Actualiza el `orden` de múltiples Unidades en una transacción.

    IMPORTANTE: este endpoint DEBE estar registrado antes de `/{id}`
    para evitar que FastAPI interprete la literal "reorder" como UUID.

    El constraint `uq_unidad_orden` es DEFERRABLE INITIALLY DEFERRED,
    lo que permite swaps atómicos sin errores de unicidad intermedios.
    """
    svc = UnidadService(db)
    objs = await svc.reorder(data.items, user)
    return [UnidadOut.model_validate(o) for o in objs]


@router.get("", response_model=ListResponse[UnidadOut])
async def list_unidades(
    comision_id: UUID = Query(..., description="ID de la comisión (requerido)"),
    user: User = Depends(require_permission("unidad", "read")),
    db: AsyncSession = Depends(get_db),
) -> ListResponse[UnidadOut]:
    """Lista las Unidades activas de una comisión ordenadas por `orden` ASC.

    `comision_id` es REQUERIDO — sin él se devuelve 422.
    Solo devuelve Unidades con `deleted_at=NULL`.
    RLS aísla por tenant; `assert_comision_access` aísla por comisión
    (en prod todos comparten un tenant fijo → la RLS no alcanza). Acceso
    válido = docente asignado (`usuarios_comision`) O alumno inscripto
    (`inscripciones`). Quien pide una comisión ajena recibe 403.
    Al alumno no le llega la introducción de una unidad que todavía no
    abrió (`unidad_para_lector`, HU-035).
    """
    es_staff = await assert_comision_access(db, user, comision_id)
    svc = UnidadService(db)
    objs = await svc.list_by_comision(user.tenant_id, comision_id)
    hoy = _hoy_campus()
    items = [unidad_para_lector(UnidadOut.model_validate(o), es_staff, hoy) for o in objs]
    return ListResponse(data=items, meta=ListMeta(cursor_next=None))


@router.get("/{unidad_id}", response_model=UnidadOut)
async def get_unidad(
    unidad_id: UUID,
    user: User = Depends(require_permission("unidad", "read")),
    db: AsyncSession = Depends(get_db),
) -> UnidadOut:
    """Detalle de una Unidad por id.

    IDOR fix: valida acceso a la comisión de la Unidad (docente asignado o
    alumno inscripto) además del permiso Casbin. Comisión ajena → 403.
    """
    svc = UnidadService(db)
    obj = await svc.get_by_id(unidad_id)
    es_staff = await assert_comision_access(db, user, obj.comision_id)
    return unidad_para_lector(UnidadOut.model_validate(obj), es_staff, _hoy_campus())


@router.patch("/{unidad_id}", response_model=UnidadOut)
async def update_unidad(
    unidad_id: UUID,
    data: UnidadUpdate,
    user: User = Depends(require_permission("unidad", "update")),
    db: AsyncSession = Depends(get_db),
) -> UnidadOut:
    """Actualización parcial de nombre/descripcion/orden.

    Devuelve 409 si el nuevo nombre ya existe en la misma comisión.
    """
    svc = UnidadService(db)
    obj = await svc.update(unidad_id, data, user)
    return UnidadOut.model_validate(obj)


@router.delete("/{unidad_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_unidad(
    unidad_id: UUID,
    user: User = Depends(require_permission("unidad", "delete")),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Soft-delete de una Unidad (sets deleted_at=NOW).

    Las TPs asignadas NO se borran — quedan con `unidad_id` apuntando
    a la Unidad soft-deleted. En lecturas posteriores de la Unidad,
    el filtro `deleted_at IS NULL` la excluye. Las TPs se tratan como
    "Sin unidad" en las vistas de trazabilidad.
    """
    svc = UnidadService(db)
    await svc.soft_delete(unidad_id, user)


# ── HU-085: declaracion "¿Estás listo para el TP?" ─────────────────────
# Acceso como el detalle de la unidad: `unidad:read` (lo tiene el alumno) +
# `assert_comision_access` (docente asignado o alumno inscripto). El alumno
# declara por si mismo: `student_pseudonym` sale del usuario autenticado,
# nunca del body.


@router.get("/{unidad_id}/declaracion", response_model=DeclaracionEstadoOut)
async def get_declaracion(
    unidad_id: UUID,
    user: User = Depends(require_permission("unidad", "read")),
    db: AsyncSession = Depends(get_db),
) -> DeclaracionEstadoOut:
    """Si quien llama ya declaro en esta unidad, y cuando."""
    unidad = await UnidadService(db).get_by_id(unidad_id)
    await assert_comision_access(db, user, unidad.comision_id)
    fila = await DeclaracionService(db).de_alumno(unidad_id, user.id)
    if fila is None:
        return DeclaracionEstadoOut(declarada=False, declarada_at=None)
    return DeclaracionEstadoOut(declarada=True, declarada_at=fila.created_at)


@router.post("/{unidad_id}/declaracion", response_model=DeclaracionEstadoOut)
async def post_declaracion(
    unidad_id: UUID,
    data: DeclaracionIn,
    user: User = Depends(require_permission("unidad", "read")),
    db: AsyncSession = Depends(get_db),
) -> DeclaracionEstadoOut:
    """Declara que sabe todo lo de la unidad. 422 si falta alguna; idempotente."""
    unidad = await UnidadService(db).get_by_id(unidad_id)
    await assert_comision_access(db, user, unidad.comision_id)
    fila = await DeclaracionService(db).declarar(unidad, user.id, data.marcadas)
    return DeclaracionEstadoOut(declarada=True, declarada_at=fila.created_at)


@router.get("/{unidad_id}/declaraciones", response_model=DeclaracionesStaffOut)
async def list_declaraciones(
    unidad_id: UUID,
    user: User = Depends(require_permission("unidad", "read")),
    db: AsyncSession = Depends(get_db),
) -> DeclaracionesStaffOut:
    """Quienes declararon en la unidad y cuando. Solo staff de la comision (403 al alumno)."""
    unidad = await UnidadService(db).get_by_id(unidad_id)
    es_staff = await assert_comision_access(db, user, unidad.comision_id)
    if not es_staff:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo el docente de la comision ve quienes declararon.",
        )
    filas = await DeclaracionService(db).de_unidad(unidad_id)
    return DeclaracionesStaffOut(
        data=[
            DeclaracionStaffItem(student_pseudonym=f.student_pseudonym, declarada_at=f.created_at)
            for f in filas
        ]
    )
