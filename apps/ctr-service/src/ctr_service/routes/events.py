"""Endpoints HTTP del ctr-service.

- POST /api/v1/events                       publish al stream (tutor-service)
- GET  /api/v1/episodes/{id}                episodio completo con eventos (legacy, service-to-service)
- POST /api/v1/episodes/{id}/verify         verifica integridad criptográfica (legacy, service-to-service)
- GET  /api/v1/audit/episodes/{id}          alias publico via api-gateway (ADR-031, D.4)
- POST /api/v1/audit/episodes/{id}/verify   alias publico via api-gateway (ADR-031, D.4)

`verify` distingue tres estados (ANV5-CTR-006): cadena integra, traza
incompleta con huecos registrados en `dead_letters`, y cadena invalida.

Los endpoints `/api/v1/audit/*` son alias del legacy expuestos al frontend
web-admin. El prefix `/api/v1/audit` se rutea al ctr-service en el ROUTE_MAP
del api-gateway, evitando el conflicto con `/api/v1/episodes/*` que apunta
al tutor-service. Misma autenticación (READ_ROLES) y misma respuesta.
"""

from __future__ import annotations

import logging
from uuid import UUID

import redis.asyncio as redis
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ctr_service.auth import (
    CTR_OVERSIGHT_ROLES,
    PUBLISH_ROLES,
    READ_ROLES,
    User,
    assert_puede_leer_episodio,
    get_db,
    require_role,
)
from ctr_service.config import settings
from ctr_service.models import DeadLetter, Episode, Event, proximo_seq
from ctr_service.schemas import (
    ChainVerificationResult,
    ClosedEpisodeMatch,
    EpisodeWithEvents,
    EventOut,
    EventPublishRequest,
    EventPublishResponse,
    HuecoRegistrado,
    OpenEpisodeMatch,
)
from ctr_service.services import (
    EventProducer,
    shard_of,
)
from ctr_service.services.hashing import MAX_SEQS_LISTADOS, verify_chain_against_episode

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["ctr"])

# ADR-031 (D.4, 2026-04-29): router separado con prefix `/api/v1/audit` para
# que el web-admin pueda verificar integridad de cadenas CTR sin chocar con
# el ROUTE_MAP del api-gateway (donde `/api/v1/episodes` ya rutea al
# tutor-service). Los handlers se registran via `add_api_route` apuntando a
# las mismas funciones del router legacy — cero duplicación de lógica.
audit_router = APIRouter(prefix="/api/v1/audit", tags=["audit"])

_redis_client: redis.Redis | None = None


def _get_redis() -> redis.Redis:
    global _redis_client
    if _redis_client is None:
        # Resiliencia (FIX-20): health check + retry para no usar conexiones colgadas.
        _redis_client = redis.from_url(
            settings.redis_url,
            decode_responses=False,
            health_check_interval=30,
            retry_on_timeout=True,
            socket_keepalive=True,
        )
    return _redis_client


@router.post(
    "/events",
    response_model=EventPublishResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def publish_event(
    req: EventPublishRequest,
    user: User = Depends(require_role(*PUBLISH_ROLES)),
) -> EventPublishResponse:
    """Publica un evento al stream Redis.

    El worker del shard correspondiente lo persistirá en DB. La respuesta
    es 202 porque la persistencia es asíncrona — el caller recibe el
    message_id para trazabilidad.
    """
    # El tenant del evento es el de la identidad del pedido, sin excepción por
    # rol: `superadmin` administra su tenant, no los demás (ADR-067). Antes ese
    # rol podía publicar para cualquier `tenant_id` (ANV5-MT-001).
    if req.tenant_id != user.tenant_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="tenant_id del evento no coincide con el usuario",
        )

    producer = EventProducer(_get_redis(), num_partitions=settings.num_partitions)
    event_dict = req.model_dump(mode="json")
    msg_id = await producer.publish(event_dict)
    partition = shard_of(req.episode_id, settings.num_partitions)
    return EventPublishResponse(message_id=msg_id, partition=partition)


def _assert_puede_buscar_episodios_de(user: User, student_pseudonym: UUID) -> None:
    """Lanza 403 si `user` no puede buscar episodios de `student_pseudonym`.

    Las búsquedas por contexto de apertura las hace el tutor-service con su
    cuenta de servicio. Pasan `CTR_OVERSIGHT_ROLES` y quien pregunta por su
    propio pseudónimo; el rol `docente` solo no alcanza (toda cuenta lo trae).
    """
    if user.roles & CTR_OVERSIGHT_ROLES:
        return
    if str(student_pseudonym) == str(user.id):
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="No podes buscar episodios de otro alumno.",
    )


