"""Endpoints de Comisiones y Periodos."""

from __future__ import annotations

import hashlib
import json
import logging
from uuid import UUID

import httpx
import redis.asyncio as aioredis
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from platform_observability import headers_de_servicio
from sqlalchemy.ext.asyncio import AsyncSession

from academic_service.auth import User, get_current_user, get_db, require_permission
from academic_service.config import settings
from academic_service.schemas import (
    BienvenidaOut,
    BienvenidaUpdate,
    ComisionCreate,
    ComisionJoinRequest,
    ComisionOut,
    ComisionUpdate,
    ConfigHashesOut,
    InscripcionCreateIndividual,
    InscripcionOut,
    ListMeta,
    ListResponse,
    PeriodoCreate,
    PeriodoOut,
    PeriodoUpdate,
    UsuarioComisionCreate,
    UsuarioComisionOut,
)
from academic_service.services import ComisionService, PeriodoService
from academic_service.services.comision_service import (
    OVERSIGHT_ROLES,
    assert_comision_access,
    comisiones_del_usuario,
)
from academic_service.services.rate_limit import (
    InviteJoinRateLimiter,
    RateLimitConfig,
    actor_principal,
)

logger = logging.getLogger(__name__)

# Fallback hardcoded del piloto cuando el classifier-service no responde.
# Mantiene compatibilidad con el comportamiento legacy del frontend
# (que mandaba "d"*64 antes de F9). Documentado como degradación
# best-effort en el response del endpoint.
_CLASSIFIER_HASH_FALLBACK = "d" * 64

periodos_router = APIRouter(prefix="/api/v1/periodos", tags=["periodos"])
comisiones_router = APIRouter(prefix="/api/v1/comisiones", tags=["comisiones"])


# Cliente Redis + limiter perezosos (compartidos por proceso). `redis.from_url`
# no conecta eagerly — la conexión se abre en el primer comando. Se cachean para
# no reconstruirlos por request.
_rate_limit_redis: aioredis.Redis | None = None
_invite_rate_limiter: InviteJoinRateLimiter | None = None


def get_invite_rate_limiter() -> InviteJoinRateLimiter:
    """Dependency del limiter de canje de invite_code (A0.7).

    Override en tests con `app.dependency_overrides` para inyectar un limiter
    sobre fakeredis con topes bajos.
    """
    global _rate_limit_redis, _invite_rate_limiter
    if _invite_rate_limiter is None:
        _rate_limit_redis = aioredis.from_url(settings.rate_limit_redis_url, decode_responses=True)
        _invite_rate_limiter = InviteJoinRateLimiter(
            _rate_limit_redis,
            actor_config=RateLimitConfig(
                window_seconds=settings.invite_join_actor_window_seconds,
                max_requests=settings.invite_join_actor_max_attempts,
            ),
            code_config=RateLimitConfig(
                window_seconds=settings.invite_join_code_window_seconds,
                max_requests=settings.invite_join_code_max_failures,
            ),
        )
    return _invite_rate_limiter


# Roles que pueden ver el `tenant_id` de una comisión (`_redact_tenant`): el
# `tenant_id` habilitaría forjar X-Tenant-Id.
_INVITE_CODE_PRIVILEGED_ROLES: frozenset[str] = frozenset(
    {"docente", "docente_admin", "superadmin", "jtp", "auxiliar"}
)


async def _comisiones_con_codigo_visible(db: AsyncSession, user: User) -> set[UUID] | None:
    """Comisiones cuyo `invite_code` puede ver `user`; `None` = todas.

    Con el código una cuenta se inscribe sola, así que lo ve solo quien
    administra la comisión: su staff (`usuarios_comision`) y la supervisión. El
    rol no alcanza: con Clerk toda cuenta trae `docente`.
    """
    if user.roles & OVERSIGHT_ROLES:
        return None
    return await comisiones_del_usuario(db, user.id)


