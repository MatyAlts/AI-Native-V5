"""Cartel "X la esta corrigiendo" (change concurrencia-correcciones-docentes, D7-D9).

    PUT    /api/v1/entregas/{id}/presencia   anota al docente y devuelve a los otros
    DELETE /api/v1/entregas/{id}/presencia   lo saca (204 siempre)

Es un AVISO, no un bloqueo: nada de aca impide leer ni calificar. El navegador
del docente llama al PUT al abrir la entrega y cada 30 s; una fila cuenta como
presente mientras su `ultimo_aviso` tenga 90 s o menos, y vence sola. Las horas
son las de la base (`now()`), nunca las del cliente.

Quien puede: los mismos que pueden calificar esa entrega (`calificacion:create`
+ `_assert_comision_visible`), MENOS el duenio de la entrega, que ese helper deja
pasar: con Clerk toda cuenta trae `docente`, asi que el rol no frena a un alumno,
y su email no debe aparecerle a nadie como "corrigiendo". 404 y no 403, mismo
criterio anti-oraculo que el resto de los endpoints por entrega.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from evaluation_service.auth import User, get_db, require_permission
from evaluation_service.models.presencias import (
    LIMPIEZA_PRESENCIA_SEGUNDOS,
    VENTANA_PRESENCIA_SEGUNDOS,
)
from evaluation_service.routes.entregas import _assert_comision_visible, _get_or_404

router = APIRouter(prefix="/api/v1/entregas", tags=["presencia"])


class OtroDocentePresente(BaseModel):
    email: str
    desde: datetime


class PresenciaOut(BaseModel):
    otros: list[OtroDocentePresente]


async def _assert_puede_anunciar(db: AsyncSession, entrega_id: UUID, user: User) -> None:
    entrega = await _get_or_404(db, entrega_id)
    if entrega.student_pseudonym == user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Entrega no existe")
    await _assert_comision_visible(db, entrega, user)


@router.put("/{entrega_id}/presencia", response_model=PresenciaOut)
async def anunciar_presencia(
    entrega_id: UUID,
    user: User = Depends(require_permission("calificacion", "create")),
    db: AsyncSession = Depends(get_db),
) -> PresenciaOut:
    await _assert_puede_anunciar(db, entrega_id, user)
    params = {
        "t": str(user.tenant_id),
        "e": str(entrega_id),
        "u": str(user.id),
        "email": user.email or "",
        "ventana": VENTANA_PRESENCIA_SEGUNDOS,
        "limpieza": LIMPIEZA_PRESENCIA_SEGUNDOS,
    }

    # Sin worker de limpieza: cada aviso borra las filas muy viejas de ESTA
    # entrega, asi la tabla no crece con el tiempo.
    await db.execute(
        text(
            "DELETE FROM presencias_correccion "
            "WHERE entrega_id = :e AND ultimo_aviso < now() - make_interval(secs => :limpieza)"
        ),
        params,
    )
    # `desde` arranca un tramo nuevo si el aviso anterior ya habia vencido.
    await db.execute(
        text(
            "INSERT INTO presencias_correccion "
            "(tenant_id, entrega_id, user_id, email, desde, ultimo_aviso) "
            "VALUES (:t, :e, :u, :email, now(), now()) "
            "ON CONFLICT (entrega_id, user_id) DO UPDATE SET "
            "  email = EXCLUDED.email, "
            "  desde = CASE "
            "    WHEN presencias_correccion.ultimo_aviso "
            "         < now() - make_interval(secs => :ventana) THEN now() "
            "    ELSE presencias_correccion.desde END, "
            "  ultimo_aviso = now()"
        ),
        params,
    )
    filas = (
        await db.execute(
            text(
                "SELECT email, desde FROM presencias_correccion "
                "WHERE entrega_id = :e AND user_id <> :u "
                "  AND ultimo_aviso >= now() - make_interval(secs => :ventana) "
                "ORDER BY desde"
            ),
            params,
        )
    ).all()
    return PresenciaOut(otros=[OtroDocentePresente(email=f[0], desde=f[1]) for f in filas])


@router.delete("/{entrega_id}/presencia", status_code=status.HTTP_204_NO_CONTENT)
async def retirar_presencia(
    entrega_id: UUID,
    user: User = Depends(require_permission("calificacion", "create")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    # Sin chequeo de acceso a la entrega: solo borra la fila PROPIA (filtra por
    # user_id del gateway), y responder 204 siempre no revela nada.
    await db.execute(
        text("DELETE FROM presencias_correccion WHERE entrega_id = :e AND user_id = :u"),
        {"e": str(entrega_id), "u": str(user.id)},
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