@router.get("/episodes/open-match", response_model=OpenEpisodeMatch | None)
async def find_open_episode(
    student_pseudonym: UUID,
    problema_id: UUID,
    ejercicio_id: UUID | None = None,
    user: User = Depends(require_role(*READ_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> OpenEpisodeMatch | None:
    """Busca un episodio sin cerrar (open|paused) del mismo contexto de apertura.

    Red de seguridad de idempotencia (fix episodios fantasma, 2026-06-17): el
    tutor-service consulta este endpoint ANTES de crear un episodio nuevo. Si
    existe un episodio del mismo (tenant, alumno, problema, ejercicio) en estado
    `open` o `paused`, lo reanuda en vez de abrir uno nuevo.

    El `tenant_id` viene de los headers del gateway (RLS lo fuerza vía
    `tenant_session`); acá filtramos explícitamente por `student_pseudonym`,
    `problema_id`, `estado in (open, paused)` y matcheamos `ejercicio_id` contra
    `Episode.meta['ejercicio_id']`:
      - `ejercicio_id` provisto → match exacto `meta->>'ejercicio_id'`.
      - `ejercicio_id is None` (TP monolítica) → `meta` sin clave `ejercicio_id`.

    Devuelve el MÁS RECIENTE por `opened_at` si hubiera más de uno (no debería
    pasar una vez que la idempotencia está activa, pero cubre fantasmas legacy).
    Devuelve `null` (204-equivalente como body) si no hay match.
    """
    _assert_puede_buscar_episodios_de(user, student_pseudonym)
    stmt = (
        select(Episode)
        .where(Episode.tenant_id == user.tenant_id)
        .where(Episode.student_pseudonym == student_pseudonym)
        .where(Episode.problema_id == problema_id)
        .where(Episode.estado.in_(("open", "paused")))
        .order_by(Episode.opened_at.desc())
    )
    result = await db.execute(stmt)
    candidates = list(result.scalars().all())

    target = str(ejercicio_id) if ejercicio_id is not None else None
    for ep in candidates:
        meta = ep.meta or {}
        ep_ejercicio = meta.get("ejercicio_id")
        if ep_ejercicio == target:
            return OpenEpisodeMatch(
                episode_id=ep.id,
                estado=ep.estado,
                problema_id=ep.problema_id,
                ejercicio_id=UUID(ep_ejercicio) if ep_ejercicio else None,
            )
    return None


@router.get("/episodes/closed-match", response_model=ClosedEpisodeMatch | None)
async def find_closed_episode(
    student_pseudonym: UUID,
    problema_id: UUID,
    ejercicio_id: UUID | None = None,
    user: User = Depends(require_role(*READ_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ClosedEpisodeMatch | None:
    """Busca el episodio CERRADO más reciente del mismo contexto de apertura.

    Read-only (Mejora 2 · REAPERTURA, fix-pdf-auditoria-qa, 2026-09-23): el
    tutor-service consulta este endpoint cuando un episodio recién reabierto
    todavía no tiene código propio, para heredar el último snapshot del
    episodio cerrado anterior del mismo (alumno, problema, ejercicio) — el
    mismo comportamiento que ya tiene la pausa (que reanuda el MISMO episodio
    en vez de crear uno nuevo). No emite eventos ni escribe nada: es SELECT.

    Mismo criterio de matcheo que `find_open_episode` (`ejercicio_id` contra
    `Episode.meta['ejercicio_id']`), pero filtrando `estado == "closed"` y
    ordenando por `closed_at` descendente — el cierre más reciente gana.
    Devuelve `null` si no hay match.
    """
    _assert_puede_buscar_episodios_de(user, student_pseudonym)
    stmt = (
        select(Episode)
        .where(Episode.tenant_id == user.tenant_id)
        .where(Episode.student_pseudonym == student_pseudonym)
        .where(Episode.problema_id == problema_id)
        .where(Episode.estado == "closed")
        # `closed_at` es nullable (models/event.py) y en Postgres `DESC` ordena
        # NULLS FIRST por default: un episodio `closed` sin `closed_at` (legacy,
        # backfill o seed) ganaria el orden y el alumno heredaria el codigo del
        # episodio equivocado. `nullslast()` lo manda al final: si hay algun
        # cierre con fecha, ese gana siempre.
        .order_by(Episode.closed_at.desc().nullslast())
    )
    result = await db.execute(stmt)
    candidates = list(result.scalars().all())

    target = str(ejercicio_id) if ejercicio_id is not None else None
    for ep in candidates:
        meta = ep.meta or {}
        ep_ejercicio = meta.get("ejercicio_id")
        if ep_ejercicio == target:
            return ClosedEpisodeMatch(
                episode_id=ep.id,
                estado=ep.estado,
                problema_id=ep.problema_id,
                ejercicio_id=UUID(ep_ejercicio) if ep_ejercicio else None,
            )
    return None


@router.get("/episodes/{episode_id}", response_model=EpisodeWithEvents)
async def get_episode(
    episode_id: UUID,
    user: User = Depends(require_role(*READ_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> EpisodeWithEvents:
    """Devuelve el episodio con todos sus eventos en orden de seq."""
    ep_result = await db.execute(select(Episode).where(Episode.id == episode_id))
    ep = ep_result.scalar_one_or_none()
    if ep is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Episode {episode_id} no encontrado",
        )

    # Gate A0.6 + HU-017: oversight y service-accounts pasan derecho; el dueño
    # lee su propio episodio; el resto tiene que ser miembro de la comisión, y
    # sin base académica configurada falla cerrado (503). No toca el
    # append-only ni el hashing — solo autoriza antes de servir la lectura.
    await assert_puede_leer_episodio(user, ep)

    events_result = await db.execute(
        select(Event).where(Event.episode_id == episode_id).order_by(Event.seq)
    )
    events = list(events_result.scalars().all())

    return EpisodeWithEvents(
        id=ep.id,
        tenant_id=ep.tenant_id,
        comision_id=ep.comision_id,
        student_pseudonym=ep.student_pseudonym,
        problema_id=ep.problema_id,
        estado=ep.estado,
        opened_at=ep.opened_at,
        closed_at=ep.closed_at,
        events_count=ep.events_count,
        last_chain_hash=ep.last_chain_hash,
        integrity_compromised=ep.integrity_compromised,
        prompt_system_hash=ep.prompt_system_hash,
        classifier_config_hash=ep.classifier_config_hash,
        curso_config_hash=ep.curso_config_hash,
        seq_perdidos=proximo_seq(ep) - ep.events_count,
        proximo_seq=proximo_seq(ep),
        events=[EventOut.model_validate(e) for e in events],
    )


@router.post("/episodes/{episode_id}/verify", response_model=ChainVerificationResult)
async def verify_episode_chain(
    episode_id: UUID,
    user: User = Depends(require_role(*READ_ROLES)),
    db: AsyncSession = Depends(get_db),
) -> ChainVerificationResult:
    """Recomputa la cadena de hashes del episodio y valida integridad.

    Esta verificación se corre periódicamente en background. El endpoint
    HTTP permite forzarla on-demand para auditorías.
    """
    ep_result = await db.execute(select(Episode).where(Episode.id == episode_id))
    ep = ep_result.scalar_one_or_none()
    if ep is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Episode {episode_id} no encontrado",
        )

    # Gate A0.6 + HU-017: mismo gate que get_episode (dueño, oversight o
    # miembro; sin base académica falla cerrado). NO altera la lógica de
    # verificación de la cadena — solo autoriza antes de recomputar/servir.
    await assert_puede_leer_episodio(user, ep)

    # Relee el episodio con bloqueo compartido antes de leer los eventos: el
    # worker escribe con FOR UPDATE, así que hasta el fin de la transacción el
    # conteo, el último hash y los eventos corresponden al mismo momento.
    # `populate_existing` pisa lo cargado en la primera lectura.
    locked_result = await db.execute(
        select(Episode)
        .where(Episode.id == episode_id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    ep = locked_result.scalar_one()

    events_result = await db.execute(
        select(Event).where(Event.episode_id == episode_id).order_by(Event.seq)
    )
    events = list(events_result.scalars().all())

    # Reconstruir tuplas para verify_chain_integrity:
    # (event_dict_canónico, self_hash_declarado, chain_hash_declarado)
    tuples = []
    for e in events:
        # El "event dict" usado para self_hash debe ser exactamente igual
        # al que se usó al publicarlo (contrato): los mismos campos lógicos
        event_dict = {
            "event_uuid": str(e.event_uuid),
            "episode_id": str(e.episode_id),
            "tenant_id": str(e.tenant_id),
            "seq": e.seq,
            "event_type": e.event_type,
            "ts": e.ts.isoformat().replace("+00:00", "Z"),
            "payload": e.payload,
            "prompt_system_hash": e.prompt_system_hash,
            "prompt_system_version": e.prompt_system_version,
            "classifier_config_hash": e.classifier_config_hash,
        }
        # 4º campo: prev_chain_hash persistido → el verificador coteja que cada
        # eslabón declare como anterior el chain_hash real del evento previo.
        tuples.append((event_dict, e.self_hash, e.chain_hash, e.prev_chain_hash))

    seq_perdidos = proximo_seq(ep) - ep.events_count
    check = verify_chain_against_episode(
        tuples, ep.events_count, ep.last_chain_hash, seq_perdidos=seq_perdidos
    )

    # ANV5-CTR-006: si faltan `seq`, se buscan los descartes registrados que
    # los explican. Va despues del bloqueo del episodio (el worker registra el
    # hueco con el episodio bloqueado) y solo cuando hace falta: una cadena sin
    # faltantes no consulta `dead_letters`.
    huecos: list[HuecoRegistrado] = []
    if check.seqs_faltantes:
        huecos = await _huecos_registrados(db, episode_id, set(check.seqs_faltantes))
        check = verify_chain_against_episode(
            tuples,
            ep.events_count,
            ep.last_chain_hash,
            seq_perdidos=seq_perdidos,
            huecos_registrados=[(h.seq_desde, h.seq_hasta) for h in huecos],
        )

    return ChainVerificationResult(
        episode_id=episode_id,
        valid=check.valid,
        events_count=len(events),
        failing_seq=check.failing_seq,
        integrity_compromised=ep.integrity_compromised,
        message=check.message(),
        hashes_validos=check.hashes_validos,
        seq_contiguo=check.seq_contiguo,
        conteo_coincide=check.conteo_coincide,
        ancla_coincide=check.ancla_coincide,
        estado_cadena=check.estado,
        seqs_faltantes=len(check.seqs_faltantes),
        huecos_registrados=huecos,
        seqs_sin_registro=list(check.seqs_sin_registro[:MAX_SEQS_LISTADOS]),
    )


def _causa_registrada(error_reason: str) -> str:
    """Rotulo `[causa]` con el que el worker encabeza `error_reason`.

    Solo se devuelve el rotulo: el resto del texto es el error interno y no se
    expone por la API.
    """
    if error_reason.startswith("[") and "]" in error_reason:
        return error_reason[1 : error_reason.index("]")]
    return "sin_rotulo"


async def _huecos_registrados(
    db: AsyncSession, episode_id: UUID, faltantes: set[int]
) -> list[HuecoRegistrado]:
    """Descartes de `dead_letters` del episodio que registran un hueco.

    Devuelve solo los que cubren al menos un `seq` que realmente falta: una
    fila cuyo rango esta ocupado por eventos persistidos no explica nada.
    """
    result = await db.execute(
        select(DeadLetter)
        .where(DeadLetter.episode_id == episode_id)
        .where(DeadLetter.hueco_desde.is_not(None))
        .where(DeadLetter.hueco_hasta.is_not(None))
        .order_by(DeadLetter.hueco_desde, DeadLetter.id)
    )
    huecos: list[HuecoRegistrado] = []
    for dl in result.scalars().all():
        desde, hasta = dl.hueco_desde, dl.hueco_hasta
        if desde is None or hasta is None or desde > hasta:
            continue
        if not any(desde <= s <= hasta for s in faltantes):
            continue
        huecos.append(
            HuecoRegistrado(
                seq_desde=desde,
                seq_hasta=hasta,
                dead_letter_id=dl.id,
                event_uuid=dl.event_uuid,
                seq_del_evento=dl.seq,
                causa=_causa_registrada(dl.error_reason),
                descartado_en=dl.moved_to_dlq_at,
            )
        )
    return huecos


# ADR-031 (D.4): aliases publicos de los endpoints de read/verify del CTR
# bajo `/api/v1/audit/episodes/...`. Apuntan a las mismas funciones del
# router legacy — cero duplicacion de logica. Los aliases existen para que
# el api-gateway (ROUTE_MAP) pueda enrutarlos al ctr-service sin chocar con
# el prefix `/api/v1/episodes` que ya esta tomado por el tutor-service.
audit_router.add_api_route(
    "/episodes/{episode_id}",
    get_episode,
    methods=["GET"],
    response_model=EpisodeWithEvents,
    name="audit_get_episode",
)
audit_router.add_api_route(
    "/episodes/{episode_id}/verify",
    verify_episode_chain,
    methods=["POST"],
    response_model=ChainVerificationResult,
    name="audit_verify_episode_chain",
)