def _redact_invite_code(item: ComisionOut, visibles: set[UUID] | None) -> ComisionOut:
    """Oculta `invite_code` salvo en las comisiones de `visibles`.

    `visibles` sale de `_comisiones_con_codigo_visible`, una vez por pedido.
    """
    if visibles is None or item.id in visibles:
        return item
    return item.model_copy(update={"invite_code": None})


def _redact_tenant(item: ComisionOut, user: User) -> ComisionOut:
    """Oculta `tenant_id` a usuarios no privilegiados (fix QA #2).

    El `tenant_id` es la pieza que habilita el bypass del aislamiento
    multi-tenant: un alumno que lo conoce puede forjar headers
    `X-Tenant-Id` contra los servicios internos expuestos. NO debe salir
    al cliente alumno. Los roles docente/admin sí pueden verlo (lo
    necesitan para operar).
    """
    if user.roles & _INVITE_CODE_PRIVILEGED_ROLES:
        return item
    return item.model_copy(update={"tenant_id": None})


# ── Periodos ───────────────────────────────────────────


@periodos_router.post("", response_model=PeriodoOut, status_code=status.HTTP_201_CREATED)
async def create_periodo(
    data: PeriodoCreate,
    user: User = Depends(require_permission("periodo", "create")),
    db: AsyncSession = Depends(get_db),
) -> PeriodoOut:
    svc = PeriodoService(db)
    obj = await svc.create(data, user)
    return PeriodoOut.model_validate(obj)


@periodos_router.get("", response_model=ListResponse[PeriodoOut])
async def list_periodos(
    limit: int = Query(50, ge=1, le=200),
    cursor: UUID | None = None,
    user: User = Depends(require_permission("periodo", "read")),
    db: AsyncSession = Depends(get_db),
) -> ListResponse[PeriodoOut]:
    svc = PeriodoService(db)
    objs = await svc.list(limit=limit, cursor=cursor)
    items = [PeriodoOut.model_validate(o) for o in objs]
    next_cursor = str(objs[-1].id) if len(objs) == limit else None
    return ListResponse(data=items, meta=ListMeta(cursor_next=next_cursor))


@periodos_router.patch("/{periodo_id}", response_model=PeriodoOut)
async def update_periodo(
    periodo_id: UUID,
    data: PeriodoUpdate,
    user: User = Depends(require_permission("periodo", "update")),
    db: AsyncSession = Depends(get_db),
) -> PeriodoOut:
    svc = PeriodoService(db)
    obj = await svc.update(periodo_id, data, user)
    return PeriodoOut.model_validate(obj)


@periodos_router.delete("/{periodo_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_periodo(
    periodo_id: UUID,
    user: User = Depends(require_permission("periodo", "delete")),
    db: AsyncSession = Depends(get_db),
) -> None:
    svc = PeriodoService(db)
    await svc.soft_delete(periodo_id, user)


# ── Comisiones ────────────────────────────────────────


@comisiones_router.post("", response_model=ComisionOut, status_code=status.HTTP_201_CREATED)
async def create_comision(
    data: ComisionCreate,
    user: User = Depends(require_permission("comision", "create")),
    db: AsyncSession = Depends(get_db),
) -> ComisionOut:
    svc = ComisionService(db)
    obj = await svc.create(data, user)
    return ComisionOut.model_validate(obj)


