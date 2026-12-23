"""Schemas de request/response del ctr-service.

Los schemas de los EVENTOS como tales viven en packages/contracts
(compartidos entre emisor y consumer). Acá solo tenemos los schemas
de la API HTTP del servicio (publicar, leer episodio completo,
verificar integridad).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class EventPublishRequest(BaseModel):
    """Request para publicar un evento al stream (sync API).

    El cliente normalmente es el tutor-service. El payload ya debe venir
    validado estructuralmente contra el schema del event_type correspondiente.
    """

    event_uuid: UUID
    episode_id: UUID
    tenant_id: UUID
    seq: int = Field(ge=0)
    event_type: str
    ts: datetime
    payload: dict[str, Any]
    prompt_system_hash: str = Field(min_length=64, max_length=64)
    prompt_system_version: str
    classifier_config_hash: str = Field(min_length=64, max_length=64)


class EventPublishResponse(BaseModel):
    message_id: str
    partition: int


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    event_uuid: UUID
    episode_id: UUID
    seq: int
    event_type: str
    ts: datetime
    payload: dict[str, Any]
    self_hash: str
    chain_hash: str
    prev_chain_hash: str
    prompt_system_hash: str
    prompt_system_version: str
    classifier_config_hash: str
    persisted_at: datetime


class EpisodeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    comision_id: UUID
    student_pseudonym: UUID
    problema_id: UUID
    estado: str
    opened_at: datetime
    closed_at: datetime | None
    events_count: int
    last_chain_hash: str
    integrity_compromised: bool
    prompt_system_hash: str
    classifier_config_hash: str
    curso_config_hash: str


class EpisodeWithEvents(EpisodeOut):
    events: list[EventOut]


class OpenEpisodeMatch(BaseModel):
    """Episodio sin cerrar (open|paused) que matchea un contexto de apertura.

    Devuelto por el lookup de idempotencia del tutor-service (fix episodios
    fantasma, 2026-06-17). `ejercicio_id` sale de `Episode.meta` (None para TP
    monolítica).
    """

    episode_id: UUID
    estado: str
    problema_id: UUID
    ejercicio_id: UUID | None = None


class ClosedEpisodeMatch(BaseModel):
    """Episodio CERRADO más reciente que matchea un contexto de apertura.

    Devuelto por el lookup de reapertura del tutor-service (Mejora 2 ·
    REAPERTURA, fix-pdf-auditoria-qa, 2026-09-23): cuando el alumno reabre un
    ejercicio ya cerrado, el episodio NUEVO no tiene código propio todavía —
    este match le dice al tutor-service de qué episodio cerrado heredar el
    último snapshot. Mismo shape que `OpenEpisodeMatch`; `ejercicio_id` sale
    de `Episode.meta` (None para TP monolítica).
    """

    episode_id: UUID
    estado: str
    problema_id: UUID
    ejercicio_id: UUID | None = None


class ChainVerificationResult(BaseModel):
    episode_id: UUID
    valid: bool
    events_count: int
    failing_seq: int | None = None
    integrity_compromised: bool
    message: str
    hashes_validos: bool = True
    seq_contiguo: bool = True
    conteo_coincide: bool = True
    ancla_coincide: bool = True
