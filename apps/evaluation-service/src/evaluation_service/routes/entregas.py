"""Endpoints de Entregas y Calificaciones (tp-entregas-correccion).

Flujo de estado:
  draft -> submitted -> graded -> returned -> (re-submit -> submitted)

Endpoints:
  POST   /api/v1/entregas                      crear draft (idempotente; 403 si falta
                                                la declaración de la unidad, HU-089)
  GET    /api/v1/entregas/declaracion-pendiente ¿falta la declaración? (lo usa el tutor)
  GET    /api/v1/entregas                      listar con filtros
  GET    /api/v1/entregas/conteos              totales por estado (mismo alcance)
  GET    /api/v1/entregas/estado-academico.xlsx Excel de la comisión (HU-115)
  GET    /api/v1/entregas/{id}                 detalle
  POST   /api/v1/entregas/{id}/submit          draft -> submitted + audit tp_entregada
  PATCH  /api/v1/entregas/{id}/ejercicio/{n}   marcar ejercicio completado
  POST   /api/v1/entregas/{id}/calificar       crear calificacion + audit tp_calificada
  PATCH  /api/v1/entregas/{id}/calificacion    re-calificar in-place + audit tp_recalificada (NB-4)
  GET    /api/v1/entregas/{id}/calificacion    leer calificacion
  POST   /api/v1/entregas/{id}/return          graded -> returned
"""

from __future__ import annotations

import copy
import hashlib
import uuid
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Literal, cast
from uuid import UUID

import structlog
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response, status
from fastapi.concurrency import run_in_threadpool
from platform_contracts.academic.membresia import ASIGNACION_VIGENTE_SQL
from sqlalchemy import Table, and_, bindparam, exists, func, not_, select, text
from sqlalchemy import update as sa_update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy.sql.elements import ColumnElement

from evaluation_service.auth import User, get_db, require_permission
from evaluation_service.config import settings
from evaluation_service.models.entregas import Calificacion, Entrega, EntregaArtefacto
from evaluation_service.schemas.entrega import (
    ArtefactoItem,
    ArtefactoOut,
    CalificacionCreate,
    CalificacionOut,
    CalificacionUpdate,
    DeclaracionPendienteOut,
    EntregaArtefactoOut,
    EntregaConteosOut,
    EntregaCreate,
    EntregaListMeta,
    EntregaListResponse,
    EntregaOut,
    EntregaSubmitBody,
    MarkEjercicioBody,
    ReturnEntregaBody,
)
from evaluation_service.services.correccion_ia import es_de_mi_comision
from evaluation_service.services.estado_academico import cargar_estado_academico
from evaluation_service.services.estado_academico_excel import armar_excel
from evaluation_service.services.origen_pruebas import (
    CLAVE_VERIFICACION,
    MOTIVO_CODIGO_NO_ENTREGADO,
    sin_verificar,
)
from evaluation_service.services.verificacion_servidor import (
    headers_del_alumno,
    marcar_pendientes,
    verificar_entrega,
)

router = APIRouter(prefix="/api/v1/entregas", tags=["entregas"])

_DOCENTE_ROLES = frozenset({"superadmin", "docente_admin", "docente", "jtp", "auxiliar"})
_OVERSIGHT_ROLES = frozenset({"superadmin", "docente_admin"})
# Quién puede leer el código de un alumno que no es él mismo. Es el mismo set
# que ve la cola de corrección: leer la entrega es parte de corregirla.
_READ_ARTEFACTO_ROLES = _DOCENTE_ROLES

# HU-089: lo que ve el alumno cuando intenta empezar un TP sin haber hecho la
# declaración «¿Estás listo para el TP?» de su unidad (HU-085). El tutor-service
# devuelve el mismo texto al abrir un episodio.
MENSAJE_DECLARACION_PENDIENTE = (
    "Antes de empezar, completá «¿Estás listo para el TP?» en la Introducción de la unidad."
)

# ── Endpoints de Entregas ─────────────────────────────────────────────────


@router.post("", response_model=EntregaOut, status_code=status.HTTP_201_CREATED)
async def create_entrega(
    data: EntregaCreate,
    response: Response,
    user: User = Depends(require_permission("entrega", "create")),
    db: AsyncSession = Depends(get_db),
) -> EntregaOut:
    """Crea una Entrega en draft (idempotente).

    Si ya existe una entrega para (tarea_practica_id, student_pseudonym)
    de este tenant, devuelve la existente con 200 (no crea duplicado).

    Race condition guard: si dos requests concurrentes pasan el SELECT y
    colisionan en el UNIQUE constraint, el perdedor reintenta el SELECT
    tras rollback del savepoint.

    El `comision_id` del body se valida contra la TP ANTES de mirar si ya
    existe la entrega: un body que declara una comisión que no es la de la TP
    está mal armado, exista o no la entrega, y devolver 200 con la entrega
    buena ante un body inválido esconde el error del cliente.
    """
    log = structlog.get_logger()
    student_id = user.id

    await _assert_comision_de_la_tp(db, data.tarea_practica_id, data.comision_id)

    existing = await _find_existing_entrega(db, data.tarea_practica_id, student_id)
    if existing is not None:
        response.status_code = status.HTTP_200_OK
        return EntregaOut.model_validate(existing)

    # Empezar un TP es del alumno inscripto en su comisión (o del equipo
    # docente, que lo prueba). Va después de mirar la entrega existente: quien
    # ya empezó sigue.
    await _assert_puede_empezar(db, data.tarea_practica_id, data.comision_id, user)

    # HU-089: sin la declaración de la unidad no se EMPIEZA el TP. Va después
    # de mirar la entrega existente a propósito: quien ya empezó sigue (N01).
    unidad_pendiente = await _unidad_con_declaracion_pendiente(
        db, data.tarea_practica_id, student_id
    )
    if unidad_pendiente is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=_detalle_declaracion_pendiente(unidad_pendiente),
        )

    # Sembrar los ejercicios que la TP declara, todos incompletos. Antes esto
    # nacía `[]`, y el submit sólo validaba `if estados:` — con la lista vacía
    # NO validaba nada: entregar sin haber tocado un solo ejercicio pasaba.
    # Sembrado, "falta el ejercicio 2" es un estado detectable en vez del
    # estado inicial de toda entrega.
    esperados = await _ejercicios_esperados(db, data.tarea_practica_id)
    estados_iniciales: list[dict[str, Any]] = [
        {
            "ejercicio_id": e["ejercicio_id"],
            "orden": e["orden"],
            "episode_id": None,
            "completado": False,
            "completed_at": None,
        }
        for e in esperados
    ]

    entrega = Entrega(
        id=uuid.uuid4(),
        tenant_id=user.tenant_id,
        tarea_practica_id=data.tarea_practica_id,
        student_pseudonym=student_id,
        comision_id=data.comision_id,
        estado="draft",
        ejercicio_estados=estados_iniciales,
    )
    try:
        db.add(entrega)
        await db.flush()
    except IntegrityError:
        await db.rollback()
        log.info(
            "entrega_create_race_resolved",
            tp=str(data.tarea_practica_id),
            student=str(student_id),
        )
        # Re-set RLS tenant after rollback (rollback clears SET LOCAL)
        await db.execute(
            text("SELECT set_config('app.current_tenant', :t, true)"),
            {"t": str(user.tenant_id)},
        )
        existing = await _find_existing_entrega(db, data.tarea_practica_id, student_id)
        if existing is not None:
            response.status_code = status.HTTP_200_OK
            return EntregaOut.model_validate(existing)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error inesperado al crear entrega",
        )

    await db.refresh(entrega)
    # Explícito aunque coincide con el del decorador: deja claro en la ruta
    # que el 200 es sólo para la entrega que ya existía.
    response.status_code = status.HTTP_201_CREATED
    return EntregaOut.model_validate(entrega)


@router.get("", response_model=EntregaListResponse)
async def list_entregas(
    tarea_practica_id: UUID | None = None,
    comision_id: UUID | None = None,
    estado: Literal["draft", "submitted", "graded", "returned"] | None = None,
    student_pseudonym: UUID | None = None,
    # true: solo re-entregas (submitted con calificacion vigente); false: el
    # resto. Default plano (no `Query(None)`) para que las llamadas directas
    # a la funcion sin el kwarg no reciban un objeto `Query` truthy.
    reentrega: bool | None = None,
    # HU-022: true pide "mis entregas" aunque el caller sea docente asignado
    # (la vista alumno del interruptor docente/alumno). Fuerza la rama del
    # alumno COMPLETA: filtra por `user.id`, ignora `student_pseudonym` y deja
    # ver el propio draft. Sin el flag nada cambia. Default plano, igual que
    # `reentrega`, por las llamadas directas.
    propias: bool = False,
    cursor: UUID | None = Query(None, description="UUID de la ultima entrega del batch anterior"),
    limit: int = Query(50, ge=1, le=200),
    user: User = Depends(require_permission("entrega", "read")),
    db: AsyncSession = Depends(get_db),
) -> EntregaListResponse:
    """Lista entregas con filtros y paginacion cursor-based.

    Envelope `{data, meta}` donde `meta.cursor_next` es el `id` (UUID) de la
    ultima entrega devuelta — pasarlo como `?cursor=<uuid>&limit=<n>` en la
    siguiente llamada. `null` cuando no hay mas paginas.

    Casbin-scoped:
    - Docente: ve todas en su scope (tenant).
    - Estudiante: solo ve las propias (student_pseudonym = user.id).

    Orden estable por `id` ASC para que el cursor sea determinista.
    """
    conditions = await _condiciones_de_listado(
        db,
        user,
        tarea_practica_id=tarea_practica_id,
        comision_id=comision_id,
        estado=estado,
        student_pseudonym=student_pseudonym,
        reentrega=reentrega,
        propias=propias,
    )

    if cursor is not None:
        conditions.append(Entrega.id > cursor)

    stmt = select(Entrega).where(and_(*conditions)).order_by(Entrega.id.asc()).limit(limit)
    rows = (await db.execute(stmt)).scalars().all()
    # Una sola consulta para TODO el lote (hasta `limit` filas), no una por
    # fila — ver `_tp_metadata`/`_notas_metadata`.
    tp_meta = await _tp_metadata(db, {r.tarea_practica_id for r in rows})
    notas_meta = await _notas_metadata(db, {r.id for r in rows})
    data = [_entrega_out_con_tp(r, tp_meta, notas_meta) for r in rows]
    cursor_next = str(rows[-1].id) if len(rows) == limit else None
    return EntregaListResponse(
        data=data,
        meta=EntregaListMeta(cursor_next=cursor_next, limit=limit),
    )