@comisiones_router.post("/join", response_model=ComisionOut)
async def join_comision(
    data: ComisionJoinRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    limiter: InviteJoinRateLimiter = Depends(get_invite_rate_limiter),
) -> ComisionOut:
    """Auto-inscripción del estudiante con invite_code resuelto server-side.

    Reemplaza el flujo viejo donde el frontend listaba TODAS las comisiones
    y matcheaba el código en el cliente (exponía todos los invite_codes).

    Autorización: el `invite_code` válido ES la capacidad — basta estar
    autenticado. El estudiante solo puede inscribirse a SÍ MISMO (el service
    fuerza `student_pseudonym = user.id`), por eso no exige el permiso Casbin
    `inscripcion:create` (que daría poder de inscribir a terceros).

    Rate limiting dedicado (A0.7): el `invite_code` es brute-forceable (6 chars).
    Se limita por actor (user_id, fallback IP) y por código (solo fallos) para
    cortar la fuerza bruta sin frenar al alumno legítimo (entra a la primera).
    """
    client_host = request.client.host if request.client else None
    actor = actor_principal(str(user.id) if user.id else None, client_host)
    code = data.invite_code.strip().upper()

    # 1) Bucket por actor: registra + evalúa este intento.
    actor_result = await limiter.check_actor(actor)
    if not actor_result.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Demasiados intentos de canje de código. Probá de nuevo en un momento.",
            headers={"Retry-After": str(actor_result.retry_after_seconds or 60)},
        )

    # 2) Bucket por código: ¿ya acumuló demasiados fallos (fuerza bruta
    #    distribuida)? Peek sin incrementar — corta antes de resolver.
    code_result = await limiter.code_is_exhausted(code)
    if not code_result.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Demasiados intentos sobre este código. Probá de nuevo más tarde.",
            headers={"Retry-After": str(code_result.retry_after_seconds or 60)},
        )

    svc = ComisionService(db)
    try:
        comision = await svc.join_by_invite_code(data.invite_code, user)
    except HTTPException as exc:
        # Código inválido → cuenta como fallo del código (fuerza bruta).
        if exc.status_code == status.HTTP_404_NOT_FOUND:
            await limiter.register_code_failure(code)
        raise
    out = ComisionOut.model_validate(comision)
    # El `tenant_id` NO debe salir al alumno (habilitaría forjar
    # X-Tenant-Id contra servicios internos — fix QA #2). El web-student
    # ignora el body del join (recarga la lista), así que no rompe nada.
    # El código tampoco vuelve en la respuesta: quien lo canjea ya lo tiene, y
    # así el canje no hace la consulta de membresía.
    return _redact_tenant(_redact_invite_code(out, set()), user)


@comisiones_router.get("", response_model=ListResponse[ComisionOut])
async def list_comisiones(
    limit: int = Query(50, ge=1, le=200),
    cursor: UUID | None = None,
    materia_id: UUID | None = None,
    periodo_id: UUID | None = None,
    user: User = Depends(require_permission("comision", "read")),
    db: AsyncSession = Depends(get_db),
) -> ListResponse[ComisionOut]:
    """Listado general de comisiones del tenant: solo para la supervisión.

    Quien no es supervisión recibe lista vacía (mismo criterio que el listado
    de TPs sin `comision_id`): sus comisiones las pide por `/comisiones/mis`.
    """
    if not (user.roles & OVERSIGHT_ROLES):
        return ListResponse(data=[], meta=ListMeta(cursor_next=None))
    svc = ComisionService(db)
    objs = await svc.list(limit=limit, cursor=cursor, materia_id=materia_id, periodo_id=periodo_id)
    visibles = await _comisiones_con_codigo_visible(db, user)
    items = [_redact_invite_code(ComisionOut.model_validate(o), visibles) for o in objs]
    next_cursor = str(objs[-1].id) if len(objs) == limit else None
    return ListResponse(data=items, meta=ListMeta(cursor_next=next_cursor))


@comisiones_router.get("/mis", response_model=ListResponse[ComisionOut])
async def list_my_comisiones(
    limit: int = Query(50, ge=1, le=200),
    cursor: UUID | None = None,
    user: User = Depends(require_permission("comision", "read")),
    db: AsyncSession = Depends(get_db),
) -> ListResponse[ComisionOut]:
    """Devuelve las comisiones donde el user tiene un rol activo.

    El endpoint busca matches en `usuarios_comision` (docente, jtp,
    auxiliar, etc.). Para inscripciones de estudiantes ver
    `/api/v1/inscripciones?student_pseudonym=...` — la separación es
    deliberada: el estudiante se identifica por pseudónimo opaco y no
    debe enumerar comisiones por user_id.
    """
    svc = ComisionService(db)
    objs = await svc.list_for_user(user_id=user.id, limit=limit, cursor=cursor)
    visibles = await _comisiones_con_codigo_visible(db, user)
    items = []
    for o in objs:
        out = _redact_invite_code(ComisionOut.model_validate(o), visibles)
        # `materia` viene eager-loaded (selectinload) — sirve para que la UI
        # distinga comisiones de distintas materias (Prog 1 vs Prog 2).
        if o.materia is not None:
            out.materia_nombre = o.materia.nombre
            out.materia_codigo = o.materia.codigo
        items.append(out)
    next_cursor = str(objs[-1].id) if len(objs) == limit else None
    return ListResponse(data=items, meta=ListMeta(cursor_next=next_cursor))


