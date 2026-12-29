"""Service del banco de ejercicios reusables (ADR-047).

CRUD de la entidad Ejercicio standalone. Los ejercicios viven en una
biblioteca por tenant — son reusables entre TPs via la tabla intermedia
`tp_ejercicios` (ver `tp_ejercicio_service.py` cuando se implemente).

Versionado: no implementado en este batch — si un docente edita un
ejercicio referenciado por TPs publicadas, la edición se propaga (deuda
diferida del ADR-047). Endpoint PATCH guarda audit log con el cambio
para trazabilidad.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from platform_contracts.academic.ejercicio import (
    EjercicioCreate,
    EjercicioUpdate,
    validar_casos_pseint,
)
from sqlalchemy import or_
from sqlalchemy.ext.asyncio import AsyncSession

from academic_service.auth.dependencies import User
from academic_service.models import AuditLog, Ejercicio
from academic_service.repositories import EjercicioRepository
from academic_service.services.comision_service import assert_staff_de_materia


class EjercicioService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = EjercicioRepository(session)

    async def create(self, data: EjercicioCreate, user: User) -> Ejercicio:
        # El banco se escribe siendo staff de la materia, no con el rol solo:
        # con Clerk el rol `docente` lo trae toda cuenta (ANV5-AUTHZ-001).
        await assert_staff_de_materia(self.session, user, data.materia_id)
        new_id = uuid4()
        payload = data.model_dump(mode="json")
        ejercicio = await self.repo.create(
            {
                "id": new_id,
                "tenant_id": user.tenant_id,
                "created_by": user.id,
                **payload,
            }
        )

        audit = AuditLog(
            tenant_id=user.tenant_id,
            user_id=user.id,
            action="ejercicio.create",
            resource_type="ejercicio",
            resource_id=new_id,
            changes={"after": payload},
        )
        self.session.add(audit)
        await self.session.flush()
        return ejercicio

    async def update(self, id_: UUID, data: EjercicioUpdate, user: User) -> Ejercicio:
        obj = await self.repo.get_or_404(id_)
        # Editar un ejercicio se propaga a las TPs publicadas que lo usan, y
        # sus `test_cases` son los que corre la corrección: lo edita el staff
        # de su materia (ANV5-AUTHZ-001).
        await assert_staff_de_materia(self.session, user, obj.materia_id)
        # Mudarlo de materia pide ser staff también de la de destino: si no,
        # cualquiera lo plantaría en el banco de una materia ajena.
        if "materia_id" in data.model_fields_set and data.materia_id != obj.materia_id:
            await assert_staff_de_materia(self.session, user, data.materia_id)
        changes = data.model_dump(exclude_unset=True, mode="json")
        # HU-058: el schema solo cruza language y test_cases si vienen juntos.
        # Un PATCH con uno solo se cruza contra lo guardado, antes de tocar el objeto.
        try:
            validar_casos_pseint(
                changes.get("language", obj.language),
                changes.get("test_cases", obj.test_cases),
            )
        except ValueError as e:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)
            ) from e
        for k, v in changes.items():
            setattr(obj, k, v)

        audit = AuditLog(
            tenant_id=obj.tenant_id,
            user_id=user.id,
            action="ejercicio.update",
            resource_type="ejercicio",
            resource_id=id_,
            changes={"after": changes},
        )
        self.session.add(audit)
        await self.session.flush()
        await self.session.refresh(obj)
        return obj

    async def soft_delete(self, id_: UUID, user: User) -> Ejercicio:
        # NOTA: el ADR-047 deja como deuda diferida el guard cross-service
        # que verifica que el ejercicio no esté referenciado por TPs
        # publicadas. Hoy el borrado procede sin guard; las filas de
        # tp_ejercicios quedan con FK a un ejercicio soft-deleted. El listado
        # del banco filtra por `deleted_at IS NULL` así que UI no lo ve más,
        # pero el tutor-service podría servir un ejercicio borrado si abre
        # un episodio que ya lo referencia. Mitigación: validar referencias
        # en el service de tp_ejercicios cuando se implemente.
        existente = await self.repo.get_or_404(id_)
        await assert_staff_de_materia(self.session, user, existente.materia_id)
        obj = await self.repo.soft_delete(id_)
        audit = AuditLog(
            tenant_id=obj.tenant_id,
            user_id=user.id,
            action="ejercicio.delete",
            resource_type="ejercicio",
            resource_id=id_,
            changes={"soft_delete": True},
        )
        self.session.add(audit)
        await self.session.flush()
        return obj

    async def get(self, id_: UUID) -> Ejercicio:
        return await self.repo.get_or_404(id_)

    async def list(
        self,
        unidad_tematica: str | None = None,
        dificultad: str | None = None,
        created_by: UUID | None = None,
        created_via_ai: bool | None = None,
        materia_id: UUID | None = None,
        language: str | None = None,
        materias_permitidas: set[UUID] | None = None,
        limit: int = 50,
        cursor: UUID | None = None,
    ) -> list[Ejercicio]:
        """Lista el banco con filtros por igualdad.

        `materias_permitidas` acota el resultado a esas materias más los
        ejercicios sin materia (HU-120); `None` no acota (supervisión y
        cuentas de servicio). Va en la consulta y no después, para que el
        cursor pagine sobre lo visible.
        """
        filters: dict[str, Any] = {}
        if unidad_tematica:
            filters["unidad_tematica"] = unidad_tematica
        if dificultad:
            filters["dificultad"] = dificultad
        if created_by:
            filters["created_by"] = created_by
        if materia_id:
            # Banco por materia (Prog 1, Prog 2, …): la vista del docente se
            # filtra por la materia de su comisión activa.
            filters["materia_id"] = materia_id
        if language:
            # Sin el filtro se devuelven todos los lenguajes: el banco historico
            # es integramente Python y no hay que romper a los callers previos.
            filters["language"] = language
        if created_via_ai is not None:
            filters["created_via_ai"] = created_via_ai
        condiciones = []
        if materias_permitidas is not None:
            condiciones.append(
                or_(
                    Ejercicio.materia_id.in_(materias_permitidas),
                    Ejercicio.materia_id.is_(None),
                )
            )
        return await self.repo.list(
            limit=limit, cursor=cursor, filters=filters, condiciones=condiciones
        )