# Declarada ANTES de `/{entrega_id}` por lo mismo que `/conteos`.
@router.get("/declaracion-pendiente", response_model=DeclaracionPendienteOut)
async def declaracion_pendiente(
    tarea_practica_id: UUID,
    user: User = Depends(require_permission("entrega", "create")),
    db: AsyncSession = Depends(get_db),
) -> DeclaracionPendienteOut:
    """¿A quien llama le falta la declaración de la unidad para empezar este TP?

    HU-089. Lo consulta el tutor-service antes de abrir un episodio, con la
    identidad del alumno. Mismo criterio que `create_entrega`: con entrega
    propia del TP ya empezó y no hay nada pendiente (N01).
    """
    if await _find_existing_entrega(db, tarea_practica_id, user.id) is not None:
        return DeclaracionPendienteOut(pendiente=False, unidad_id=None)
    unidad = await _unidad_con_declaracion_pendiente(db, tarea_practica_id, user.id)
    return DeclaracionPendienteOut(pendiente=unidad is not None, unidad_id=unidad)


# Declarada ANTES de `/{entrega_id}`: FastAPI matchea en orden de registro, y
# con la otra primero "conteos" se intenta parsear como UUID y responde 422.
@router.get("/conteos", response_model=EntregaConteosOut)
async def contar_entregas(
    comision_id: UUID | None = None,
    tarea_practica_id: UUID | None = None,
    user: User = Depends(require_permission("entrega", "read")),
    db: AsyncSession = Depends(get_db),
) -> EntregaConteosOut:
    """Cuantas entregas hay en cada estado, con el MISMO alcance que el listado.

    Sirve a la lista de Correcciones del web-teacher (change
    `correcciones-lista-secciones`): los totales de cada seccion salian de
    contar lo cargado en pantalla, y al filtrar por estado los demas bajaban a 0.

    Una comision ajena no da 403: da todo en 0, igual que el listado devuelve
    una lista vacia. Asi no se distingue "no tiene entregas" de "no es tuya".
    """
    conditions = await _condiciones_de_listado(
        db,
        user,
        tarea_practica_id=tarea_practica_id,
        comision_id=comision_id,
        estado=None,
        student_pseudonym=None,
        reentrega=None,
        propias=False,
        ocultar_draft_sin_estado=False,
    )
    stmt = (
        select(
            Entrega.estado,
            func.count(),
            func.count().filter(_es_reentrega()),
        )
        .where(and_(*conditions))
        .group_by(Entrega.estado)
    )
    totales = EntregaConteosOut()
    for estado, n, n_reentregas in (await db.execute(stmt)).all():
        # Un estado fuera de los cuatro conocidos no se cuela como otro: se
        # ignora (el CHECK de la tabla hoy no lo permite).
        if estado in ("draft", "submitted", "graded", "returned"):
            setattr(totales, estado, n)
        totales.reentregas += n_reentregas
    return totales


def _es_reentrega() -> ColumnElement[bool]:
    """Re-entrega = `submitted` + calificacion vigente (D1 de
    `reentregas-marcadas-en-pendientes`). Una sola definicion para el filtro del
    listado y para el total de `/conteos`: si divergen, el numero de arriba y
    las filas marcadas dejan de coincidir."""
    return and_(
        Entrega.estado == "submitted",
        exists().where(
            Calificacion.entrega_id == Entrega.id,
            Calificacion.deleted_at.is_(None),
        ),
    )


async def _condiciones_de_listado(
    db: AsyncSession,
    user: User,
    *,
    tarea_practica_id: UUID | None,
    comision_id: UUID | None,
    estado: str | None,
    student_pseudonym: UUID | None,
    reentrega: bool | None,
    propias: bool,
    ocultar_draft_sin_estado: bool = True,
) -> list[ColumnElement[bool]]:
    """Las condiciones WHERE de lo que el caller puede ver, con sus filtros.

    La comparten `list_entregas` y `contar_entregas` A PROPOSITO, y no es por
    prolijidad: el alcance (que comisiones ve un docente, cuando un docente se
    degrada a alumno, la rama del alumno) es la parte sensible de este archivo.
    Con dos copias, el dia que alguien endurezca una, la otra queda contando
    entregas que el listado ya no muestra — o peor, revelando cuantas hay en
    una comision ajena. El caso del 02/10 (comentario de abajo) es exactamente
    ese tipo de divergencia entre ramas.

    `ocultar_draft_sin_estado`: el listado sin estado esconde los `draft`
    (NEW-004). `/conteos` cuenta cada estado como si se lo hubiera pedido
    explicito, asi que pasa `False` y agrupa. NO cambia nada mas.
    """
    # Con `propias` la vista alumno no depende del rol: entra como alumno.
    is_docente = not propias and bool(
        user.roles & frozenset({"superadmin", "docente_admin", "docente", "jtp", "auxiliar"})
    )
    is_oversight = not propias and bool(user.roles & frozenset({"superadmin", "docente_admin"}))

    # Las comisiones donde el caller es docente asignado. Se resuelve ACA,
    # antes de la bifurcacion, porque su resultado decide por que rama entra.
    my_comisiones: list[UUID] = []
    if is_docente and not is_oversight:
        rows_c = await db.execute(
            text(
                "SELECT comision_id FROM usuarios_comision "
                f"WHERE user_id = :uid AND {ASIGNACION_VIGENTE_SQL}"
            ),
            {"uid": str(user.id)},
        )
        my_comisiones = [r[0] for r in rows_c.all()]
        if not my_comisiones:
            # SIN COMISIONES ASIGNADAS NO SE ES DOCENTE.
            #
            # EL BUG QUE CIERRA (2026-10-02): un alumno abria "Mis notas" y leia
            # "todavia no entregaste nada" teniendo una entrega corregida con
            # nota 5. Este endpoint devolvia `{"data": []}` y nadie veia un
            # error, porque no habia error — habia una mentira tranquila.
            #
            # La causa es que `clerk_base_roles` reparte "estudiante,docente" a
            # TODO usuario logueado (`api-gateway/config.py`), asi que un alumno
            # real llega con rol `docente`, entraba por la rama de staff,
            # buscaba sus comisiones, no encontraba ninguna, y se iba con la
            # lista vacia sin llegar nunca al filtro de "mis propias entregas".
            #
            # Degradar el rol aca —en vez de parchear la rama de staff— es lo
            # que hace que el caller entre por la rama del alumno COMPLETA, con
            # su semantica: entre otras cosas, ahi SI ve su propio `draft`,
            # cosa que la rama de docente oculta a proposito.
            #
            # NO AMPLIA PERMISOS: la rama del alumno filtra por
            # `student_pseudonym == user.id`. Ve sus propias entregas y nada
            # mas. Un docente real, con comisiones asignadas, no pasa por aca.
            #
            # Lo que distingue a un docente de un alumno es `usuarios_comision`,
            # no el token — lo dice el comentario del propio `clerk_base_roles`.
            # Esta es la tercera cara del mismo defecto en un dia: el mismo rol
            # heredado producia un 403 en `cii-evolution-longitudinal`, y segun
            # el runbook de deploy del 2026-08-28 (retirado) abre de mas en
            # `GET /api/v1/audit/episodes/{id}`. La raiz —que el gateway derive
            # el rol de las tablas— es otra conversacion: el api-gateway hoy no
            # se conecta a ninguna base.
            is_docente = False

    # Anotado explicito: `.is_(None)` infiere `BinaryExpression[bool]`, pero los
    # `.append()` de mas abajo agregan comparaciones `==`/`.in_()` que SQLAlchemy
    # tipa como `ColumnElement[bool]` (el tipo base comun). Sin la anotacion,
    # mypy fija el tipo de la lista al del primer elemento y rechaza el resto.
    conditions: list[ColumnElement[bool]] = [Entrega.deleted_at.is_(None)]

    if tarea_practica_id:
        conditions.append(Entrega.tarea_practica_id == tarea_practica_id)
    if comision_id:
        conditions.append(Entrega.comision_id == comision_id)
    if estado:
        conditions.append(Entrega.estado == estado)
    if reentrega is not None:
        # En SQL y no en Python: la lista pagina con cursor y un recorte
        # posterior daria paginas incompletas (D2). Va ANTES del aislamiento por
        # comision, que se agrega despues sin tocarse.
        es_reentrega = _es_reentrega()
        conditions.append(es_reentrega if reentrega else not_(es_reentrega))

    if is_docente:
        if not is_oversight:
            # Aislamiento por comisión: en prod todos los docentes comparten un
            # tenant fijo, así que la RLS no los separa. Restringimos la cola de
            # corrección a las comisiones donde el docente está asignado
            # (usuarios_comision vive en la misma DB academic_main). Pedir una
            # comisión ajena queda fuera del IN → no se filtra nada de otro
            # docente. Ver el plan de filtrado del panel docente (2026-06-01, retirado).
            #
            # `my_comisiones` se resolvio arriba y aca no puede estar vacia: si
            # lo estuviera, `is_docente` ya seria False y no entrariamos.
            conditions.append(Entrega.comision_id.in_(my_comisiones))
        if student_pseudonym:
            conditions.append(Entrega.student_pseudonym == student_pseudonym)
        # NEW-004 QA: la COLA de correccion del docente NO debe mostrar entregas
        # en 'draft' (el alumno todavia esta trabajando, no entrego). Solo se
        # ocultan si no pidio un estado explicito (puede filtrar estado=draft a
        # proposito). El estudiante SI ve su propio draft (rama else).
        # 2026-06-19: el ocultamiento aplica SOLO a la cola general. Si se pide
        # un `student_pseudonym` concreto es un lookup puntual (ej. reabrir un
        # episodio para que el alumno retome) y ahi SI hay que ver su draft, que
        # es justamente la entrega en curso a resetear.
        if ocultar_draft_sin_estado and not estado and not student_pseudonym:
            conditions.append(Entrega.estado != "draft")
    else:
        conditions.append(Entrega.student_pseudonym == user.id)

    return conditions