@comisiones_router.get("/{comision_id}", response_model=ComisionOut)
async def get_comision(
    comision_id: UUID,
    user: User = Depends(require_permission("comision", "read")),
    db: AsyncSession = Depends(get_db),
) -> ComisionOut:
    # HU-121: la comisión la leen su staff vigente, sus alumnos inscriptos
    # (activa/cursando), la supervisión y el tutor-service, que pide la
    # comisión con `tutor_service` para leer su `tenant_id` al abrir un
    # episodio. El rol `docente` no alcanza: con Clerk lo trae toda cuenta.
    await assert_comision_access(db, user, comision_id)
    svc = ComisionService(db)
    obj = await svc.get(comision_id)
    visibles = await _comisiones_con_codigo_visible(db, user)
    return _redact_invite_code(ComisionOut.model_validate(obj), visibles)


@comisiones_router.get("/{comision_id}/config-hashes", response_model=ConfigHashesOut)
async def get_config_hashes(
    comision_id: UUID,
    user: User = Depends(require_permission("comision", "read")),
    db: AsyncSession = Depends(get_db),
) -> ConfigHashesOut:
    """Bootstrap mínimo F9 — hashes vigentes para abrir un episodio.

    Reemplaza los hashes hardcoded del piloto (`"c"*64` / `"d"*64`) que
    el web-student venía enviando al `POST /api/v1/episodes`. Hoy ese
    contrato sigue exigiéndolos en el request body, así que este
    endpoint los provee desde una fuente derivada.

    - `curso_config_hash`: SHA-256 del JSON canónico de la config
      mínima de la comisión (`comision_id`, `materia_id`, `periodo_id`,
      `tenant_id`, `version`). Determinista por comisión hoy. Misma
      fórmula JSON canónica que CTR/classifier (`sort_keys=True`,
      `ensure_ascii=False`, `separators=(",", ":")`).
    - `classifier_config_hash`: lo que el classifier-service usa al
      clasificar (`compute_classifier_config_hash`). Si el classifier
      no responde, degrada al fallback `"d"*64` con warning — no
      bloquea la apertura del episodio.

    RLS filtra por tenant automáticamente vía `tenant_session`.

    HU-121: exige la misma membresía que `GET /comisiones/{id}`, y la exige
    ANTES de pedirle nada al classifier-service.
    """
    await assert_comision_access(db, user, comision_id)
    svc = ComisionService(db)
    comision = await svc.get(comision_id)

    # curso_config_hash — JSON canónico igual a la fórmula del CTR/classifier.
    payload = {
        "comision_id": str(comision.id),
        "materia_id": str(comision.materia_id),
        "periodo_id": str(comision.periodo_id),
        "tenant_id": str(comision.tenant_id),
        "version": "1.0.0",
    }
    canonical = json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    curso_config_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    # classifier_config_hash — pedir al servicio dueño de la fórmula.
    classifier_hash = _CLASSIFIER_HASH_FALLBACK
    # Procedencia server-to-server (academic → classifier directo, sin pasar
    # por el api-gateway). Solo se manda si el token está seteado; vacío =>
    # no se agrega el header (backward-compat).
    classifier_headers = headers_de_servicio(settings, "academic")
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(
                f"{settings.classifier_service_url}/api/v1/classifier/config-hash",
                headers=classifier_headers,
            )
            r.raise_for_status()
            data = r.json()
            value = data.get("classifier_config_hash")
            if isinstance(value, str) and len(value) == 64:
                classifier_hash = value
            else:
                logger.warning(
                    "classifier-service devolvio payload inesperado",
                    extra={"payload": data},
                )
    except Exception as exc:
        logger.warning(
            "classifier-service no respondio config-hash; usando fallback",
            extra={"error": str(exc), "comision_id": str(comision_id)},
        )

    return ConfigHashesOut(
        comision_id=comision.id,
        curso_config_hash=curso_config_hash,
        classifier_config_hash=classifier_hash,
    )


