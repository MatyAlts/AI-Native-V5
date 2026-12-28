"""Canonicalización criptográfica y verificación de cadena.

La serialización canónica es la clave del hashing determinista. Usamos
JSON con `sort_keys=True`, `ensure_ascii=False`, `separators=(',', ':')`
para que el mismo objeto lógico produzca siempre los mismos bytes.

El módulo re-exporta primitivas de `platform_contracts` para tener una
API estable en el servicio.
"""

from __future__ import annotations

import hashlib
import itertools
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


# Estados de una cadena contrastada con su episodio (ANV5-CTR-006).
CADENA_INTEGRA = "integra"
CADENA_CON_HUECOS_REGISTRADOS = "con_huecos_registrados"
CADENA_INVALIDA = "invalida"

# Cuantos `seq` sin registro se listan como maximo en el resultado.
MAX_SEQS_LISTADOS = 100


@dataclass(frozen=True)
class EpisodeChainCheck:
    """Resultado de contrastar una cadena con el estado del episodio.

    `seq_contiguo` conserva su significado: los eventos persistidos tienen
    `seq` 0..n-1. Con huecos es False aunque todos esten registrados.

    ANV5-CTR-006 agrega el detalle de los `seq` que faltan:
      - `seqs_faltantes`: los `seq` menores al proximo esperado
        (`events_count + seq_perdidos`) que no tienen evento persistido.
      - `seqs_sin_registro`: los faltantes que ningun descarte registrado en
        `dead_letters` explica. Cualquiera de estos es falla de integridad.
      - `orden_valido`: los `seq` persistidos son crecientes, sin repetir y
        menores al proximo esperado.
    """

    hashes_validos: bool
    seq_contiguo: bool
    conteo_coincide: bool
    ancla_coincide: bool
    failing_seq: int | None = None
    seqs_faltantes: tuple[int, ...] = ()
    seqs_sin_registro: tuple[int, ...] = ()
    orden_valido: bool = True

    @property
    def estado(self) -> str:
        """`integra`, `con_huecos_registrados` o `invalida`."""
        base = self.hashes_validos and self.conteo_coincide and self.ancla_coincide
        if base and self.seq_contiguo and not self.seqs_faltantes:
            return CADENA_INTEGRA
        if base and self.orden_valido and self.seqs_faltantes and not self.seqs_sin_registro:
            return CADENA_CON_HUECOS_REGISTRADOS
        return CADENA_INVALIDA

    @property
    def valid(self) -> bool:
        """True solo si la traza esta completa e intacta.

        Una cadena con huecos registrados NO es `valid`: lo persistido encadena
        bien, pero faltan eventos, y quien lea solo este campo no debe concluir
        que la traza esta completa. La diferencia con una cadena rota esta en
        `estado`.
        """
        return self.estado == CADENA_INTEGRA

    def message(self) -> str:
        estado = self.estado
        if estado == CADENA_INTEGRA:
            return "Cadena íntegra"
        if estado == CADENA_CON_HUECOS_REGISTRADOS:
            return (
                "Traza incompleta con registro: "
                f"{_plural(len(self.seqs_faltantes), 'falta', 'faltan')} "
                f"{len(self.seqs_faltantes)} seq ({_rangos(self.seqs_faltantes)}), "
                "explicados por eventos descartados que constan en dead_letters. "
                "Los eventos persistidos encadenan correctamente; "
                "no es evidencia de manipulación"
            )
        fallos: list[str] = []
        if not self.hashes_validos:
            fallos.append(
                f"hashes: recomputado no coincide con persistido en seq={self.failing_seq}"
            )
        if not self.seq_contiguo:
            fallos.append("secuencia: seq no contiguo desde 0")
        if not self.orden_valido:
            fallos.append("secuencia: seq repetido, desordenado o fuera de rango")
        if self.seqs_sin_registro:
            fallos.append(
                "secuencia: falta seq sin registro en dead_letters "
                f"({_rangos(self.seqs_sin_registro)})"
            )
        if not self.conteo_coincide:
            fallos.append("conteo: no coincide con events_count del episodio")
        if not self.ancla_coincide:
            fallos.append("ancla: el último chain_hash no coincide con last_chain_hash")
        return "Cadena inválida (" + "; ".join(fallos) + ")"


def _plural(n: int, singular: str, plural: str) -> str:
    return singular if n == 1 else plural


def _rangos(seqs: Sequence[int], maximo: int = 10) -> str:
    """`[3, 4, 5, 9]` -> `"3-5, 9"`. Corta en `maximo` rangos."""
    partes: list[str] = []
    inicio = previo = None
    for s in [*sorted(seqs), None]:
        if previo is not None and s is not None and s == previo + 1:
            previo = s
            continue
        if inicio is not None:
            partes.append(str(inicio) if inicio == previo else f"{inicio}-{previo}")
        inicio = previo = s
    if len(partes) > maximo:
        partes = [*partes[:maximo], "..."]
    return ", ".join(partes)


def verify_chain_against_episode(
    events: Sequence[tuple[dict[str, Any], str, str, str]],
    events_count: int,
    last_chain_hash: str | None,
    seq_perdidos: int = 0,
    huecos_registrados: Sequence[tuple[int, int]] = (),
) -> EpisodeChainCheck:
    """Verifica la cadena y la contrasta con el estado del episodio.

    Además de la coherencia eslabón a eslabón (`verify_chain_integrity`, que
    no se modifica), exige que `n` sea el `events_count` del episodio y que el
    último `chain_hash` sea el `last_chain_hash` registrado (GENESIS_HASH si no
    hay eventos).

    Sobre la secuencia: sin `seq_perdidos` exige `seq` 0..n-1 sin huecos, como
    siempre. Con `seq_perdidos` (ANV5-CTR-006) los `seq` van de 0 a
    `events_count + seq_perdidos - 1` y los que faltan tienen que caer dentro
    de algun rango de `huecos_registrados` (`(desde, hasta)` inclusive, de
    `dead_letters`); un faltante fuera de esos rangos es falla de integridad.
    La cadena de hashes se verifica igual: el evento posterior a un hueco
    declara como anterior el `chain_hash` del ultimo evento persistido, asi
    que borrar un evento del medio sigue rompiendo los hashes aunque alguien
    escriba un hueco que lo "explique".
    """
    hashes_validos, failing = verify_chain_integrity(events)
    seqs = [ev[0].get("seq") for ev in events]
    seq_contiguo = seqs == list(range(len(events)))
    conteo_coincide = len(events) == events_count
    ultimo = events[-1][2] if events else GENESIS_HASH
    esperado = last_chain_hash if last_chain_hash is not None else GENESIS_HASH
    ancla_coincide = ultimo == esperado

    proximo = events_count + max(seq_perdidos, 0)
    enteros = [s for s in seqs if isinstance(s, int) and not isinstance(s, bool)]
    orden_valido = (
        len(enteros) == len(seqs)
        and all(a < b for a, b in itertools.pairwise(enteros))
        and all(0 <= s < proximo for s in enteros)
    )
    presentes = set(enteros)
    faltantes = tuple(s for s in range(proximo) if s not in presentes)
    sin_registro = tuple(
        s for s in faltantes if not any(desde <= s <= hasta for desde, hasta in huecos_registrados)
    )
    return EpisodeChainCheck(
        hashes_validos=hashes_validos,
        seq_contiguo=seq_contiguo,
        conteo_coincide=conteo_coincide,
        ancla_coincide=ancla_coincide,
        failing_seq=failing,
        seqs_faltantes=faltantes,
        seqs_sin_registro=sin_registro,
        orden_valido=orden_valido,
    )