# Declarada ANTES de `/{entrega_id}` por lo mismo que `/conteos`.
@router.get("/estado-academico.xlsx")
async def descargar_estado_academico(
    comision_id: UUID,
    user: User = Depends(require_permission("entrega", "read")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Excel de la comisión con el estado académico y las notas para Moodle (HU-115)."""
    await _assert_docente_de_la_comision(db, comision_id, user)
    datos = await cargar_estado_academico(db, comision_id, user.tenant_id)
    if datos is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="La comisión no existe")
    # El día de acá (UTC-3 todo el año), no el del servidor: a las 22 h ya es mañana en UTC.
    hoy = datetime.now(timezone(timedelta(hours=-3))).date()
    # En un hilo: armar el archivo es CPU y frenaría al resto de los pedidos.
    contenido = await run_in_threadpool(armar_excel, datos, hoy)
    structlog.get_logger().info(
        "estado_academico_exportado",
        comision_id=str(comision_id),
        user_id=str(user.id),
        alumnos=len(datos.alumnos),
    )
    return Response(
        content=contenido,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="estado-academico-{hoy:%Y-%m-%d}.xlsx"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/{entrega_id}", response_model=EntregaOut)
async def get_entrega(
    entrega_id: UUID,
    user: User = Depends(require_permission("entrega", "read")),
    db: AsyncSession = Depends(get_db),
) -> EntregaOut:
    entrega = await _get_or_404(db, entrega_id)
    _assert_can_read(entrega, user)
    await _assert_comision_visible(db, entrega, user)
    tp_meta = await _tp_metadata(db, {entrega.tarea_practica_id})
    notas_meta = await _notas_metadata(db, {entrega.id})
    return _entrega_out_con_tp(entrega, tp_meta, notas_meta)


@router.post("/{entrega_id}/submit", response_model=EntregaOut)
async def submit_entrega(
    entrega_id: UUID,
    body: EntregaSubmitBody | None = None,
    user: User = Depends(require_permission("entrega", "create")),
    db: AsyncSession = Depends(get_db),
    # FastAPI lo inyecta por el tipo. El default `None` es para los llamadores
    # directos (tests): sin `background` no se dispara la verificación.
    background: BackgroundTasks = None,  # type: ignore[assignment]
) -> EntregaOut:
    """Transicion draft -> submitted.

    Valida que todos los ejercicios esperados esten completados Y que el
    cliente mande el codigo de cada uno, y lo persiste como artefacto.
    Emite audit log tp_entregada (structlog, no CTR chain).
    """
    # Con los artefactos YA cargados. `Entrega.artefactos` es lazy por
    # default, y tocar una relación no cargada desde una corrutina —fuera de
    # `greenlet_spawn`— tira `MissingGreenlet`, no un lazy load silencioso.
    # Es el único endpoint que la escribe, así que el eager load va acá y no
    # en el modelo: ponerlo en la relación haría que el listado del docente
    # (hasta 200 entregas) se traiga el código de todos los alumnos.
    entrega = await _get_or_404(db, entrega_id, con_artefactos=True, para_escritura=True)
    _assert_can_write(entrega, user)
    await _assert_es_el_dueno(db, entrega, user)

    if entrega.estado == "submitted":
        return EntregaOut.model_validate(entrega)

    if entrega.estado not in ("draft", "returned"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"No se puede enviar una entrega en estado '{entrega.estado}'",
        )

    # Plazo (F18 de HU-014): con la TP vencida el servidor aceptaba la primera
    # entrega igual. Va antes de cualquier escritura, incluida la reconciliación
    # de `ejercicio_estados`, para que un 409 deje la entrega como estaba. Solo
    # aplica a `draft`: una entrega `returned` la reabrió el docente a propósito
    # (pidió corrección) y no tiene otra forma de habilitarla, así que se acepta
    # aunque el plazo haya pasado.
    if entrega.estado == "draft":
        fecha_fin = await _fecha_fin_de_la_tp(db, entrega.tarea_practica_id)
        if fecha_fin is not None and _ya_vencio(fecha_fin):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Venció el plazo de entrega de esta TP.",
            )

    # Los ejercicios que la TP declara HOY. La entrega nace sembrada con
    # ellos, pero una TP puede haber sumado ejercicios después: si nos
    # quedamos con la lista guardada, un ejercicio agregado post-creación
    # nunca sería exigido.
    esperados = await _ejercicios_esperados(db, entrega.tarea_practica_id)
    estados: list[dict[str, Any]] = _reconciliar_estados(
        list(entrega.ejercicio_estados or []), esperados
    )
    entrega.ejercicio_estados = estados

    incompletos = [e for e in estados if not e.get("completado")]
    if incompletos:
        ordenes = sorted(e["orden"] for e in incompletos)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Ejercicios incompletos: {ordenes}. Completa todos antes de entregar.",
        )

    # El código de CADA ejercicio esperado tiene que venir. Aceptar un submit
    # sin código reabre el agujero que este cambio cierra: dejaría entregas
    # `submitted` de las que no se sabe qué se entregó, y esas son
    # indistinguibles de las buenas hasta el momento de corregirlas.
    items = list(body.artefactos) if body is not None else []
    # Devolución parcial (D4): lo que el docente NO pidió corregir conserva su
    # código sellado. Sin marcas `ordenes_a_corregir` son todos (comportamiento
    # de siempre). Solo se conserva lo que tiene artefacto previo.
    conservados = _artefactos_conservados(entrega, ordenes_a_corregir(estados))
    if esperados:
        recibidos = {i.orden for i in items}
        ordenes_esperados = {e["orden"] for e in esperados}
        faltantes = sorted(ordenes_esperados - recibidos - set(conservados))
        if faltantes:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Falta el código de los ejercicios: {faltantes}. "
                    "Abrí cada ejercicio una vez antes de entregar."
                ),
            )
        # Y que no SOBRE ninguno. Un `orden` que la TP no declara se
        # persistiría igual y entraría al hash del conjunto — el docente vería
        # un "Ejercicio 9" inexistente, y la constancia de lo entregado
        # dependería de una fila que ningún `tp_ejercicios` respalda.
        sobrantes = sorted(recibidos - ordenes_esperados)
        if sobrantes:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"La TP no tiene los ejercicios: {sobrantes}.",
            )
    elif not items and entrega.artefactos:
        # Re-entrega monolítica sin código. Dejar pasar movería `submitted_at`
        # conservando el artefacto y el hash del envío anterior: el hash
        # dejaría de certificar el momento que la entrega declara, que es
        # justo la propiedad que esto viene a dar.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="No mandaste código. Abrí el ejercicio antes de volver a entregar.",
        )

    # Un `orden` repetido violaría el UNIQUE recién en el flush, y ahí sale
    # como 500 con stack trace. El resto del endpoint responde 422 a un body
    # mal armado; esto también.
    duplicados = sorted({i.orden for i in items if [x.orden for x in items].count(i.orden) > 1})
    if duplicados:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Hay más de un código para los ejercicios: {duplicados}.",
        )

    items = _fusionar_conservados(entrega, items, conservados, esperados)

    if items:
        await _persistir_artefactos(db, entrega, items, estados, user.tenant_id)

    # ADR-066: se anota qué va a verificar el servidor; la corrida va después
    # de responder.
    pendientes = _anotar_verificacion_pendiente(entrega, estados)

    # La marca `reabierto_por_docente` NO se borra acá: la lista del docente la
    # lee para mostrar "Corrección pedida: ej. 2" sobre la re-entrega (D4). La
    # reescribe la próxima devolución (`_reabrir_ejercicios`), y sólo se consulta
    # en `returned`.

    entrega.estado = "submitted"
    entrega.submitted_at = datetime.now(UTC)
    # Los locales se leen ANTES del refresh: `refresh` expira la relación
    # `artefactos`, y volver a tocarla después sería otro lazy load en async.
    n_artefactos = len(items)
    artefacto_sha256 = entrega.artefacto_sha256
    await db.flush()
    await db.refresh(entrega)

    # Audit log (meta-evento, NO va al CTR chain — ADR-010)
    log = structlog.get_logger()
    episode_ids = [e.get("episode_id") for e in estados if e.get("episode_id")]
    log.info(
        "tp_entregada",
        entrega_id=str(entrega.id),
        tarea_practica_id=str(entrega.tarea_practica_id),
        tenant_id=str(user.tenant_id),
        student_pseudonym=str(entrega.student_pseudonym),
        n_ejercicios=len(estados),
        exercise_episode_ids=episode_ids,
        artefacto_sha256=artefacto_sha256,
        n_artefactos=n_artefactos,
    )

    salida = EntregaOut.model_validate(entrega)
    if pendientes and background is not None:
        await _disparar_verificacion(db, background, entrega, user)
    return salida


def _anotar_verificacion_pendiente(entrega: Entrega, estados: list[dict[str, Any]]) -> bool:
    """Deja en `ejercicio_estados` qué ejercicios va a verificar el servidor (ADR-066).

    Devuelve si quedó alguno pendiente. Con el flag apagado no anota nada y el
    ejercicio conserva el `sin_verificar` del cierre.

    `deepcopy` y reasignar: `_persistir_artefactos` puede haber hecho flush con
    `estados` ya asignado a la columna, y mutar ese mismo objeto no emite el
    UPDATE.
    """
    if not settings.verificacion_servidor_enabled:
        return False
    nuevos = copy.deepcopy(estados)
    pendientes = marcar_pendientes(nuevos, list(entrega.artefactos))
    entrega.ejercicio_estados = nuevos
    return bool(pendientes)


async def _disparar_verificacion(
    db: AsyncSession, background: BackgroundTasks, entrega: Entrega, user: User
) -> None:
    """Registra la verificación en segundo plano, con la entrega ya durable.

    Commit ANTES de registrar la tarea: abre su propia sesión, y sin commit no
    vería los artefactos y esperaría el lock de esta fila para siempre (misma
    regla que `routes/correccion_ia.py`).
    """
    await db.commit()
    background.add_task(
        verificar_entrega,
        tenant_id=entrega.tenant_id,
        entrega_id=entrega.id,
        # La identidad del alumno DUEÑO, no la de quien entrega.
        headers=headers_del_alumno(
            tenant_id=entrega.tenant_id,
            student_pseudonym=entrega.student_pseudonym,
            email=user.email,
        ),
    )


@router.get("/{entrega_id}/artefacto", response_model=EntregaArtefactoOut)
async def get_entrega_artefacto(
    entrega_id: UUID,
    user: User = Depends(require_permission("entrega", "read")),
    db: AsyncSession = Depends(get_db),
) -> EntregaArtefactoOut:
    """Devuelve el código que el alumno entregó.

    El docente sólo puede leer entregas de SUS comisiones. Cuando no puede,
    la respuesta es 404 y no 403: un 403 confirmaría que la entrega existe,
    y con eso el `entrega_id` de una comisión ajena se vuelve un oráculo de
    existencia. Mismo criterio de aislamiento por comisión que el listado.
    """
    entrega = await _get_or_404(db, entrega_id)

    is_owner = entrega.student_pseudonym == user.id
    if not is_owner and not (user.roles & _READ_ARTEFACTO_ROLES):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Entrega no existe")
    await _assert_comision_visible(db, entrega, user)

    artefactos = (
        (
            await db.execute(
                select(EntregaArtefacto)
                .where(EntregaArtefacto.entrega_id == entrega.id)
                .order_by(EntregaArtefacto.orden)
            )
        )
        .scalars()
        .all()
    )

    return EntregaArtefactoOut(
        entrega_id=entrega.id,
        tarea_practica_id=entrega.tarea_practica_id,
        student_pseudonym=entrega.student_pseudonym,
        submitted_at=entrega.submitted_at,
        artefacto_sha256=entrega.artefacto_sha256,
        legacy=entrega.legacy,
        artefactos=[ArtefactoOut.model_validate(a) for a in artefactos],
    )


@router.patch("/{entrega_id}/ejercicio/{orden}", response_model=EntregaOut)
async def mark_ejercicio_completado(
    entrega_id: UUID,
    orden: int,
    body: MarkEjercicioBody | None = None,
    user: User = Depends(require_permission("entrega", "create")),
    db: AsyncSession = Depends(get_db),
) -> EntregaOut:
    """Marca un ejercicio como completado/no-completado (asociado a un episode_id).

    `body.completado` (default True) decide el sentido:
      - True  → marca completado (flujo normal del alumno al cerrar el ejercicio).
      - False → lo des-marca (el alumno reabre el ejercicio para retomarlo, así
                que vuelve a quedar pendiente; desde HU-122 lo llama solo el
                dueño, el docente reabre con `POST /return`). Solo aplica si el ejercicio ya existía; si no
                estaba, es un no-op (no se agrega un estado "incompleto" vacío).
                En `draft` con la TP vencida se rechaza con 409 (HU-020); en
                `returned` se permite aunque haya vencido.

    Si el ejercicio ya existe en ejercicio_estados, lo actualiza.
    Si no existe y se marca completado, lo agrega.

    `pruebas_pasadas`/`pruebas_total` son lo que declara el navegador. Al
    marcar completado, `verificacion_servidor` queda `sin_verificar`: la
    escribe solo el servidor, después del submit (ADR-066). Si el body trae
    esa clave se ignora (el schema no la tiene).
    """
    entrega = await _get_or_404(db, entrega_id, para_escritura=True)
    _assert_can_write(entrega, user)
    await _assert_es_el_dueno(db, entrega, user)

    if entrega.estado not in ("draft", "returned"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"No se puede modificar ejercicios en estado '{entrega.estado}'",
        )

    completado = body.completado if body else True
    episode_id = body.episode_id if body else None
    ejercicio_id = body.ejercicio_id if body else None
    # HU-063: cerrar con pruebas en rojo completa igual; el conteo del último
    # Probar queda guardado para que el docente lo distinga de uno resuelto.
    pruebas = {
        "pruebas_pasadas": body.pruebas_pasadas if body else None,
        "pruebas_total": body.pruebas_total if body else None,
    }

    # Plazo al des-marcar (F20 de HU-020): con la TP vencida, "Volver a abrir"
    # dejaba el ejercicio pendiente y después no se podía abrir el episodio,
    # así que el alumno quedaba trabado sin poder entregar. Solo bloquea
    # des-marcar en `draft`: marcar completado no se toca, y una entrega
    # `returned` la reabrió el docente a propósito (mismo criterio que el
    # submit de HU-016). Va antes de cualquier escritura.
    if not completado and entrega.estado == "draft":
        fecha_fin = await _fecha_fin_de_la_tp(db, entrega.tarea_practica_id)
        if fecha_fin is not None and _ya_vencio(fecha_fin):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Venció el plazo de esta TP: ya no se puede reabrir el ejercicio.",
            )

    # Devolución parcial (D5): el alumno no toca lo que el docente no reabrió,
    # en ningún sentido (des-marcar perdería el estado; marcar pisaría el
    # `episode_id` del intento corregido). En `draft` y en devoluciones sin
    # marcas (legacy) no cambia nada.
    estados_actuales = list(entrega.ejercicio_estados or [])
    if (
        entrega.estado == "returned"
        and any(e.get("reabierto_por_docente") for e in estados_actuales)
        and orden not in ordenes_a_corregir(estados_actuales)
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Tu docente no pidió corregir este ejercicio",
        )

    # ADR-047: match prefiere `ejercicio_id` (UUID estable) sobre `orden`
    # cuando ambos están disponibles. Si a CUALQUIERA de los dos lados le
    # falta el UUID, cae al match por orden — no sólo cuando le falta al
    # estado guardado. Desde que la entrega nace sembrada (con `ejercicio_id`
    # ya cargado), un cliente que marca sin UUID no encontraba nada y
    # appendeaba una fila duplicada para el mismo ejercicio.
    # `deepcopy` y NO `list(...)`: `list()` copia la lista pero comparte los
    # dicts, así que mutarlos acá muta también el valor cargado. Al reasignar,
    # SQLAlchemy compara viejo contra nuevo, los ve iguales (son los mismos
    # objetos, ya mutados) y NO emite el UPDATE. La columna es JSONB plano sin
    # `MutableList`, así que nadie avisa: el flush pasa limpio y el cambio se
    # pierde. Con `deepcopy` el valor nuevo es realmente distinto del viejo.
    estados = copy.deepcopy(list(entrega.ejercicio_estados or []))
    found = False
    for est in estados:
        matches_by_uuid = ejercicio_id is not None and est.get("ejercicio_id") == str(ejercicio_id)
        matches_by_orden = est.get("orden") == orden and (
            est.get("ejercicio_id") is None or ejercicio_id is None
        )
        if matches_by_uuid or matches_by_orden:
            est["completado"] = completado
            est["completed_at"] = datetime.now(UTC).isoformat() if completado else None
            if episode_id:
                # P5 (alumno-ve-entrega-solo-lectura): al reabrir y volver a
                # cerrar, el episodio viejo no se pierde. Se guarda al final
                # de `episodios_anteriores` (sin duplicados) antes de pisarlo,
                # para que el alumno pueda volver a ver cada intento. Va sobre
                # el `deepcopy` de arriba: mutar el dict original no emite UPDATE.
                previo = est.get("episode_id")
                if previo and previo != str(episode_id):
                    anteriores = list(est.get("episodios_anteriores") or [])
                    if previo not in anteriores:
                        anteriores.append(previo)
                    est["episodios_anteriores"] = anteriores
                est["episode_id"] = str(episode_id)
            # Volver a marcar completado (reabrir y cerrar de nuevo) actualiza el
            # conteo; des-marcar no lo toca.
            if completado:
                est.update(pruebas)
                # ADR-066: el conteo de arriba lo declaró el navegador. La
                # verificación del servidor que hubiera era de otro intento, y
                # el código de este todavía no llegó (llega en el submit).
                est[CLAVE_VERIFICACION] = sin_verificar(MOTIVO_CODIGO_NO_ENTREGADO)
            # Backfill `ejercicio_id` si llegó por primera vez en esta llamada
            if ejercicio_id is not None and est.get("ejercicio_id") is None:
                est["ejercicio_id"] = str(ejercicio_id)
            # Actualizar orden si cambió (snapshot del momento de la marca)
            est["orden"] = orden
            found = True
            break

    # Solo agregamos un estado nuevo al MARCAR completado. Des-marcar un ejercicio
    # que no figura es un no-op (no tiene sentido un registro "incompleto" vacío).
    if not found and completado:
        estados.append(
            {
                "ejercicio_id": str(ejercicio_id) if ejercicio_id else None,
                "orden": orden,
                "episode_id": str(episode_id) if episode_id else None,
                "completado": True,
                "completed_at": datetime.now(UTC).isoformat(),
                **pruebas,
                CLAVE_VERIFICACION: sin_verificar(MOTIVO_CODIGO_NO_ENTREGADO),
            }
        )

    entrega.ejercicio_estados = estados
    await db.flush()
    await db.refresh(entrega)
    return EntregaOut.model_validate(entrega)


# ── Endpoints de Calificaciones ───────────────────────────────────────────


def _conflicto_calificacion(code: str, cal: Calificacion) -> HTTPException:
    """409 de calificacion con la nota vigente (change concurrencia-correcciones-docentes).

    `code` es `calificacion_existente` (POST sobre una entrega ya calificada) o
    `calificacion_modificada` (PATCH con una `expected_version` que ya no es la
    vigente). Trae quien la escribio y cuando, para que el front muestre el
    aviso de choque en vez de pisar la nota. `message` conserva un texto
    legible para los clientes que mostraban el `detail` como string.
    """
    vigente = CalificacionOut.model_validate(cal)
    mensajes = {
        "calificacion_existente": "Esta entrega ya tiene una calificacion",
        "calificacion_modificada": (
            "La calificacion cambio desde que la abriste: otra persona la modifico"
        ),
    }
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": code,
            "message": mensajes[code],
            "calificacion": vigente.model_dump(
                mode="json",
                include={
                    "nota_final",
                    "version",
                    "graded_by_email",
                    "graded_at",
                    "updated_at",
                    "feedback_general",
                },
            ),
        },
    )


@router.post(
    "/{entrega_id}/calificar", response_model=CalificacionOut, status_code=status.HTTP_201_CREATED
)
async def calificar_entrega(
    entrega_id: UUID,
    data: CalificacionCreate,
    user: User = Depends(require_permission("calificacion", "create")),
    db: AsyncSession = Depends(get_db),
) -> CalificacionOut:
    """Crea calificacion. Transicion submitted -> graded.

    Solo docentes pueden calificar. Rechaza si no esta en submitted.
    Si ya tiene calificacion responde 409 `calificacion_existente` con la
    calificacion vigente (change concurrencia-correcciones-docentes): el front
    decide con eso si es la nota vieja de una re-entrega o si otro docente
    califico mientras tanto. Ese chequeo va ANTES que el de estado: si otro
    docente ya califico, la entrega quedo en `graded` y un 422 por estado
    escondia el choque detras de un error tecnico.
    Emite audit log tp_calificada (structlog, no CTR chain).
    """
    entrega = await _get_or_404(db, entrega_id, para_escritura=True)
    await _assert_puede_corregir(db, entrega, user)

    existing_stmt = select(Calificacion).where(Calificacion.entrega_id == entrega_id)
    existing_cal = (await db.execute(existing_stmt)).scalar_one_or_none()
    if existing_cal is not None:
        raise _conflicto_calificacion("calificacion_existente", existing_cal)

    if entrega.estado != "submitted":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Solo se puede calificar entregas en 'submitted' (estado actual: '{entrega.estado}')",
        )

    cal = Calificacion(
        id=uuid.uuid4(),
        tenant_id=user.tenant_id,
        entrega_id=entrega_id,
        graded_by=user.id,
        graded_by_email=user.email or None,
        nota_final=data.nota_final,
        feedback_general=data.feedback_general,
        detalle_criterios=[c.model_dump(mode="json") for c in data.detalle_criterios],
        graded_at=datetime.now(UTC),
        version=1,
    )
    db.add(cal)

    entrega.estado = "graded"
    try:
        await db.flush()
    except IntegrityError:
        # Dos docentes calificaron a la vez: los dos pasaron el chequeo de arriba
        # y el UNIQUE(entrega_id) frenó al segundo. Es el mismo choque.
        await db.rollback()
        await db.execute(
            text("SELECT set_config('app.current_tenant', :t, true)"),
            {"t": str(user.tenant_id)},
        )
        ganadora = (await db.execute(existing_stmt)).scalar_one_or_none()
        if ganadora is None:
            raise
        raise _conflicto_calificacion("calificacion_existente", ganadora) from None
    await db.refresh(cal)

    # Audit log (meta-evento, NO va al CTR chain — ADR-010)
    log = structlog.get_logger()
    log.info(
        "tp_calificada",
        entrega_id=str(entrega_id),
        calificacion_id=str(cal.id),
        nota_final=float(data.nota_final),
        graded_by=str(user.id),
        tenant_id=str(user.tenant_id),
    )

    return CalificacionOut.model_validate(cal)


@router.patch("/{entrega_id}/calificacion", response_model=CalificacionOut)
async def recalificar_entrega(
    entrega_id: UUID,
    data: CalificacionUpdate,
    user: User = Depends(require_permission("calificacion", "update")),
    db: AsyncSession = Depends(get_db),
) -> CalificacionOut:
    """Re-califica una entrega actualizando la calificacion existente in-place (NB-4).

    Antes no habia forma de corregir una nota ya puesta: `POST /calificar`
    rechaza con 409 si ya existe calificacion, y el `UNIQUE(entrega_id)`
    bloquea insertar una segunda. Este PATCH resuelve ese bloqueo actualizando
    la MISMA fila (nunca inserta), por lo que el `UNIQUE(entrega_id)` se respeta
    trivialmente.

    Semantica:
    - Solo docentes (require_permission calificacion:update) — el docente sigue
      gobernando la nota; los estudiantes no pueden actualizar calificaciones.
    - Requiere que la calificacion YA exista (si no, 404 → usar POST /calificar
      para la primera). PATCH actualiza, POST crea.
    - Update parcial: solo los campos presentes en el body se tocan.
    - `graded_by` pasa al docente que re-califica (gobierna la nota vigente);
      `graded_at` preserva la primera calificacion, `updated_at` marca esta.
    - Deja la entrega en `graded` (normaliza el caso de una entrega re-enviada
      que quedo en `submitted` con la calificacion vieja adherida — NB-4).
    - Emite audit log `tp_recalificada` (structlog, NO va al CTR chain — ADR-010)
      con la nota anterior y la nueva.
    """
    entrega = await _get_or_404(db, entrega_id, para_escritura=True)
    await _assert_puede_corregir(db, entrega, user)

    stmt = select(Calificacion).where(
        and_(
            Calificacion.entrega_id == entrega_id,
            Calificacion.deleted_at.is_(None),
        )
    )
    cal = (await db.execute(stmt)).scalar_one_or_none()
    if cal is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"No hay calificacion para la entrega {entrega_id}. "
                "Usa POST /calificar para la primera calificacion."
            ),
        )

    updates = data.model_dump(exclude_unset=True)
    # `expected_version` es la condicion del update, no un campo a cambiar.
    updates.pop("expected_version", None)
    if not updates:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Nada para actualizar: envia al menos un campo.",
        )
    if "nota_final" in updates and data.nota_final is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="nota_final no puede ser null.",
        )

    # Concurrencia optimista (change concurrencia-correcciones-docentes, D1):
    # comparar y subir la version en UN solo UPDATE. Bajo READ COMMITTED, si otro
    # docente re-califico en el medio, este UPDATE espera su commit, reevalua el
    # WHERE contra la version nueva y no afecta filas: 409 sin tocar la nota.
    # Sin `expected_version` (clientes viejos) la version sube igual y gana el
    # ultimo, como antes.
    tabla = cast(Table, Calificacion.__table__)
    subir_version = (
        sa_update(tabla)
        .where(tabla.c.id == cal.id)
        .values(version=tabla.c.version + 1)
        .returning(tabla.c.version)
    )
    if data.expected_version is not None:
        subir_version = subir_version.where(tabla.c.version == data.expected_version)
    nueva_version = (await db.execute(subir_version)).scalar_one_or_none()
    # Releer: trae la version nueva (o la vigente, para el 409) y la nota que
    # habia de verdad al momento del UPDATE, no la del SELECT de arriba.
    await db.refresh(cal)
    if nueva_version is None:
        raise _conflicto_calificacion("calificacion_modificada", cal)

    nota_anterior = float(cal.nota_final)

    if "nota_final" in updates:
        # Ya validado arriba (linea ~457): `nota_final in updates` implica acá
        # `data.nota_final is not None`. El guard explícito hace esa garantía
        # visible al type checker (la columna no acepta `Decimal | None`) sin
        # tocar el orden de validacion existente.
        if data.nota_final is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="nota_final no puede ser null.",
            )
        cal.nota_final = data.nota_final
    if "feedback_general" in updates:
        cal.feedback_general = data.feedback_general
    if "detalle_criterios" in updates:
        cal.detalle_criterios = [c.model_dump(mode="json") for c in (data.detalle_criterios or [])]

    now = datetime.now(UTC)
    cal.graded_by = user.id
    cal.graded_by_email = user.email or None
    cal.updated_at = now
    # Normaliza el estado: una re-calificacion deja la entrega calificada.
    # Cubre el caso NB-4 de una entrega re-enviada (returned -> submitted) que
    # quedo en 'submitted' con la calificacion vieja adherida.
    #
    # EXCEPTO si ya esta 'returned': ahi la devolucion es intencional y el alumno
    # tiene la pelota. `submit_entrega` solo acepta 'draft'/'returned', asi que
    # pisarla con 'graded' le contesta 409 cuando intenta re-entregar — o sea que
    # el docente que corrige un TYPO en la nota le traba el TP al alumno, sin
    # enterarse. Y no hay perdida por no normalizar: no existe forma de llegar a
    # `returned` sin una calificacion previa.
    if entrega.estado != "returned":
        entrega.estado = "graded"

    await db.flush()
    await db.refresh(cal)

    # Audit log (meta-evento, NO va al CTR chain — ADR-010)
    log = structlog.get_logger()
    log.info(
        "tp_recalificada",
        entrega_id=str(entrega_id),
        calificacion_id=str(cal.id),
        nota_anterior=nota_anterior,
        nota_nueva=float(cal.nota_final),
        graded_by=str(user.id),
        tenant_id=str(user.tenant_id),
    )

    return CalificacionOut.model_validate(cal)


@router.get("/{entrega_id}/calificacion", response_model=CalificacionOut)
async def get_calificacion(
    entrega_id: UUID,
    user: User = Depends(require_permission("calificacion", "read")),
    db: AsyncSession = Depends(get_db),
) -> CalificacionOut:
    """Lee la calificacion. Docentes ven las de SUS comisiones; estudiantes la suya."""
    entrega = await _get_or_404(db, entrega_id)
    _assert_can_read(entrega, user)
    await _assert_comision_visible(db, entrega, user)

    stmt = select(Calificacion).where(
        and_(
            Calificacion.entrega_id == entrega_id,
            Calificacion.deleted_at.is_(None),
        )
    )
    cal = (await db.execute(stmt)).scalar_one_or_none()
    if cal is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No hay calificacion para la entrega {entrega_id}",
        )
    return CalificacionOut.model_validate(cal)


@router.post("/{entrega_id}/return", response_model=EntregaOut)
async def return_entrega(
    entrega_id: UUID,
    body: ReturnEntregaBody | None = None,
    user: User = Depends(require_permission("calificacion", "create")),
    db: AsyncSession = Depends(get_db),
) -> EntregaOut:
    """Devuelve la entrega al alumno (graded -> returned) y le reabre los ejercicios.

    Las DOS cosas, en la MISMA transaccion. Hasta el 2026-08-31 esto solo
    cambiaba el estado, y ahi el boton "Devolver al estudiante" era una promesa
    vacia: al alumno le aparecia el cartel

        "Devuelta para revisar. Tu docente devolvio la entrega con observaciones."

    y ningun boton para revisar nada, porque `ExerciseListView` gateaba tanto el
    boton de cada ejercicio como el de entregar con `estado === "draft"`. El
    docente podia pasarse semanas devolviendo TP creyendo que llegaban.

    POR QUE ACA Y NO EN EL FRONTEND
    -------------------------------
    La alternativa era que el frontend, al ver `returned`, disparara N llamadas
    al PATCH de ejercicio. Eso hace que "devolver" deje de ser atomico: si la
    tercera de cinco falla —o el docente cierra la pestana— la entrega queda
    `returned` con dos ejercicios abiertos y tres cerrados, un estado que nadie
    diseno y del que no se sale. Aca es una sola transaccion: o vuelve entera o
    no vuelve.

    QUE **NO** SE REABRE: EL EPISODIO
    ---------------------------------
    Se evaluo pasar el episodio de `closed` a `open` y se DESCARTO. Queda
    escrito para que no se vuelva a proponer:

      - `resume_episode` ya devuelve 409 sobre un episodio cerrado, y no es un
        olvido: esta documentado.
      - Cerrar dispara `episodio_cerrado` -> `attestation_producer` (ADR-021).
        El episodio queda sellado y firmado criptograficamente.
      - Reabrirlo dejaria una cadena append-only donde el evento de cierre ya no
        es el ultimo, y una atestacion certificando un estado que dejo de
        existir. Si "cerrado" se puede deshacer, cerrado no significa nada — y
        esa irreversibilidad es la premisa de la tesis, no un detalle tecnico.

    Lo que se reabre es el EJERCICIO, que es otra cosa: `completado` es un flag
    de progreso en la entrega, no un hecho firmado. Y el sistema ya sabe hacer
    lo correcto con el episodio viejo: `openEpisodeAndNavigate` solo retoma
    episodios `paused` u `open`, y ante uno `closed` abre uno NUEVO.

    De yapa, y no es menor: con un episodio nuevo el docente termina viendo los
    DOS intentos, antes y despues de la devolucion, y puede comparar que cambio
    el alumno cuando le senalaron el error. Para una plataforma cuyo producto es
    la traza cognitiva, eso es evidencia del ciclo de correccion.
    """
    entrega = await _get_or_404(db, entrega_id, para_escritura=True)
    await _assert_puede_corregir(db, entrega, user)

    if entrega.estado != "graded":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Solo se puede devolver una entrega en 'graded' (estado: '{entrega.estado}')",
        )

    # "Pedir corrección": `ordenes` opcional. Sin él se reabren todos (compat).
    pedidos = body.ordenes if body is not None else None
    existentes = {e["orden"] for e in (entrega.ejercicio_estados or [])}
    if pedidos is not None:
        if not pedidos:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Elegí al menos un ejercicio para pedir corrección.",
            )
        if len(set(pedidos)) != len(pedidos):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Hay ejercicios repetidos en la lista.",
            )
        inexistentes = sorted(set(pedidos) - existentes)
        if inexistentes:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"La entrega no tiene los ejercicios: {inexistentes}.",
            )

    entrega.estado = "returned"
    entrega.ejercicio_estados = _reabrir_ejercicios(entrega.ejercicio_estados, pedidos)
    await db.flush()
    await db.refresh(entrega)

    # Audit log (meta-evento, NO va al CTR chain — ADR-010)
    structlog.get_logger().info(
        "tp_correccion_pedida",
        entrega_id=str(entrega.id),
        tenant_id=str(entrega.tenant_id),
        ordenes=sorted(pedidos) if pedidos is not None else sorted(existentes),
        parcial=pedidos is not None and set(pedidos) != existentes,
    )
    return EntregaOut.model_validate(entrega)


# ── Helpers privados ──────────────────────────────────────────────────────


def _artefactos_conservados(entrega: Entrega, a_corregir: set[int]) -> dict[int, ArtefactoItem]:
    """El código sellado de lo que el docente NO pidió corregir (D4)."""
    return {
        a.orden: ArtefactoItem(
            orden=a.orden,
            ejercicio_id=a.ejercicio_id,
            episode_id=a.episode_id,
            codigo=a.codigo,
            language=a.language,
        )
        for a in (entrega.artefactos or [])
        if a.orden not in a_corregir
    }


def _fusionar_conservados(
    entrega: Entrega,
    items: list[ArtefactoItem],
    conservados: dict[int, ArtefactoItem],
    esperados: list[dict[str, Any]],
) -> list[ArtefactoItem]:
    """Lo que manda el cliente para un `orden` conservado se ignora (se loguea)."""
    if not conservados:
        return items
    ignorados = sorted(i.orden for i in items if i.orden in conservados)
    if ignorados:
        structlog.get_logger().info(
            "tp_resubmit_codigo_ignorado", entrega_id=str(entrega.id), ordenes=ignorados
        )
    # Solo los esperados: un conservado de un `orden` que la TP ya no declara
    # no se arrastra.
    vigentes = {e["orden"] for e in esperados} if esperados else set(conservados)
    nuevos = [i for i in items if i.orden not in conservados]
    return nuevos + [c for o, c in conservados.items() if o in vigentes]


def ordenes_a_corregir(estados: list[dict[str, Any]] | None) -> set[int]:
    """Los `orden` que el alumno tiene que rehacer en una entrega devuelta.

    Única definición del alcance de una devolución (D3). Si algún ejercicio
    lleva `reabierto_por_docente=True`, son esos. Si ninguno lo lleva (entregas
    devueltas antes de este cambio, o devolución total de un cliente viejo), son
    todos: es exactamente el comportamiento de antes.
    """
    estados = list(estados or [])
    marcados = {e["orden"] for e in estados if e.get("reabierto_por_docente")}
    if marcados:
        return marcados
    return {e["orden"] for e in estados}


def _reabrir_ejercicios(
    estados: list[dict[str, Any]] | None, ordenes: list[int] | None = None
) -> list[dict[str, Any]]:
    """Des-marca los ejercicios pedidos (todos si `ordenes` es None) para que el alumno vuelva a entrar.

    Los reabiertos quedan con `reabierto_por_docente=True` y el resto con `False`
    (reescritura explícita: la marca persiste tras el submit, ver D4).

    `deepcopy` y NO `list(...)`: `list()` copia la lista pero comparte los
    dicts, asi que mutarlos aca muta tambien el valor cargado. Al reasignar,
    SQLAlchemy compara viejo contra nuevo, los ve iguales (son los mismos
    objetos, ya mutados) y NO emite el UPDATE. La columna es JSONB plano sin
    `MutableList`, asi que nadie avisa: el flush pasa limpio y el cambio se
    pierde en silencio. Es la misma trampa que ya documenta
    `mark_ejercicio_completado`, y muerde igual.

    `completed_at` se pone en None junto con el flag. Dejarlo con la fecha
    vieja hace que el par diga dos cosas incompatibles —"no completado, el
    martes a las 14:03"— y despues alguien lo lee como si fuera la fecha de
    entrega. Es exactamente lo que hace el PATCH al des-marcar.

    Lo que NO se toca es `episode_id`: apunta al episodio del intento anterior,
    que sigue cerrado, firmado y siendo la evidencia de lo que el alumno hizo
    la primera vez. Se pisa solo cuando el alumno abre el episodio NUEVO, y en
    el medio es lo unico que permite recuperar el codigo del intento viejo.
    """
    reabiertos = copy.deepcopy(list(estados or []))
    for est in reabiertos:
        if ordenes is not None and est["orden"] not in ordenes:
            # La marca se reescribe en TODAS las filas: la de una devolución
            # anterior no puede sobrevivir (ya no se limpia en el submit).
            est["reabierto_por_docente"] = False
            continue
        est["completado"] = False
        est["completed_at"] = None
        est["reabierto_por_docente"] = True
    return reabiertos


async def _ejercicios_esperados(db: AsyncSession, tarea_practica_id: UUID) -> list[dict[str, Any]]:
    """Los ejercicios que la TP declara, en orden.

    `tp_ejercicios` vive en la misma DB (academic_main) pero es propiedad de
    academic-service, así que se lee por SQL y no importando su modelo —
    mismo criterio que la consulta a `usuarios_comision` del listado.

    Esto es la lista ESPERADA. Sin ella, `ejercicio_estados` nace vacío y
    "falta un ejercicio" deja de ser un estado detectable para pasar a ser el
    estado inicial de toda entrega.
    """
    rows = await db.execute(
        text(
            "SELECT orden, ejercicio_id FROM tp_ejercicios "
            "WHERE tarea_practica_id = :tp ORDER BY orden"
        ),
        {"tp": str(tarea_practica_id)},
    )
    return [{"orden": r[0], "ejercicio_id": str(r[1]) if r[1] else None} for r in rows.all()]


async def _fecha_fin_de_la_tp(db: AsyncSession, tarea_practica_id: UUID) -> datetime | None:
    """El `fecha_fin` de la TP, o `None` si no tiene plazo (o no es visible).

    Mismo criterio que `_tp_metadata`: `tareas_practicas` es de academic-service
    pero vive en `academic_main`, así que se lee por SQL crudo sin importar el
    modelo. La columna es `timestamptz` y nullable: sin plazo no hay vencimiento.
    Una TP borrada devuelve `None`; el resto del submit ya la rechaza por otro
    lado (`_assert_comision_visible`).
    """
    rows = await db.execute(
        text("SELECT fecha_fin FROM tareas_practicas WHERE id = :tp AND deleted_at IS NULL"),
        {"tp": str(tarea_practica_id)},
    )
    fila = rows.first()
    if fila is None or fila[0] is None:
        return None
    valor = fila[0]
    return valor if isinstance(valor, datetime) else None


def _ya_vencio(fecha_fin: datetime) -> bool:
    """Compara con UTC. Un `fecha_fin` sin zona (no debería pasar con
    `timestamptz`) se toma como UTC en vez de reventar al comparar."""
    if fecha_fin.tzinfo is None:
        fecha_fin = fecha_fin.replace(tzinfo=UTC)
    return datetime.now(UTC) > fecha_fin


async def _tp_metadata(
    db: AsyncSession, tarea_practica_ids: set[UUID]
) -> dict[UUID, tuple[str, str]]:
    """Código y título de cada TP del lote, en UNA sola consulta.

    `tareas_practicas` es propiedad de academic-service pero vive en la misma
    DB (`academic_main`) — mismo criterio que `_ejercicios_esperados` y
    `_comision_de_la_tp`: se lee por SQL crudo, no importando el modelo
    `TareaPractica`. Se verificó que no es alcanzable: `platform-evaluation-service`
    no depende de `academic-service` en su `pyproject.toml`, así que un import
    cruzado ni siquiera resolvería.

    Un solo `IN` para TODO el lote y no una consulta por fila: `list_entregas`
    devuelve hasta 50 filas, y una consulta por fila serían 51 (N+1).

    Las TPs borradas o inexistentes simplemente no entran al dict devuelto —
    el caller (`_entrega_out_con_tp`) las deja en `None`, no se cae. Opcional
    por diseño: ver `EntregaOut.tarea_codigo`/`tarea_titulo`.
    """
    if not tarea_practica_ids:
        return {}
    stmt = text(
        "SELECT id, codigo, titulo FROM tareas_practicas WHERE id IN :ids AND deleted_at IS NULL"
    ).bindparams(bindparam("ids", expanding=True))
    rows = await db.execute(stmt, {"ids": [str(i) for i in tarea_practica_ids]})
    return {UUID(str(r[0])): (r[1], r[2]) for r in rows.all()}


async def _notas_metadata(
    db: AsyncSession, entrega_ids: set[UUID]
) -> dict[UUID, tuple[Decimal, datetime]]:
    """`nota_final` y `graded_at` de cada entrega del lote, en UNA sola
    consulta.

    A diferencia de `_tp_metadata`, `calificaciones` SÍ es un modelo propio de
    evaluation-service (`models/entregas.py::Calificacion`): no hace falta SQL
    crudo ni el chequeo de alcanzabilidad cruzada — se consulta por ORM. Mismo
    criterio de batching que `_tp_metadata` y por la misma razón: `IN` sobre
    todo el lote, no una consulta por fila (`list_entregas` puede devolver
    hasta 50).

    `graded_at` viaja en el mismo `select` que `nota_final` a propósito: ya
    se está consultando `calificaciones` para la nota, así que la fecha de
    corrección es una columna más del mismo `SELECT`, no una consulta nueva.

    Una entrega sin calificación (`draft`/`submitted`) no tiene fila en
    `calificaciones` — no entra al dict, el caller deja los dos campos en
    `None`.
    """
    if not entrega_ids:
        return {}
    # `deleted_at IS NULL` NO es redundante, y no se saca.
    #
    # Lo senalo la revision de DBA: las otras DOS lecturas de `Calificacion` en
    # este mismo archivo si lo filtran —`get_calificacion` y
    # `recalificar_entrega`— y esta era la unica que no. `Calificacion` hereda
    # `TimestampMixin`, que trae `deleted_at`, y la migracion le crea su propio
    # indice (`ix_calificaciones_deleted_at`).
    #
    # Hoy el filtro no cambia nada: nada en el repo escribe
    # `Calificacion.deleted_at`, asi que no hay soft-delete de calificaciones
    # todavia. Pero la columna y el indice ya estan esperando. El dia que exista,
    # sin este filtro la LISTA le muestra al alumno una nota que el DETALLE
    # (`get_calificacion`) trata como inexistente — la misma discrepancia entre
    # lista y detalle que esta change vino a resolver, al reves.
    stmt = select(Calificacion.entrega_id, Calificacion.nota_final, Calificacion.graded_at).where(
        and_(
            Calificacion.entrega_id.in_(entrega_ids),
            Calificacion.deleted_at.is_(None),
        )
    )
    rows = await db.execute(stmt)
    return {UUID(str(r[0])): (r[1], r[2]) for r in rows.all()}


def _entrega_out_con_tp(
    entrega: Entrega,
    tp_meta: dict[UUID, tuple[str, str]],
    notas_meta: dict[UUID, tuple[Decimal, datetime]],
) -> EntregaOut:
    """`EntregaOut.model_validate` + los campos de TP, nota y fecha de
    corrección resueltos en `tp_meta`/`notas_meta` (ver
    `_tp_metadata`/`_notas_metadata`). Separado de las consultas a propósito:
    el caller decide el tamaño del lote (una entrega en `get_entrega`, hasta
    50 en `list_entregas`) y acá sólo se arma la respuesta.

    El cast a `float` de `nota_final` es explícito acá, no delegado al
    validator del schema: una asignación post-construcción
    (`out.nota_final = ...`) NO dispara `field_validator` sin
    `validate_assignment=True`, que el schema no declara — mismo motivo por
    el que `tarea_codigo`/`tarea_titulo` se asignan ya resueltos y no crudos.
    `graded_at` no necesita cast: es un `datetime` de Python tanto en el
    origen (columna `DateTime` de SQLAlchemy) como en el destino (campo
    `datetime` del schema) — mismo tipo que `submitted_at`/`created_at`.
    """
    out = EntregaOut.model_validate(entrega)
    codigo, titulo = tp_meta.get(entrega.tarea_practica_id, (None, None))
    out.tarea_codigo = codigo
    out.tarea_titulo = titulo
    nota_y_fecha = notas_meta.get(entrega.id)
    if nota_y_fecha is None:
        out.nota_final = None
        out.graded_at = None
    else:
        nota, graded_at = nota_y_fecha
        out.nota_final = float(nota)
        out.graded_at = graded_at
    # D1: `submitted` + calificacion vigente solo se alcanza re-entregando.
    out.es_reentrega = entrega.estado == "submitted" and nota_y_fecha is not None
    return out


async def _comision_de_la_tp(db: AsyncSession, tarea_practica_id: UUID) -> UUID | None:
    """La comisión a la que pertenece la TP, o `None` si la TP no es visible.

    `tareas_practicas` es propiedad de academic-service pero vive en la misma
    DB (`academic_main`), así que se lee por SQL crudo — mismo criterio que
    `_ejercicios_esperados` acá y que `_assert_tp_de_mi_comision` en
    `activeia.py`.

    "No visible" incluye la TP de otro tenant: la tabla tiene RLS y la sesión
    entra con `app.current_tenant` seteado, así que una TP ajena no aparece y
    el caller la trata igual que a una inexistente.

    Y también incluye la TP BORRADA. `tareas_practicas` tiene `deleted_at`
    (soft-delete del academic-service) y esta consulta no lo miraba: una TP que
    el docente había borrado seguía devolviendo su comisión, así que
    `create_entrega` la aceptaba, sembraba `ejercicio_estados` desde la TP
    muerta, y el alumno podía completar, entregar y hacerse calificar sobre un
    trabajo práctico que ya no existe. Borrada e inexistente devuelven lo mismo
    (`None`) a propósito: el caller las trata igual y el mensaje no distingue
    una de otra.
    """
    rows = await db.execute(
        text("SELECT comision_id FROM tareas_practicas WHERE id = :tp AND deleted_at IS NULL"),
        {"tp": str(tarea_practica_id)},
    )
    fila = rows.first()
    return UUID(str(fila[0])) if fila is not None else None


async def _assert_tp_viva(db: AsyncSession, tarea_practica_id: UUID) -> None:
    """409 si la TP de la entrega fue borrada. Gate de ESCRITURA, no de lectura.

    `_comision_de_la_tp` cierra la puerta de entrada (`create_entrega`) y nada
    más. Los endpoints que operan sobre una entrega YA EXISTENTE —`submit`,
    `mark_ejercicio_completado`, `calificar`, `recalificar`, `return`— arrancan
    en `_get_or_404`, que filtra `Entrega.deleted_at` pero nunca mira la TP. Y
    el camino realista ni siquiera necesita el agujero de la puerta: el alumno
    que tenía la entrega abierta cuando el docente borró la TP podía enviarla
    igual, y el docente terminaba poniéndole nota a un TP que él mismo borró
    (`list_entregas` filtra `estado != "draft"`, así que le aparecía en la cola
    de corrección como trabajo pendiente).

    Del otro lado tampoco hay nada: `TareaPracticaService.soft_delete` tiene un
    `# DEFERRED` explícito y cero guards — no avisa a nadie ni bloquea si hay
    entregas en curso. Ese servicio es de otro dueño; acá se cierra el lado que
    escribe.

    **409 y no 404**: la entrega existe y el alumno tiene derecho a verla. Lo
    que no se puede es seguir avanzando el ciclo. Por eso este guard NO se
    aplica a los GET — cerrar la lectura le borraría al docente el trabajo
    histórico del alumno de la vista, y eso es evidencia legítima: la entrega
    existió y la TP existía cuando se hizo.
    """
    if await _comision_de_la_tp(db, tarea_practica_id) is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "El trabajo practico ya no esta disponible. "
                "Consulta con tu docente antes de seguir."
            ),
        )


async def _assert_comision_de_la_tp(
    db: AsyncSession, tarea_practica_id: UUID, comision_id: UUID
) -> UUID:
    """La comisión que el alumno declara tiene que ser la de la TP.

    El FK de `entregas.comision_id` garantiza que la comisión EXISTE, no que
    sea la de la tarea práctica. Sin este chequeo el alumno elegía a qué cola
    de corrección iba su trabajo: `list_entregas` filtra por
    `Entrega.comision_id`, así que declarar una comisión ajena mandaba la
    entrega a los docentes equivocados, y declarar una comisión sin docentes
    la escondía de la propia.

    422 y no 500: es un body mal armado del cliente. Hasta acá una TP o una
    comisión inexistente reventaban recién en el `IntegrityError` del FK, que
    caía en la rama de recuperación del race del UNIQUE, no encontraba nada y
    devolvía "Error inesperado al crear entrega".

    Devuelve la comisión de la TP para que el caller no tenga que releerla.
    """
    de_la_tp = await _comision_de_la_tp(db, tarea_practica_id)
    if de_la_tp is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Trabajo practico no existe",
        )
    if de_la_tp != comision_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="La comision declarada no es la del trabajo practico",
        )
    return de_la_tp


def _reconciliar_estados(
    estados: list[dict[str, Any]], esperados: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Suma los ejercicios de la TP que faltan en `ejercicio_estados`.

    Nunca borra ni des-marca: un ejercicio que la TP ya no declara igual se
    entregó, y quitarlo perdería la constancia de que el alumno lo hizo. Lo
    que agrega es el ejercicio nuevo, incompleto — así el submit lo exige.

    Con `esperados` vacío (TP monolítica sin `tp_ejercicios`) devuelve los
    estados tal cual: sin lista esperada no hay nada contra qué reconciliar,
    y exigir sobre una lista vacía bloquearía toda entrega monolítica.

    Devuelve SIEMPRE una copia profunda: el caller reasigna el resultado a la
    columna JSONB, y si compartiera los dicts con el valor cargado SQLAlchemy
    no vería diferencia y no emitiría el UPDATE.
    """
    estados = copy.deepcopy(estados)
    if not esperados:
        return estados

    por_uuid = {e["ejercicio_id"] for e in estados if e.get("ejercicio_id")}
    # Los `orden` que ya figuran SIN UUID. Un esperado con UUID tiene que
    # mirar acá también: si el estado guardado no tiene `ejercicio_id` (lo que
    # escribe el PATCH cuando el cliente no lo manda), buscar sólo por UUID no
    # lo encuentra y se agrega un SEGUNDO estado con el mismo `orden`. El
    # duplicado nace incompleto y no se destraba nunca: el PATCH siguiente
    # matchea el primero, y el submit exige el segundo para siempre.
    ordenes_sin_uuid = {e["orden"] for e in estados if not e.get("ejercicio_id")}
    todos_los_ordenes = {e["orden"] for e in estados}

    out = list(estados)
    for esp in esperados:
        eid = esp["ejercicio_id"]
        if eid:
            ya_esta = eid in por_uuid or esp["orden"] in ordenes_sin_uuid
        else:
            ya_esta = esp["orden"] in todos_los_ordenes
        if not ya_esta:
            out.append(
                {
                    "ejercicio_id": eid,
                    "orden": esp["orden"],
                    "episode_id": None,
                    "completado": False,
                    "completed_at": None,
                }
            )
    return out


async def _persistir_artefactos(
    db: AsyncSession,
    entrega: Entrega,
    items: list[ArtefactoItem],
    estados: list[dict[str, Any]],
    tenant_id: UUID,
) -> None:
    """Guarda el código del submit y sella el hash del conjunto.

    Reemplaza los artefactos previos: un re-submit tras `returned` entrega
    código nuevo, y conservar el viejo dejaría dos versiones sin decir cuál
    es la entregada.

    El `episode_id` que el cliente no manda se resuelve contra
    `ejercicio_estados`, que ya lo tiene desde que el alumno cerró el
    ejercicio (tarea 1.10).
    """
    por_uuid = {e["ejercicio_id"]: e for e in estados if e.get("ejercicio_id")}
    por_orden = {e["orden"]: e for e in estados}

    # El flush entre el clear y los append NO es opcional. En un solo flush,
    # la unit of work de SQLAlchemy ordena los INSERT antes que los DELETE del
    # `delete-orphan`, y el re-submit choca contra
    # `uq_entrega_artefacto_orden` con un IntegrityError. Separándolos, el
    # DELETE de la versión vieja va primero.
    if entrega.artefactos:
        entrega.artefactos.clear()
        await db.flush()
    for item in sorted(items, key=lambda i: i.orden):
        est = por_uuid.get(str(item.ejercicio_id)) if item.ejercicio_id else None
        if est is None:
            est = por_orden.get(item.orden, {})
        episode_id = item.episode_id
        if episode_id is None and est.get("episode_id"):
            episode_id = UUID(str(est["episode_id"]))

        entrega.artefactos.append(
            EntregaArtefacto(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                orden=item.orden,
                episode_id=episode_id,
                ejercicio_id=item.ejercicio_id,
                codigo=item.codigo,
                language=item.language,
                sha256=hashlib.sha256(item.codigo.encode("utf-8")).hexdigest(),
            )
        )

    # Hash del CONJUNTO: mismo criterio que `chunks_used_hash` (RN-026) —
    # join con separador sobre una lista ordenada, para que el mismo conjunto
    # dé siempre el mismo hash sin depender del orden en que llegó.
    canonical = "|".join(f"{a.orden}:{a.sha256}" for a in entrega.artefactos)
    entrega.artefacto_sha256 = hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def _assert_puede_empezar(
    db: AsyncSession, tarea_practica_id: UUID, comision_id: UUID, user: User
) -> None:
    """Quién puede crear la entrega de un TP que todavía no empezó.

    - Supervisión y el equipo docente vigente de la comisión (`usuarios_comision`):
      siempre. Es el camino de «Ver como alumno», también sobre un borrador.
    - El alumno con inscripción vigente en la comisión (`inscripciones`), y sólo
      si el TP está publicado y ya abrió.
    - Cualquier otra cuenta: 403.

    El rol del token no decide nada: con Clerk toda cuenta trae `estudiante` y
    `docente`. `inscripciones`, `usuarios_comision` y `tareas_practicas` son de
    academic-service pero viven en `academic_main`, así que se leen por SQL
    crudo, mismo criterio que `_unidad_con_declaracion_pendiente`.

    No mira `fecha_fin`: el plazo se corta al entregar y al marcar un ejercicio.
    """
    if user.roles & _OVERSIGHT_ROLES:
        return
    params = {"uid": str(user.id), "cid": str(comision_id)}
    staff = await db.execute(
        text(
            "SELECT 1 FROM usuarios_comision "
            f"WHERE user_id = :uid AND comision_id = :cid AND {ASIGNACION_VIGENTE_SQL}"
        ),
        params,
    )
    if staff.first() is not None:
        return
    inscripto = await db.execute(
        text(
            "SELECT 1 FROM inscripciones "
            "WHERE comision_id = :cid AND student_pseudonym = :uid AND deleted_at IS NULL"
        ),
        params,
    )
    if inscripto.first() is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No estas inscripto en la comision de este trabajo practico.",
        )
    abierta = await db.execute(
        text(
            "SELECT 1 FROM tareas_practicas "
            "WHERE id = :tp AND deleted_at IS NULL AND estado = 'published' "
            "AND (fecha_inicio IS NULL OR fecha_inicio <= now())"
        ),
        {"tp": str(tarea_practica_id)},
    )
    if abierta.first() is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="El trabajo practico todavia no esta disponible.",
        )