@comisiones_router.patch("/{comision_id}", response_model=ComisionOut)
async def update_comision(
    comision_id: UUID,
    data: ComisionUpdate,
    user: User = Depends(require_permission("comision", "update")),
    db: AsyncSession = Depends(get_db),
) -> ComisionOut:
    svc = ComisionService(db)
    obj = await svc.update(comision_id, data, user)
    visibles = await _comisiones_con_codigo_visible(db, user)
    return _redact_invite_code(ComisionOut.model_validate(obj), visibles)


# ── Campus (HU-033) ───────────────────────────────────────────────────


@comisiones_router.get("/{comision_id}/bienvenida", response_model=BienvenidaOut)
async def get_bienvenida(
    comision_id: UUID,
    user: User = Depends(require_permission("comision", "read")),
    db: AsyncSession = Depends(get_db),
) -> BienvenidaOut:
    """Bienvenida HTML del campus. El service exige membresia de la comision."""
    html = await ComisionService(db).obtener_bienvenida(comision_id, user)
    return BienvenidaOut(html=html)


@comisiones_router.put("/{comision_id}/bienvenida", response_model=BienvenidaOut)
async def put_bienvenida(
    comision_id: UUID,
    data: BienvenidaUpdate,
    # `unidad:update` y no `comision:update`: el docente no tiene ni debe
    # tener `comision:update` (habilitaria el PATCH de la comision, que no
    # mira membresia). El campus es contenido de cursada, como las unidades;
    # el aislamiento real lo da `assert_comision_member` en el service.
    user: User = Depends(require_permission("unidad", "update")),
    db: AsyncSession = Depends(get_db),
) -> BienvenidaOut:
    obj = await ComisionService(db).actualizar_bienvenida(comision_id, data.html, user)
    return BienvenidaOut(html=obj.bienvenida_html)


@comisiones_router.post("/{comision_id}/invite-code/rotate", response_model=ComisionOut)
async def rotate_invite_code(
    comision_id: UUID,
    # `unidad:update`, como la bienvenida: el docente no tiene `comision:update`
    # (habilitaría el PATCH de la comisión, que no mira membresía). El
    # aislamiento real lo da `assert_comision_member` en el service.
    user: User = Depends(require_permission("unidad", "update")),
    db: AsyncSession = Depends(get_db),
) -> ComisionOut:
    """Genera un código de invitación nuevo; el anterior deja de servir.

    Lo puede pedir el staff de ESTA comisión y la supervisión. Devuelve la
    comisión con el código nuevo.
    """
    obj = await ComisionService(db).rotar_invite_code(comision_id, user)
    out = ComisionOut.model_validate(obj)
    # Quien llegó hasta acá pasó la membresía: ve el código de esta comisión.
    return _redact_tenant(_redact_invite_code(out, {comision_id}), user)


@comisiones_router.delete("/{comision_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_comision(
    comision_id: UUID,
    user: User = Depends(require_permission("comision", "delete")),
    db: AsyncSession = Depends(get_db),
) -> None:
    svc = ComisionService(db)
    await svc.soft_delete(comision_id, user)


# ── Docentes de comision ──────────────────────────────────────────────


