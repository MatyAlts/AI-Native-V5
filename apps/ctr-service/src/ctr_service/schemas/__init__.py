"""Schemas de request/response del ctr-service.

Los schemas de los EVENTOS como tales viven en packages/contracts
(compartidos entre emisor y consumer). Acá solo tenemos los schemas
de la API HTTP del servicio (publicar, leer episodio completo,
verificar integridad).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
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
    # ANV5-CTR-006. `events_count` es la cantidad de eventos persistidos.
    # `seq_perdidos` son los `seq` que quedaron sin ocupar por eventos
    # descartados, y `proximo_seq` (= events_count + seq_perdidos) es el `seq`
    # que la cadena espera para el proximo evento: quien emite al CTR usa este
    # campo, no `events_count`.
    seq_perdidos: int = 0
    proximo_seq: int | None = None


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


class HuecoRegistrado(BaseModel):
    """Rango de `seq` sin evento persistido, explicado por un descarte a la DLQ."""

    seq_desde: int
    seq_hasta: int
    # Datos de la fila de `dead_letters` que lo explica.
    dead_letter_id: int
    event_uuid: UUID
    seq_del_evento: int
    causa: str
    descartado_en: datetime


class ChainVerificationResult(BaseModel):
    """Resultado de verificar la cadena de un episodio.

    `valid` es True solo con la traza completa e intacta. ANV5-CTR-006: un
    episodio al que le faltan `seq` por eventos descartados a la DLQ da
    `valid=false` con `estado_cadena="con_huecos_registrados"`: los eventos
    persistidos encadenan bien (`hashes_validos`, `conteo_coincide` y
    `ancla_coincide` en true) pero la traza esta incompleta. Un `seq` que falta
    sin registro en `dead_letters` da `estado_cadena="invalida"`.
    """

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
    estado_cadena: Literal["integra", "con_huecos_registrados", "invalida"] = "integra"
    # Cantidad de `seq` sin evento persistido (registrados o no).
    seqs_faltantes: int = 0
    huecos_registrados: list[HuecoRegistrado] = Field(default_factory=list)
    # Primeros `seq` que faltan sin registro (hasta 100).
    seqs_sin_registro: list[int] = Field(default_factory=list)