def _detalle_declaracion_pendiente(unidad_id: UUID) -> dict[str, str]:
    return {
        "code": "declaracion_pendiente",
        "unidad_id": str(unidad_id),
        "message": MENSAJE_DECLARACION_PENDIENTE,
    }


async def _unidad_con_declaracion_pendiente(
    db: AsyncSession, tarea_practica_id: UUID, student_pseudonym: UUID
) -> UUID | None:
    """La unidad del TP si le falta a ESTE alumno su declaración (HU-089).

    Hay pendiente sólo si la unidad tiene al menos una declaración no vacía y
    el alumno no tiene fila en `declaraciones_unidad` para ella. TP inexistente,
    borrado, sin unidad o unidad sin declaraciones: nada pendiente.

    `unidades` y `declaraciones_unidad` son de academic-service pero viven en
    `academic_main` (con RLS por tenant), así que se leen por SQL crudo, mismo
    criterio que `_ejercicios_esperados`. La fila de `declaraciones_unidad` sólo
    existe si el alumno marcó todas (`declaracion_service.registrar`).
    """
    rows = await db.execute(
        text(
            "SELECT u.id, u.declaraciones, EXISTS ("
            "  SELECT 1 FROM declaraciones_unidad d"
            "  WHERE d.unidad_id = u.id AND d.student_pseudonym = :alumno"
            ") "
            "FROM tareas_practicas tp "
            "JOIN unidades u ON u.id = tp.unidad_id AND u.deleted_at IS NULL "
            "WHERE tp.id = :tp AND tp.deleted_at IS NULL"
        ),
        {"tp": str(tarea_practica_id), "alumno": str(student_pseudonym)},
    )
    fila = rows.first()
    if fila is None:
        return None
    unidad_id, declaraciones, declarada = fila[0], fila[1], fila[2]
    if declarada:
        return None
    if not any(isinstance(d, str) and d.strip() for d in (declaraciones or [])):
        return None
    return unidad_id if isinstance(unidad_id, UUID) else UUID(str(unidad_id))


