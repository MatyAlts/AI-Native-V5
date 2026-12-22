"""Canonicalización criptográfica y verificación de cadena.

La serialización canónica es la clave del hashing determinista. Usamos
JSON con `sort_keys=True`, `ensure_ascii=False`, `separators=(',', ':')`
para que el mismo objeto lógico produzca siempre los mismos bytes.

El módulo re-exporta primitivas de `platform_contracts` para tener una
API estable en el servicio.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from ctr_service.metrics import ctr_self_hash_compute_seconds
from ctr_service.models.base import GENESIS_HASH


def canonicalize(obj: Any) -> bytes:
    """Serialización canónica determinista del payload."""
    return json.dumps(
        obj,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        default=_json_default,
    ).encode("utf-8")


def _json_default(o: Any) -> str:
    if isinstance(o, UUID):
        return str(o)
    if isinstance(o, datetime):
        # ISO-8601 con Z para UTC explícito
        return o.isoformat().replace("+00:00", "Z")
    raise TypeError(f"No serializable: {type(o)}")


def compute_self_hash(event: dict[str, Any]) -> str:
    """SHA-256 del evento serializado canónicamente.

    Excluye los campos `self_hash`, `chain_hash`, `prev_chain_hash`,
    `persisted_at` e `id` (metadata de cadena calculados después).

    Relación con la Sección 7.3 de la tesis
    ----------------------------------------
    La tesis enuncia:
        hash_evento_n = SHA-256(contenido_n || hash_evento_{n-1} || hash_prompt_sistema)

    La implementación separa en dos pasos equivalentes en propiedad:
        self_hash_n  = SHA-256(canonicalize(evento_n))
        chain_hash_n = SHA-256(self_hash_n || chain_hash_{n-1})

    El `prompt_system_hash` no se concatena como tercer bloque literal: entra como
    campo del `evento_n` (ver Event.prompt_system_hash en models/event.py). Como
    `canonicalize()` incluye todos los campos del evento salvo metadatos de cadena
    (self_hash, chain_hash, prev_chain_hash, persisted_at, id), el hash del prompt
    vigente queda incorporado a self_hash y por ende a chain_hash. La propiedad
    auditada por la tesis — "si cambia el prompt entre dos eventos, se detecta en
    la cadena" — se preserva bit a bit.

    También se incluye `classifier_config_hash` en cada evento (no mencionado en
    7.3 pero requerido por el principio de reproducibilidad 7.1.4: permite
    reclasificar con otro profile y producir cadena distinguible).
    """
    start = time.perf_counter()
    clean = {
        k: v
        for k, v in event.items()
        if k not in {"self_hash", "chain_hash", "prev_chain_hash", "persisted_at", "id"}
    }
    digest = hashlib.sha256(canonicalize(clean)).hexdigest()
    # Métrica: latencia del compute. Sin labels — la cardinalidad por
    # event_type no aporta y agregaría 15+ buckets duplicados.
    ctr_self_hash_compute_seconds.record(time.perf_counter() - start)
    return digest


def compute_chain_hash(self_hash: str, prev_chain_hash: str | None) -> str:
    """chain_hash = SHA-256(self_hash || prev_chain_hash)

    El primer evento de un episodio usa GENESIS_HASH como prev.
    """
    prev = prev_chain_hash if prev_chain_hash is not None else GENESIS_HASH
    combined = f"{self_hash}{prev}".encode()
    return hashlib.sha256(combined).hexdigest()


def verify_chain_integrity(
    events: Sequence[tuple[dict[str, Any], str, str] | tuple[dict[str, Any], str, str, str]],
) -> tuple[bool, int | None]:
    """Verifica que la cadena de eventos sea íntegra.

    Args:
        events: lista de (event_payload, self_hash, chain_hash) —o, con el
                anclaje explícito hacia atrás, (event_payload, self_hash,
                chain_hash, prev_chain_hash)— en orden estricto por seq.
                Cuando la tupla trae el 4º campo (prev_chain_hash persistido),
                se verifica además que cada eslabón declare como anterior el
                chain_hash real del evento previo. Las tuplas de 3 campos
                conservan el comportamiento anterior (retrocompatibilidad de
                fixtures/golden hashes).

    Returns:
        (valid, failing_index).
        valid=True → cadena íntegra.
        valid=False → falla; failing_index apunta al evento que rompe.
    """
    prev_chain = GENESIS_HASH
    for i, ev in enumerate(events):
        event, declared_self, declared_chain = ev[0], ev[1], ev[2]
        declared_prev = ev[3] if len(ev) > 3 else None
        # Re-computar self_hash del payload declarado
        computed_self = compute_self_hash(event)
        if computed_self != declared_self:
            return False, i
        # Verificar el eslabón hacia atrás: el prev_chain_hash PERSISTIDO en el
        # evento debe coincidir con el chain_hash real del anterior (el que
        # venimos acarreando). Sin esto, alterar la columna prev_chain_hash de
        # una fila —sin tocar self_hash ni chain_hash— pasaba inadvertido: el
        # campo se persistía pero nadie lo cotejaba. Verifica el tercero de los
        # tres campos criptográficos que la Tabla 2 presenta como parte del
        # sellado (observación del dictamen CoNaIISI, 2026-08-25).
        if declared_prev is not None and declared_prev != prev_chain:
            return False, i
        # Re-computar chain_hash con el prev que venimos acarreando
        computed_chain = compute_chain_hash(declared_self, prev_chain)
        if computed_chain != declared_chain:
            return False, i
        prev_chain = declared_chain
    return True, None


@dataclass(frozen=True)
class EpisodeChainCheck:
    """Resultado de contrastar una cadena con el estado del episodio."""

    hashes_validos: bool
    seq_contiguo: bool
    conteo_coincide: bool
    ancla_coincide: bool
    failing_seq: int | None = None

    @property
    def valid(self) -> bool:
        return (
            self.hashes_validos
            and self.seq_contiguo
            and self.conteo_coincide
            and self.ancla_coincide
        )

    def message(self) -> str:
        if self.valid:
            return "Cadena íntegra"
        fallos: list[str] = []
        if not self.hashes_validos:
            fallos.append(
                f"hashes: recomputado no coincide con persistido en seq={self.failing_seq}"
            )
        if not self.seq_contiguo:
            fallos.append("secuencia: seq no contiguo desde 0")
        if not self.conteo_coincide:
            fallos.append("conteo: no coincide con events_count del episodio")
        if not self.ancla_coincide:
            fallos.append("ancla: el último chain_hash no coincide con last_chain_hash")
        return "Cadena inválida (" + "; ".join(fallos) + ")"


def verify_chain_against_episode(
    events: Sequence[tuple[dict[str, Any], str, str, str]],
    events_count: int,
    last_chain_hash: str | None,
) -> EpisodeChainCheck:
    """Verifica la cadena y la contrasta con el estado del episodio.

    Además de la coherencia eslabón a eslabón (`verify_chain_integrity`, que
    no se modifica), exige que `seq` sea 0..n-1 sin huecos, que `n` sea el
    `events_count` del episodio y que el último `chain_hash` sea el
    `last_chain_hash` registrado (GENESIS_HASH si no hay eventos).
    """
    hashes_validos, failing = verify_chain_integrity(events)
    seqs = [ev[0].get("seq") for ev in events]
    seq_contiguo = seqs == list(range(len(events)))
    conteo_coincide = len(events) == events_count
    ultimo = events[-1][2] if events else GENESIS_HASH
    esperado = last_chain_hash if last_chain_hash is not None else GENESIS_HASH
    ancla_coincide = ultimo == esperado
    return EpisodeChainCheck(
        hashes_validos=hashes_validos,
        seq_contiguo=seq_contiguo,
        conteo_coincide=conteo_coincide,
        ancla_coincide=ancla_coincide,
        failing_seq=failing,
    )
