"""Service de Comisión.

Valida que el período esté abierto antes de crear, que la materia
pertenezca al tenant del user, y emite ComisionCreada al bus.
"""

from __future__ import annotations

import builtins
import secrets
from datetime import date, datetime, timedelta, timezone
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# Alfabeto sin caracteres ambiguos (O/0, I/1/L) para que el código sea fácil
# de dictar/copiar. 6 chars => ~887M combinaciones, colisión despreciable.
_INVITE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


# Estado de una inscripción dada de baja por el staff. La salida del propio
# alumno no lo usa: deja el estado que tenía.
ESTADO_BAJA_POR_STAFF = "baja"

# Estados de una inscripción que el canje del código no pisa al reactivarla.
ESTADOS_QUE_SE_CONSERVAN = frozenset({"aprobado", "desaprobado"})

try:
    _ZONA_ARGENTINA: timezone | ZoneInfo = ZoneInfo("America/Argentina/Buenos_Aires")
except ZoneInfoNotFoundError:  # pragma: no cover - depende de la imagen
    _ZONA_ARGENTINA = timezone(timedelta(hours=-3))


def hoy_argentina() -> date:
    """La fecha de hoy en Argentina, que es con la que se cargan los períodos."""
    return datetime.now(_ZONA_ARGENTINA).date()


def _generate_invite_code() -> str:
    return "".join(secrets.choice(_INVITE_ALPHABET) for _ in range(6))


from fastapi import HTTPException, status
from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from academic_service.auth.dependencies import User
from academic_service.models import AuditLog, Comision, Inscripcion, Periodo, UsuarioComision
from academic_service.repositories import (
    ComisionRepository,
    InscripcionRepository,
    MateriaRepository,
    PeriodoRepository,
    UsuarioComisionRepository,
)
from academic_service.schemas.comision import (
    ComisionCreate,
    ComisionUpdate,
    PeriodoCreate,
    PeriodoUpdate,
)
from academic_service.schemas.inscripcion import InscripcionCreateIndividual
from academic_service.schemas.usuario_comision import UsuarioComisionCreate

# Roles con vista total del tenant (no se les exige membresia de comision).
OVERSIGHT_ROLES: frozenset[str] = frozenset({"superadmin", "docente_admin"})

# Cuentas de servicio internas (caller servicio-a-servicio via api-gateway).
# El tutor-service valida la TareaPractica al abrir un episodio y NO es
# docente ni alumno de la comision: se lo exime del gate de membresia.
SERVICE_ROLES: frozenset[str] = frozenset({"tutor_service"})


def asignacion_vigente() -> ColumnElement[bool]:
    """Condición de una fila de `usuarios_comision` que todavía vale.

    Es el mismo criterio que `platform_contracts.academic.membresia`
    (`ASIGNACION_VIGENTE_SQL`), que usan los demás servicios en SQL: no borrada
    y con `fecha_hasta` nula o no vencida. Toda consulta de este servicio que
    use `usuarios_comision` para autorizar la incluye; la excepción es la baja
    que hace un administrador (`remove_docente`), que tiene que poder borrar
    también una asignación vencida.
    """
    return and_(
        UsuarioComision.deleted_at.is_(None),
        or_(
            UsuarioComision.fecha_hasta.is_(None),
            UsuarioComision.fecha_hasta >= func.current_date(),
        ),
    )


async def comisiones_del_usuario(session: AsyncSession, user_id: UUID) -> set[UUID]:
    """comision_ids donde `user_id` es staff (docente/JTP/auxiliar) vigente."""
    rows = await session.execute(
        select(UsuarioComision.comision_id).where(
            UsuarioComision.user_id == user_id,
            asignacion_vigente(),
        )
    )
    return {r[0] for r in rows.all()}


async def tiene_asignacion_vigente(session: AsyncSession, user_id: UUID) -> bool:
    """True si `user_id` es staff vigente de al menos una comisión.

    Mismo criterio que `comisiones_del_usuario` (cualquier rol de staff:
    titular, adjunto, jtp, ayudante, corrector), sin traer la lista. Lo usa la
    ruta interna con la que el api-gateway decide si emite el rol `docente`
    (ANV5-AUTH-001).
    """
    fila = await session.execute(
        select(UsuarioComision.id)
        .where(
            UsuarioComision.user_id == user_id,
            asignacion_vigente(),
        )
        .limit(1)
    )
    return fila.first() is not None