async def _find_existing_entrega(
    db: AsyncSession,
    tarea_practica_id: UUID,
    student_id: UUID,
) -> Entrega | None:
    stmt = select(Entrega).where(
        and_(
            Entrega.tarea_practica_id == tarea_practica_id,
            Entrega.student_pseudonym == student_id,
            Entrega.deleted_at.is_(None),
        )
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def _get_or_404(
    db: AsyncSession,
    entrega_id: UUID,
    *,
    con_artefactos: bool = False,
    para_escritura: bool = False,
) -> Entrega:
    """La entrega, o 404.

    `para_escritura=True` suma el gate de `_assert_tp_viva`: la entrega existe
    pero su trabajo práctico fue borrado, así que el ciclo no puede seguir
    (409). Va acá y no repetido en cada endpoint porque los cinco escritores
    (`submit`, `mark_ejercicio_completado`, `calificar`, `recalificar`,
    `return`) empiezan todos por esta función — un `if` copiado cinco veces es
    cinco oportunidades de que el próximo endpoint nazca sin él, que es
    exactamente cómo quedaron abiertos.

    Default `False` porque las LECTURAS tienen que seguir pasando: el docente
    necesita ver el trabajo histórico de una TP borrada. Ver `_assert_tp_viva`.
    """
    stmt = select(Entrega).where(and_(Entrega.id == entrega_id, Entrega.deleted_at.is_(None)))
    if con_artefactos:
        stmt = stmt.options(selectinload(Entrega.artefactos))
    obj = (await db.execute(stmt)).scalar_one_or_none()
    if obj is None:
        # Mismo texto que el rechazo por comisión de `_assert_comision_visible`,
        # y sin el id adentro. Devolver dos mensajes distintos deja el oráculo
        # de existencia abierto en el body aunque el status sea 404 en los dos
        # casos: "no encontrada" diria que no existe y "no existe" que existe
        # pero es de otra comision. Si se toca uno, se tocan los dos.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Entrega no existe",
        )
    if para_escritura:
        await _assert_tp_viva(db, obj.tarea_practica_id)
    return obj


