"""Rutas solo para otros servicios de la plataforma.

No están en el `ROUTE_MAP` del api-gateway: desde afuera no se llega. Además
exigen el token de plataforma (`X-Internal-Service-Token`), que el gateway
descarta si lo manda un cliente. Sin `INTERNAL_SERVICE_TOKEN` configurado
responden 401 siempre: un token vacío no abre nada.

No usan `get_current_user`: quien llama es un servicio, no una persona, y no
hay roles que mirar. El tenant viene en `X-Tenant-Id` y la consulta corre con
el RLS de ese tenant.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, status
from platform_observability import valid_service_token
from pydantic import BaseModel

from academic_service.config import settings
from academic_service.db import tenant_session
from academic_service.services.comision_service import tiene_asignacion_vigente

router = APIRouter(prefix="/api/v1/interno", tags=["interno"])


class StaffVigenteOut(BaseModel):
    es_staff: bool


def _exigir_token_de_servicio(token: str | None) -> None:
    if not valid_service_token(settings.internal_service_token, token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Ruta solo para servicios",
        )


@router.get("/staff-vigente", response_model=StaffVigenteOut)
async def staff_vigente(
    user_id: UUID = Query(...),
    x_tenant_id: str | None = Header(default=None),
    x_internal_service_token: str | None = Header(default=None),
) -> StaffVigenteOut:
    """¿`user_id` tiene alguna asignación vigente en `usuarios_comision`?

    Responde solo sí o no. Lo consulta el api-gateway para decidir si emite el
    rol `docente` (ANV5-AUTH-001, flag `DOCENTE_POR_MEMBRESIA`). La vigencia es
    la regla compartida (`asignacion_vigente`): no borrada y con `fecha_hasta`
    nula o no vencida. Cuenta cualquier rol de staff de la asignación.
    """
    _exigir_token_de_servicio(x_internal_service_token)
    try:
        tenant_id = UUID(x_tenant_id or "")
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="X-Tenant-Id tiene que ser un UUID",
        ) from None
    async with tenant_session(tenant_id) as session:
        return StaffVigenteOut(es_staff=await tiene_asignacion_vigente(session, user_id))