async def assert_comision_member(session: AsyncSession, user: User, comision_id: UUID) -> None:
    """Lanza 403 si `user` no es staff de `comision_id`.

    El aislamiento entre docentes NO lo da la RLS (en prod todos comparten
    un tenant fijo); lo da la asignacion `usuarios_comision`. Los roles
    oversight (superadmin/docente_admin) ven todo el tenant.
    Ver el plan de filtrado del panel docente (2026-06-01, retirado).

    SOLO para endpoints de gestion docente (escritura). Para lecturas que
    tambien consumen alumnos (unidades, TPs publicadas) usar
    `assert_comision_access`, que ademas acepta estudiantes inscriptos.
    """
    if user.roles & OVERSIGHT_ROLES:
        return
    ids = await comisiones_del_usuario(session, user.id)
    if comision_id not in ids:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tenes acceso a esta comision (no sos docente asignado).",
        )


async def materias_del_usuario(session: AsyncSession, user_id: UUID) -> set[UUID]:
    """materia_ids de las comisiones donde `user_id` es staff vigente."""
    rows = await session.execute(
        select(Comision.materia_id)
        .join(UsuarioComision, UsuarioComision.comision_id == Comision.id)
        .where(
            UsuarioComision.user_id == user_id,
            asignacion_vigente(),
            Comision.deleted_at.is_(None),
        )
    )
    return {r[0] for r in rows.all()}


async def assert_staff_de_materia(
    session: AsyncSession, user: User, materia_id: UUID | None
) -> None:
    """Lanza 403 si `user` no es staff de alguna comision de `materia_id`.

    Gate de ESCRITURA para lo que cuelga de la materia y no de una comision:
    el banco de ejercicios y los templates de TP. Hasta el 2026-12-21 esas
    escrituras solo pasaban por Casbin, y el rol `docente` lo trae toda cuenta
    de Clerk: cualquier alumno podia reescribir los `test_cases` de un
    ejercicio (ANV5-AUTHZ-001).

    Con `materia_id=None` (un ejercicio puede no tener materia) alcanza con ser
    staff de alguna comision cualquiera: no hay materia contra la cual
    comparar, pero sigue sin alcanzar el rol.

    Mira la materia y no el periodo a proposito: un docente prepara el template
    del cuatrimestre siguiente antes de que le asignen esa comision.

    Los roles oversight (superadmin/docente_admin) pasan sin consultar.
    """
    if user.roles & OVERSIGHT_ROLES:
        return
    materias = await materias_del_usuario(session, user.id)
    if materia_id is None:
        if materias:
            return
    elif materia_id in materias:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="No tenes acceso: no sos docente de una comision de esta materia.",
    )


async def comisiones_inscriptas_del_usuario(session: AsyncSession, user_id: UUID) -> set[UUID]:
    """comision_ids donde `user_id` es estudiante con inscripcion vigente.

    Paridad con `/materias/mias`: solo los estados que el alumno ve en su
    lista (`activa`/`cursando`). Mismo criterio = "si la materia te aparece
    en tu listado, podes entrar a sus unidades y TPs publicadas".
    """
    rows = await session.execute(
        select(Inscripcion.comision_id).where(
            Inscripcion.student_pseudonym == user_id,
            Inscripcion.estado.in_(("activa", "cursando")),
            Inscripcion.deleted_at.is_(None),
        )
    )
    return {r[0] for r in rows.all()}


async def assert_comision_access(session: AsyncSession, user: User, comision_id: UUID) -> bool:
    """Lanza 403 si `user` no es staff NI estudiante inscripto de la comision.

    Gate de LECTURA para recursos que consumen tanto docentes (web-teacher)
    como alumnos (web-student): unidades y TPs publicadas. El aislamiento
    docente sigue siendo `usuarios_comision`; el de alumnos es
    `inscripciones`. Para escritura/gestion docente usar
    `assert_comision_member`.

    Devuelve `True` si el caller es staff/oversight (puede ver borradores),
    `False` si es alumno inscripto (acceso de solo-lectura a lo publicado).
    """
    if user.roles & SERVICE_ROLES:
        return True
    if user.roles & OVERSIGHT_ROLES:
        return True
    if comision_id in await comisiones_del_usuario(session, user.id):
        return True
    if comision_id in await comisiones_inscriptas_del_usuario(session, user.id):
        return False
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="No tenes acceso a esta comision.",
    )