async def _assert_comision_visible(db: AsyncSession, entrega: Entrega, user: User) -> None:
    """El docente sólo opera sobre entregas de SUS comisiones.

    `_assert_can_read` cubre al ESTUDIANTE (sólo lo suyo), pero deja pasar a
    cualquier docente sobre cualquier entrega. Sin esto, un docente de otra
    comisión podía leer una entrega ajena, calificarla, re-calificarla y
    devolverla: el `entrega_id` era la única credencial. Con el filtro puesto
    en el listado pero no acá, además, alcanzaba con probar ids.

    **404 y no 403**, mismo criterio que `GET /{id}/artefacto`: un 403
    confirmaría que la entrega existe, y ahí el id de una comisión ajena se
    vuelve un oráculo de existencia.

    El dueño de la entrega no pasa por acá — a un estudiante lo gobierna
    `_assert_can_read` / `_assert_can_write`, y su `student_pseudonym` ya es
    un filtro más estrecho que la comisión.

    Por ese atajo del dueño, este guard NO sirve para las rutas de corrección
    (`calificar`, `recalificar`, `return`): ahí va `_assert_puede_corregir`.
    """
    if entrega.student_pseudonym == user.id:
        return
    if user.roles & _OVERSIGHT_ROLES:
        return

    rows = await db.execute(
        text(
            "SELECT 1 FROM usuarios_comision "
            f"WHERE user_id = :uid AND comision_id = :cid AND {ASIGNACION_VIGENTE_SQL}"
        ),
        {"uid": str(user.id), "cid": str(entrega.comision_id)},
    )
    if rows.first() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Entrega no existe")