@comisiones_router.get("/{comision_id}/docentes", response_model=ListResponse[UsuarioComisionOut])
async def list_docentes(
    comision_id: UUID,
    user: User = Depends(require_permission("usuario_comision", "read")),
    db: AsyncSession = Depends(get_db),
) -> ListResponse[UsuarioComisionOut]:
    svc = ComisionService(db)
    objs = await svc.list_docentes(comision_id)
    items = [UsuarioComisionOut.model_validate(o) for o in objs]
    return ListResponse(data=items, meta=ListMeta(cursor_next=None))


@comisiones_router.post(
    "/{comision_id}/docentes",
    response_model=UsuarioComisionOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_docente(
    comision_id: UUID,
    data: UsuarioComisionCreate,
    user: User = Depends(require_permission("usuario_comision", "create")),
    db: AsyncSession = Depends(get_db),
) -> UsuarioComisionOut:
    svc = ComisionService(db)
    obj = await svc.add_docente(comision_id, data, user)
    return UsuarioComisionOut.model_validate(obj)


@comisiones_router.delete(
    "/{comision_id}/docentes/{uc_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_docente(
    comision_id: UUID,
    uc_id: UUID,
    user: User = Depends(require_permission("usuario_comision", "delete")),
    db: AsyncSession = Depends(get_db),
) -> None:
    svc = ComisionService(db)
    await svc.remove_docente(comision_id, uc_id, user)


# ── Inscripciones de comision ─────────────────────────────────────────


@comisiones_router.delete(
    "/{comision_id}/inscripcion",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def leave_comision(
    comision_id: UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """El alumno sale de la comisión (HU-096): baja lógica de SU inscripción.

    Como `/join`, basta estar autenticado: no recibe a quién dar de baja, el
    service usa `user.id`. 404 si el que llama no está inscripto. Su trabajo
    queda guardado y volver con el código reactiva la inscripción.
    """
    svc = ComisionService(db)
    await svc.leave_comision(comision_id, user)


@comisiones_router.get("/{comision_id}/inscripciones", response_model=ListResponse[InscripcionOut])
async def list_inscripciones(
    comision_id: UUID,
    user: User = Depends(require_permission("inscripcion", "read")),
    db: AsyncSession = Depends(get_db),
) -> ListResponse[InscripcionOut]:
    """Lista inscripciones de una comisión con filtrado por membresía (fix QA #10).

    Autorización por MEMBRESÍA de comisión, no por rol: el gateway le
    infla el rol `docente` a todo alumno, así que un gate por rol es
    inútil. `assert_comision_access`:
    - Lanza 403 si el caller NO pertenece a la comisión (ni staff ni
      inscripto). Cierra el IDOR que dejaba enumerar inscripciones de
      cualquier comisión.
    - Devuelve `True` para staff/oversight (membresía en
      `usuarios_comision`) → ve todas las inscripciones.
    - Devuelve `False` para alumno inscripto → solo su propia
      inscripción (WHERE student_pseudonym = user.id). Cierra el leak de
      pseudonyms entre alumnos.
    """
    is_staff = await assert_comision_access(db, user, comision_id)
    svc = ComisionService(db)
    objs = await svc.list_inscripciones(comision_id, user=user, is_staff=is_staff)
    items = [InscripcionOut.model_validate(o) for o in objs]
    return ListResponse(data=items, meta=ListMeta(cursor_next=None))


@comisiones_router.post(
    "/{comision_id}/inscripciones",
    response_model=InscripcionOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_inscripcion(
    comision_id: UUID,
    data: InscripcionCreateIndividual,
    user: User = Depends(require_permission("inscripcion", "create")),
    db: AsyncSession = Depends(get_db),
) -> InscripcionOut:
    svc = ComisionService(db)
    obj = await svc.add_inscripcion(comision_id, data, user)
    return InscripcionOut.model_validate(obj)


@comisiones_router.delete(
    "/{comision_id}/inscripciones/{insc_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_inscripcion(
    comision_id: UUID,
    insc_id: UUID,
    user: User = Depends(require_permission("inscripcion", "delete")),
    db: AsyncSession = Depends(get_db),
) -> None:
    svc = ComisionService(db)
    await svc.remove_inscripcion(comision_id, insc_id, user)