class PeriodoService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = PeriodoRepository(session)
        self.comisiones = ComisionRepository(session)

    async def _find_overlapping(
        self,
        fecha_inicio: date,
        fecha_fin: date,
        exclude_id: UUID | None = None,
    ) -> list[Periodo]:
        """Busca periodos soft-non-deleted que se solapen con el rango dado.

        Dos rangos [A.inicio, A.fin] y [B.inicio, B.fin] se solapan sii
        `A.inicio <= B.fin AND A.fin >= B.inicio`. Los adyacentes
        (A.fin == B.inicio) NO se consideran overlap — se usa `<` estricto
        en los extremos (A.inicio < B.fin AND A.fin > B.inicio) para
        permitir que el cierre de un periodo coincida con el inicio del
        siguiente.

        Respeta RLS: el tenant se aplica automáticamente vía
        `SET LOCAL app.current_tenant` en la sesión.
        """
        stmt = select(Periodo).where(
            and_(
                Periodo.deleted_at.is_(None),
                Periodo.fecha_inicio < fecha_fin,
                Periodo.fecha_fin > fecha_inicio,
            )
        )
        if exclude_id is not None:
            stmt = stmt.where(Periodo.id != exclude_id)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def create(self, data: PeriodoCreate, user: User) -> Periodo:
        overlapping = await self._find_overlapping(data.fecha_inicio, data.fecha_fin)
        if overlapping:
            codigos = ", ".join(p.codigo for p in overlapping)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(f"Las fechas solapan con periodo(s) existente(s): [{codigos}]"),
            )

        new_id = uuid4()
        periodo = await self.repo.create(
            {
                "id": new_id,
                "tenant_id": user.tenant_id,
                "codigo": data.codigo,
                "nombre": data.nombre,
                "fecha_inicio": data.fecha_inicio,
                "fecha_fin": data.fecha_fin,
                "estado": data.estado,
            }
        )
        audit = AuditLog(
            tenant_id=user.tenant_id,
            user_id=user.id,
            action="periodo.create",
            resource_type="periodo",
            resource_id=new_id,
            changes={"after": data.model_dump(mode="json")},
        )
        self.session.add(audit)
        await self.session.flush()
        return periodo

    async def list(self, limit: int = 50, cursor: UUID | None = None) -> list[Periodo]:
        return await self.repo.list(limit=limit, cursor=cursor)

    async def get(self, id_: UUID) -> Periodo:
        return await self.repo.get_or_404(id_)

    async def update(self, id_: UUID, data: PeriodoUpdate, user: User) -> Periodo:
        """Update parcial de periodo.

        Reglas:
        - Si el periodo ya está `cerrado`, no se permite ningún cambio
          (409 Conflict). El cierre es one-way para preservar el
          invariante CTR ("el CTR se sella al cierre del ciclo").
        - La transición `cerrado → abierto` NO está permitida (409).
        - `abierto → cerrado` OK.
        - `fecha_fin > fecha_inicio` si ambos están presentes (ya
          validado por el schema, pero además chequeamos contra los
          valores persistidos cuando solo uno está en el payload).
        - Emite audit log `periodo.update` (RN-016) con los campos
          modificados.
        """
        obj = await self.repo.get_or_404(id_)

        changes = data.model_dump(exclude_unset=True, exclude_none=True)

        # Si el periodo está cerrado, está frozen: no se puede editar nada.
        if obj.estado == "cerrado":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Periodo cerrado, no se puede modificar. "
                    "Si necesitás trazabilidad de un cambio, usá el audit log."
                ),
            )

        # Transición de estado: cerrado → abierto NO permitida.
        new_estado = changes.get("estado")
        if new_estado == "abierto" and obj.estado != "abierto":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "No se puede reabrir un periodo cerrado — "
                    "usar audit log si se necesita trazabilidad"
                ),
            )

        # Validar fecha_fin > fecha_inicio contra valores persistidos
        # cuando solo uno viene en el payload.
        new_inicio = changes.get("fecha_inicio", obj.fecha_inicio)
        new_fin = changes.get("fecha_fin", obj.fecha_fin)
        if new_fin <= new_inicio:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="fecha_fin debe ser posterior a fecha_inicio",
            )

        # Overlap check: si el PATCH toca fechas, verificar que no pisen
        # a otros periodos del tenant (excluyendo el propio).
        if "fecha_inicio" in changes or "fecha_fin" in changes:
            overlapping = await self._find_overlapping(new_inicio, new_fin, exclude_id=obj.id)
            if overlapping:
                codigos = ", ".join(p.codigo for p in overlapping)
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(f"Las fechas solapan con periodo(s) existente(s): [{codigos}]"),
                )

        for k, v in changes.items():
            setattr(obj, k, v)

        audit = AuditLog(
            tenant_id=obj.tenant_id,
            user_id=user.id,
            action="periodo.update",
            resource_type="periodo",
            resource_id=id_,
            changes={"after": changes},
        )
        self.session.add(audit)
        await self.session.flush()
        await self.session.refresh(obj)
        return obj

    async def soft_delete(self, id_: UUID, user: User) -> Periodo:
        comisiones_activas = await self.comisiones.count(filters={"periodo_id": id_})
        if comisiones_activas > 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Periodo tiene {comisiones_activas} comisiones activas",
            )

        obj = await self.repo.soft_delete(id_)
        audit = AuditLog(
            tenant_id=obj.tenant_id,
            user_id=user.id,
            action="periodo.delete",
            resource_type="periodo",
            resource_id=id_,
            changes={"soft_delete": True},
        )
        self.session.add(audit)
        await self.session.flush()
        return obj