async def _assert_puede_corregir(db: AsyncSession, entrega: Entrega, user: User) -> None:
    """Corregir es del equipo docente de la comisión. Ser el dueño no alcanza.

    Es el control de `calificar`, `recalificar` y `return`. Hasta el 2026-12-21
    esas tres rutas usaban `_assert_comision_visible`, que deja pasar al dueño
    de la entrega: como con Clerk toda cuenta trae el rol `docente`, un alumno
    se ponía la nota, se la cambiaba después de corregido y se reabría la
    entrega (ANV5-AUTHZ-006).

    Pasa la supervisión y pasa quien es staff de la comisión
    (`usuarios_comision`). Lo que habilita es la membresía, no la propiedad: el
    docente que entrega en «Ver como alumno» dentro de SU comisión puede
    corregir esa entrega de prueba, porque es staff.

    Al dueño que no es staff se le responde **403**: ya sabe que su entrega
    existe y un 404 solo le mentiría sobre el motivo. A cualquier otro, el
    mismo **404** de `_assert_comision_visible`, para no confirmarle que una
    entrega de otra comisión existe.
    """
    if user.roles & _OVERSIGHT_ROLES:
        return
    if await es_de_mi_comision(db, user.id, entrega.comision_id):
        return
    if entrega.student_pseudonym == user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo el equipo docente de la comisión puede corregir una entrega",
        )
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Entrega no existe")


async def _assert_docente_de_la_comision(db: AsyncSession, comision_id: UUID, user: User) -> None:
    """403 si el caller no es miembro vigente de la comisión (ni supervisión).

    El rol del token no alcanza: con Clerk toda cuenta trae `docente`, también
    la de un alumno.
    """
    if user.roles & _OVERSIGHT_ROLES:
        return
    rows = await db.execute(
        text(
            "SELECT 1 FROM usuarios_comision "
            f"WHERE user_id = :uid AND comision_id = :cid AND {ASIGNACION_VIGENTE_SQL}"
        ),
        {"uid": str(user.id), "cid": str(comision_id)},
    )
    if rows.first() is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="No sos docente de esta comisión"
        )


def _assert_can_read(entrega: Entrega, user: User) -> None:
    """Estudiantes solo pueden leer sus propias entregas."""
    is_docente = bool(
        user.roles & frozenset({"superadmin", "docente_admin", "docente", "jtp", "auxiliar"})
    )
    if not is_docente and entrega.student_pseudonym != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tienes permiso para ver esta entrega",
        )


async def _assert_es_el_dueno(db: AsyncSession, entrega: Entrega, user: User) -> None:
    """Entregar y marcar el borrador es del alumno dueño, de nadie más (ANV5-AUTHZ-012).

    Es el control de `submit` y `mark_ejercicio_completado`, después de
    `_assert_can_write`. Antes esas rutas usaban solo `_assert_can_write`, que
    deja pasar a cualquier rol docente, y `_assert_comision_visible`, que deja
    pasar al staff de la comisión y a la supervisión. Así un docente entregaba
    o marcaba el borrador de un alumno sin rastro de que no había sido el
    alumno (HU-122).

    Primero corre `_assert_comision_visible`: quien no ve la entrega recibe su
    **404**, para no confirmarle que existe. Al que la ve y no es el dueño se
    le responde **403**, porque ya sabe que existe. Ningún rol se salva,
    tampoco `superadmin` ni `docente_admin`. El dueño pasa siempre, incluido
    el docente en «Ver como alumno» sobre SU entrega de prueba.

    Corre antes de cualquier escritura y antes del atajo idempotente de
    `submitted`, así un rechazo no toca la entrega ni dispara la verificación.
    """
    await _assert_comision_visible(db, entrega, user)
    if entrega.student_pseudonym != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Solo el alumno dueño puede entregar o marcar su borrador",
        )


def _assert_can_write(entrega: Entrega, user: User) -> None:
    """Estudiantes solo pueden escribir sus propias entregas."""
    is_docente = bool(
        user.roles & frozenset({"superadmin", "docente_admin", "docente", "jtp", "auxiliar"})
    )
    if not is_docente and entrega.student_pseudonym != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tienes permiso para modificar esta entrega",
        )