class ComisionService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = ComisionRepository(session)
        self.materias = MateriaRepository(session)
        self.periodos = PeriodoRepository(session)
        self.inscripciones = InscripcionRepository(session)
        self.usuarios_comision = UsuarioComisionRepository(session)

    async def create(self, data: ComisionCreate, user: User) -> Comision:
        # 1. Validar que la materia existe (RLS la filtra por tenant)
        materia = await self.materias.get_or_404(data.materia_id)

        # 2. Validar que el periodo está abierto
        periodo = await self.periodos.get_or_404(data.periodo_id)
        if periodo.estado != "abierto":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"No se pueden crear comisiones en el periodo '{periodo.codigo}' (estado: {periodo.estado})",
            )

        # 3. Crear
        new_id = uuid4()
        comision = await self.repo.create(
            {
                "id": new_id,
                "tenant_id": user.tenant_id,
                "materia_id": materia.id,
                "periodo_id": periodo.id,
                "codigo": data.codigo,
                "nombre": data.nombre,
                "cupo_maximo": data.cupo_maximo,
                "horario": data.horario,
                "ai_budget_monthly_usd": data.ai_budget_monthly_usd,
                # Código de invitación auto-generado: los alumnos lo usan para
                # inscribirse (POST /comisiones/join). Sin esto la comisión
                # quedaba sin código y nadie podía sumarse.
                "invite_code": _generate_invite_code(),
            }
        )

        audit = AuditLog(
            tenant_id=user.tenant_id,
            user_id=user.id,
            action="comision.create",
            resource_type="comision",
            resource_id=new_id,
            changes={"after": data.model_dump(mode="json")},
        )
        self.session.add(audit)
        await self.session.flush()

        # DEFERRED F3: publish ComisionCreada event al bus (Redis Streams).
        # Requiere event_bus client + contrato del evento en platform-contracts.
        return comision

    async def update(self, id_: UUID, data: ComisionUpdate, user: User) -> Comision:
        obj = await self.repo.get_or_404(id_)
        changes = data.model_dump(exclude_unset=True, exclude_none=True)
        for k, v in changes.items():
            setattr(obj, k, v)

        audit = AuditLog(
            tenant_id=obj.tenant_id,
            user_id=user.id,
            action="comision.update",
            resource_type="comision",
            resource_id=id_,
            changes={"after": changes},
        )
        self.session.add(audit)
        await self.session.flush()
        await self.session.refresh(obj)
        return obj

    async def soft_delete(self, id_: UUID, user: User) -> Comision:
        inscripciones_activas = await self.inscripciones.count(filters={"comision_id": id_})
        if inscripciones_activas > 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Comisión tiene {inscripciones_activas} inscripciones activas",
            )

        obj = await self.repo.soft_delete(id_)
        audit = AuditLog(
            tenant_id=obj.tenant_id,
            user_id=user.id,
            action="comision.delete",
            resource_type="comision",
            resource_id=id_,
            changes={"soft_delete": True},
        )
        self.session.add(audit)
        await self.session.flush()
        return obj

    async def get(self, id_: UUID) -> Comision:
        return await self.repo.get_or_404(id_)

    # ── Campus (HU-033) ────────────────────────────────────────────────

    async def obtener_bienvenida(self, comision_id: UUID, user: User) -> str | None:
        """Bienvenida HTML del campus.

        Lectura: staff de la comision (u oversight) y alumno inscripto
        (HU-035, el alumno la ve en su curso). Escribirla sigue siendo solo
        del staff (`actualizar_bienvenida`, gate `assert_comision_member`).
        """
        await assert_comision_access(self.session, user, comision_id)
        obj = await self.repo.get_or_404(comision_id)
        return obj.bienvenida_html

    async def actualizar_bienvenida(
        self, comision_id: UUID, html: str | None, user: User
    ) -> Comision:
        """Guarda la bienvenida HTML del campus.

        Mismo gate que las unidades: membresia ANTES de tocar nada (un docente
        ajeno o un estudiante reciben 403 sin confirmar que la comision
        existe). El HTML se guarda tal cual; aislarlo es tarea de quien lo
        muestra (`HtmlAislado` en `@platform/ui`).
        """
        await assert_comision_member(self.session, user, comision_id)
        obj = await self.repo.get_or_404(comision_id)
        obj.bienvenida_html = html

        audit = AuditLog(
            tenant_id=obj.tenant_id,
            user_id=user.id,
            action="comision.bienvenida.update",
            resource_type="comision",
            resource_id=comision_id,
            # Solo el largo: el HTML puede pesar hasta 512 KB.
            changes={"bienvenida_html_chars": len(html) if html is not None else None},
        )
        self.session.add(audit)
        await self.session.flush()
        return obj

    async def rotar_invite_code(self, comision_id: UUID, user: User) -> Comision:
        """Reemplaza el código de invitación de la comisión por uno nuevo.

        El anterior deja de servir en el acto: es la forma de cortar un código
        que se difundió de más. Quien ya está inscripto no se ve afectado.

        Mismo gate que la bienvenida: membresía ANTES de tocar nada (staff de
        ESTA comisión o supervisión; un docente ajeno o un estudiante reciben
        403 sin confirmar que la comisión existe).
        """
        await assert_comision_member(self.session, user, comision_id)
        obj = await self.repo.get_or_404(comision_id)
        obj.invite_code = await self._codigo_libre()

        self.session.add(
            AuditLog(
                tenant_id=obj.tenant_id,
                user_id=user.id,
                action="comision.invite_code_rotated",
                resource_type="comision",
                resource_id=comision_id,
                # Sin los códigos: el registro de auditoría lo lee más gente que
                # la que puede ver el código.
                changes={"invite_code_rotated": True},
            )
        )
        await self.session.flush()
        return obj

    async def _codigo_libre(self) -> str:
        """Un código que no usa ninguna comisión del tenant.

        `invite_code` es UNIQUE: se comprueba antes para no dejar la sesión
        rota por un choque (improbable: ~887 millones de combinaciones).
        """
        for _ in range(5):
            codigo = _generate_invite_code()
            en_uso = (
                await self.session.execute(
                    select(Comision.id).where(Comision.invite_code == codigo)
                )
            ).scalar_one_or_none()
            if en_uso is None:
                return codigo
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No se pudo generar un código nuevo. Probá de nuevo.",
        )

    async def list(
        self,
        limit: int = 50,
        cursor: UUID | None = None,
        materia_id: UUID | None = None,
        periodo_id: UUID | None = None,
    ) -> builtins.list[Comision]:
        filters: dict = {}
        if materia_id:
            filters["materia_id"] = materia_id
        if periodo_id:
            filters["periodo_id"] = periodo_id
        return await self.repo.list(limit=limit, cursor=cursor, filters=filters)

    # ── Docentes de comision ───────────────────────────────────────────

    async def list_docentes(self, comision_id: UUID) -> builtins.list[UsuarioComision]:
        """Devuelve los docentes no borrados de una comisión, vigentes o no.

        Es el listado con el que un administrador gestiona las asignaciones
        (web-admin): una asignación vencida tiene que seguir a la vista para
        poder renovarla o darla de baja. Por eso NO filtra por
        `asignacion_vigente`. Quien use esta lista para AUTORIZAR mira
        `fecha_hasta` de cada fila (el tutor-service lo hace en
        `orden_ejercicios.es_docente_de_la_comision`).
        """
        await self.repo.get_or_404(comision_id)
        stmt = (
            select(UsuarioComision)
            .where(
                UsuarioComision.comision_id == comision_id,
                UsuarioComision.deleted_at.is_(None),
            )
            .order_by(UsuarioComision.id)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def add_docente(
        self, comision_id: UUID, data: UsuarioComisionCreate, user: User
    ) -> UsuarioComision:
        """Crea un UsuarioComision para la comision dada."""
        comision = await self.repo.get_or_404(comision_id)
        uc = UsuarioComision(
            id=uuid4(),
            tenant_id=comision.tenant_id,
            comision_id=comision_id,
            # user_id NULL: el admin asigna por email; la identidad real se
            # vincula en el primer login del docente con Clerk.
            user_id=None,
            email=data.email.strip().lower(),
            rol=data.rol,
            fecha_desde=data.fecha_desde or date.today(),
            fecha_hasta=data.fecha_hasta,
        )
        self.session.add(uc)
        audit = AuditLog(
            tenant_id=comision.tenant_id,
            user_id=user.id,
            action="usuario_comision.create",
            resource_type="usuario_comision",
            resource_id=uc.id,
            changes={"after": data.model_dump(mode="json")},
        )
        self.session.add(audit)
        await self.session.flush()
        await self.session.refresh(uc)
        return uc

    async def remove_docente(self, comision_id: UUID, uc_id: UUID, user: User) -> None:
        """Soft-delete de un UsuarioComision."""
        from academic_service.models.base import utc_now

        stmt = select(UsuarioComision).where(
            UsuarioComision.id == uc_id,
            UsuarioComision.comision_id == comision_id,
            UsuarioComision.deleted_at.is_(None),
        )
        result = await self.session.execute(stmt)
        uc = result.scalar_one_or_none()
        if uc is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Asignacion no encontrada"
            )
        uc.deleted_at = utc_now()
        audit = AuditLog(
            tenant_id=uc.tenant_id,
            user_id=user.id,
            action="usuario_comision.delete",
            resource_type="usuario_comision",
            resource_id=uc_id,
            changes={"soft_delete": True},
        )
        self.session.add(audit)
        await self.session.flush()

    # ── Inscripciones de comision ──────────────────────────────────────

    async def list_inscripciones(
        self,
        comision_id: UUID,
        user: User | None = None,
        is_staff: bool = True,
    ) -> builtins.list[Inscripcion]:
        """Devuelve las inscripciones activas de una comision.

        Filtrado por MEMBRESÍA de comisión (fix QA #10), NO por rol: el
        gateway le infla el rol `docente` a todo alumno, así que filtrar
        por rol era inútil. El caller (ruta) ya resolvió la membresía con
        `assert_comision_access` (que además tira 403 si el caller no
        pertenece a la comisión) y propaga el resultado en `is_staff`:
          - `is_staff=True` (staff/oversight con membresía en
            `usuarios_comision`) → ve todos los pseudonyms.
          - `is_staff=False` (alumno inscripto) → solo ve su propia
            inscripción (`WHERE student_pseudonym = user.id`); si no
            tiene fila propia, response vacío. Cierra el leak de
            pseudonyms entre alumnos.

        `user=None` mantiene compat con callers internos que ya filtraron
        autorización aguas arriba — tratado como staff.
        """
        await self.repo.get_or_404(comision_id)
        stmt = (
            select(Inscripcion)
            .where(
                Inscripcion.comision_id == comision_id,
                Inscripcion.deleted_at.is_(None),
            )
            .order_by(Inscripcion.id)
        )
        if user is not None and not is_staff:
            # Caller no-staff (alumno inscripto) — solo su propia fila
            stmt = stmt.where(Inscripcion.student_pseudonym == user.id)
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def add_inscripcion(
        self, comision_id: UUID, data: InscripcionCreateIndividual, user: User
    ) -> Inscripcion:
        """Inscribe a un alumno en la comisión.

        Si el alumno ya tuvo una inscripción en esta comisión y está borrada
        (salió solo o lo dieron de baja), se reactiva ESA fila con los datos
        del pedido: la UNIQUE (tenant, comision, student_pseudonym) no contempla
        el borrado lógico, e insertar otra chocaba. Es la forma de volver a
        inscribir a quien el staff dio de baja.
        """
        comision = await self.repo.get_or_404(comision_id)
        previa = (
            await self.session.execute(
                select(Inscripcion).where(
                    Inscripcion.comision_id == comision_id,
                    Inscripcion.student_pseudonym == data.student_pseudonym,
                    Inscripcion.deleted_at.is_not(None),
                )
            )
        ).scalar_one_or_none()
        if previa is not None:
            previa.deleted_at = None
            previa.rol = data.rol
            previa.estado = data.estado
            previa.fecha_inscripcion = data.fecha_inscripcion
            previa.nota_final = data.nota_final
            previa.fecha_cierre = data.fecha_cierre
            self.session.add(
                AuditLog(
                    tenant_id=comision.tenant_id,
                    user_id=user.id,
                    action="inscripcion.create",
                    resource_type="inscripcion",
                    resource_id=previa.id,
                    changes={"after": data.model_dump(mode="json"), "reactivada": True},
                )
            )
            await self.session.flush()
            await self.session.refresh(previa)
            return previa
        insc = Inscripcion(
            id=uuid4(),
            tenant_id=comision.tenant_id,
            comision_id=comision_id,
            student_pseudonym=data.student_pseudonym,
            rol=data.rol,
            estado=data.estado,
            fecha_inscripcion=data.fecha_inscripcion,
            nota_final=data.nota_final,
            fecha_cierre=data.fecha_cierre,
        )
        self.session.add(insc)
        audit = AuditLog(
            tenant_id=comision.tenant_id,
            user_id=user.id,
            action="inscripcion.create",
            resource_type="inscripcion",
            resource_id=insc.id,
            changes={"after": data.model_dump(mode="json")},
        )
        self.session.add(audit)
        await self.session.flush()
        await self.session.refresh(insc)
        return insc

    async def join_by_invite_code(self, invite_code: str, user: User) -> Comision:
        """Auto-inscripción de un estudiante usando el invite_code.

        El código se resuelve server-side (nunca se expone el listado de
        invite_codes a los alumnos). RLS filtra por tenant: un código de
        otro tenant no resuelve. Idempotente: si el estudiante ya está
        inscripto, devuelve la comisión sin crear una segunda inscripción.

        El código solo no alcanza. Además:

        - Período: 409 `periodo_cerrado` si el período de la comisión está
          cerrado o ya pasó su `fecha_fin`. Antes de `fecha_inicio` se permite.
        - Cupo: 409 `comision_completa` si las inscripciones vivas ya llegaron
          a `cupo_maximo`. Reactivar una inscripción también ocupa lugar.
        - Baja por staff: 403 `baja_por_docente` si a este alumno lo dieron de
          baja de la comisión (`remove_inscripcion`). La salida propia (HU-096)
          sí se reactiva.

        Quien ya está inscripto recibe la comisión sin pasar por ninguno.
        """
        code = invite_code.strip().upper()
        # `FOR UPDATE` sobre la comisión: los canjes de un mismo código se
        # ordenan, así dos alumnos no cuentan el mismo último lugar.
        stmt = (
            select(Comision)
            .where(
                Comision.invite_code == code,
                Comision.deleted_at.is_(None),
            )
            .with_for_update()
        )
        result = await self.session.execute(stmt)
        comision = result.scalar_one_or_none()
        if comision is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Código de invitación inválido",
            )

        # Sin filtrar `deleted_at`: la UNIQUE (tenant, comision, student_pseudonym)
        # no contempla el borrado lógico, así que quien salió de la comisión
        # (HU-096) vuelve reactivando su fila, no insertando otra.
        existing = await self.session.execute(
            select(Inscripcion).where(
                Inscripcion.comision_id == comision.id,
                Inscripcion.student_pseudonym == user.id,
            )
        )
        previa = existing.scalar_one_or_none()
        if previa is not None and previa.deleted_at is None:
            return comision  # idempotente: ya inscripto
        if previa is not None and previa.estado == ESTADO_BAJA_POR_STAFF:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "baja_por_docente",
                    "message": (
                        "Te dieron de baja de esta comisión. Para volver, pedile a tu "
                        "docente que te inscriba de nuevo."
                    ),
                },
            )
        await self._exigir_periodo_abierto(comision)
        await self._exigir_lugar(comision)

        if previa is not None:
            previa.deleted_at = None
            # Salir y volver no borra un resultado de cursada: quien estaba
            # aprobado o desaprobado lo sigue estando. El resto vuelve a activa.
            if previa.estado not in ESTADOS_QUE_SE_CONSERVAN:
                previa.estado = "activa"
            self.session.add(
                AuditLog(
                    tenant_id=comision.tenant_id,
                    user_id=user.id,
                    action="inscripcion.self_enroll",
                    resource_type="inscripcion",
                    resource_id=previa.id,
                    changes={
                        "invite_code_used": True,
                        "comision_id": str(comision.id),
                        "reactivada": True,
                    },
                )
            )
            await self.session.flush()
            return comision

        insc = Inscripcion(
            id=uuid4(),
            tenant_id=comision.tenant_id,
            comision_id=comision.id,
            student_pseudonym=user.id,
            rol="regular",
            estado="activa",
            fecha_inscripcion=date.today(),
        )
        self.session.add(insc)
        audit = AuditLog(
            tenant_id=comision.tenant_id,
            user_id=user.id,
            action="inscripcion.self_enroll",
            resource_type="inscripcion",
            resource_id=insc.id,
            changes={"invite_code_used": True, "comision_id": str(comision.id)},
        )
        self.session.add(audit)
        await self.session.flush()
        await self.session.refresh(insc)
        return comision

    async def _exigir_periodo_abierto(self, comision: Comision) -> None:
        """409 si el período de la comisión está cerrado o ya terminó."""
        if comision.periodo_id is None:
            return
        periodo = (
            await self.session.execute(select(Periodo).where(Periodo.id == comision.periodo_id))
        ).scalar_one_or_none()
        if periodo is None:
            return
        if periodo.estado == "cerrado" or (
            periodo.fecha_fin is not None and hoy_argentina() > periodo.fecha_fin
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "periodo_cerrado",
                    "message": (
                        "La inscripción a esta comisión ya cerró. Consultá con tu docente."
                    ),
                },
            )

    async def _exigir_lugar(self, comision: Comision) -> None:
        """409 si las inscripciones vivas ya llegaron al cupo de la comisión."""
        if comision.cupo_maximo is None:
            return
        vivas = (
            await self.session.execute(
                select(func.count())
                .select_from(Inscripcion)
                .where(
                    Inscripcion.comision_id == comision.id,
                    Inscripcion.deleted_at.is_(None),
                )
            )
        ).scalar_one_or_none() or 0
        if vivas >= comision.cupo_maximo:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "comision_completa",
                    "message": "La comisión ya no tiene lugar. Consultá con tu docente.",
                },
            )

    async def remove_inscripcion(self, comision_id: UUID, insc_id: UUID, user: User) -> None:
        """Baja de una inscripción hecha por el staff: borrado lógico y marca.

        Además de `deleted_at` deja `estado = "baja"`. Es lo que distingue esta
        baja de la salida del propio alumno (`leave_comision`): el canje del
        código reactiva la segunda y rechaza la primera. Para volver a
        inscribirlo, `add_inscripcion`.
        """
        from academic_service.models.base import utc_now

        stmt = select(Inscripcion).where(
            Inscripcion.id == insc_id,
            Inscripcion.comision_id == comision_id,
            Inscripcion.deleted_at.is_(None),
        )
        result = await self.session.execute(stmt)
        insc = result.scalar_one_or_none()
        if insc is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Inscripcion no encontrada"
            )
        insc.deleted_at = utc_now()
        insc.estado = ESTADO_BAJA_POR_STAFF
        audit = AuditLog(
            tenant_id=insc.tenant_id,
            user_id=user.id,
            action="inscripcion.delete",
            resource_type="inscripcion",
            resource_id=insc_id,
            changes={"soft_delete": True, "estado": ESTADO_BAJA_POR_STAFF},
        )
        self.session.add(audit)
        await self.session.flush()

    async def leave_comision(self, comision_id: UUID, user: User) -> None:
        """El alumno sale de una comisión (HU-096): borrado lógico de SU inscripción.

        Solo la del que llama (`student_pseudonym == user.id`); su trabajo
        (entregas, notas, episodios) no se toca. Volver con el código la
        reactiva (`join_by_invite_code`).
        """
        from academic_service.models.base import utc_now

        result = await self.session.execute(
            select(Inscripcion).where(
                Inscripcion.comision_id == comision_id,
                Inscripcion.student_pseudonym == user.id,
                Inscripcion.deleted_at.is_(None),
            )
        )
        insc = result.scalar_one_or_none()
        if insc is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Inscripcion no encontrada"
            )
        insc.deleted_at = utc_now()
        self.session.add(
            AuditLog(
                tenant_id=insc.tenant_id,
                user_id=user.id,
                action="inscripcion.self_delete",
                resource_type="inscripcion",
                resource_id=insc.id,
                changes={"soft_delete": True},
            )
        )
        await self.session.flush()

    async def list_for_user(
        self,
        user_id: UUID,
        limit: int = 50,
        cursor: UUID | None = None,
    ) -> builtins.list[Comision]:
        """Devuelve las Comisiones donde `user_id` tiene un rol activo.

        Sólo considera asignaciones vigentes (`asignacion_vigente`): no
        borradas y con `fecha_hasta` nula o no vencida. Una comisión con la
        asignación vencida no se lista, porque sus datos ya no se pueden leer.
        `fecha_desde` no se filtra. RLS del tenant aplica automáticamente vía
        `tenant_session()`.
        """
        stmt = (
            select(Comision)
            .join(UsuarioComision, UsuarioComision.comision_id == Comision.id)
            .options(selectinload(Comision.materia))
            .where(
                UsuarioComision.user_id == user_id,
                asignacion_vigente(),
                Comision.deleted_at.is_(None),
            )
        )
        if cursor:
            stmt = stmt.where(Comision.id > cursor)
        stmt = stmt.order_by(Comision.id).limit(limit)
        result = await self.session.execute(stmt)
        return list(result.scalars().unique().all())
