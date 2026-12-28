"""Journal append-only de attestations en JSONL (ADR-021).

Estructura del archivo:
    {log_dir}/attestations-YYYY-MM-DD.jsonl
        donde YYYY-MM-DD es el dia UTC del `ts_attested` (no del `ts_episode_closed`,
        para evitar ambiguedad cross-day).

Cada linea es un attestation completo serializado como JSON. El archivo es
**append-only**: nunca se hace seek/truncate. Se rota diariamente.

POSIX/Windows write con `O_APPEND` flag es atomico para writes < PIPE_BUF (~4KB).
Cada attestation serializado es ~500 bytes, por lo que NO se necesita lock
explicito siempre y cuando solo escriba un consumer (single-consumer del stream
Redis). Si en el futuro se introduce paralelismo, agregar `filelock` package.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

logger = logging.getLogger(__name__)


class Attestation(BaseModel):
    """Una linea del journal — el registro completo y firmado de un episode close."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    episode_id: str = Field(description="UUID lowercase con dashes")
    tenant_id: str = Field(description="UUID lowercase con dashes")
    final_chain_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    total_events: int = Field(ge=1)
    ts_episode_closed: str = Field(description="ISO-8601 UTC con sufijo Z")
    ts_attested: str = Field(description="ISO-8601 UTC con sufijo Z; momento del firmado")
    signer_pubkey_id: str = Field(min_length=12, max_length=12)
    signature: str = Field(pattern=r"^[a-f0-9]{128}$")
    schema_version: str = "1.0.0"


def now_utc_z() -> str:
    """Timestamp UTC en ISO-8601 con sufijo Z (formato canonico del piloto)."""
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def attestation_log_path(log_dir: Path, day: datetime | str) -> Path:
    """Path del JSONL del dia. `day` es datetime UTC o string YYYY-MM-DD."""
    day_str = day.strftime("%Y-%m-%d") if isinstance(day, datetime) else day
    return log_dir / f"attestations-{day_str}.jsonl"


def append_attestation(log_dir: Path, attestation: Attestation) -> Path:
    """Appendea la attestation al JSONL del dia (UTC del `ts_attested`).

    Devuelve el path del archivo escrito. Crea `log_dir` si no existe.
    Levanta ValueError si `ts_attested` no es ISO-8601 valido.
    """
    log_dir.mkdir(parents=True, exist_ok=True)

    # `ts_attested` ya viene formateado con `Z`; lo parseamos para extraer la fecha
    # de manera robusta sin asumir longitud del string.
    iso = attestation.ts_attested.replace("Z", "+00:00")
    dt = datetime.fromisoformat(iso)
    day = dt.astimezone(UTC).strftime("%Y-%m-%d")

    path = log_dir / f"attestations-{day}.jsonl"
    line = json.dumps(attestation.model_dump(), separators=(",", ":")) + "\n"

    # Append atomico (O_APPEND). Single-consumer => no race.
    with path.open("a", encoding="utf-8") as f:
        f.write(line)

    return path


def read_attestations_for_date(log_dir: Path, day: str) -> list[Attestation]:
    """Lee y parsea el JSONL del dia `YYYY-MM-DD`. Devuelve [] si no existe."""
    path = log_dir / f"attestations-{day}.jsonl"
    if not path.exists():
        return []
    return [
        Attestation.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def raw_jsonl_for_date(log_dir: Path, day: str) -> str | None:
    """Devuelve el JSONL crudo del dia (para `GET /attestations/{date}`).

    None si no existe. Util para que el endpoint sirva el log textual sin
    re-serializar — preserva bit-exact lo escrito.
    """
    path = log_dir / f"attestations-{day}.jsonl"
    if not path.exists():
        return None
    return path.read_text(encoding="utf-8")


# ── Indice por episodio (ANV5-CTR-002) ────────────────────────────────


@dataclass(frozen=True)
class ResultadoDeCotejo:
    """Que hacer con un pedido segun lo que el journal ya tiene del episodio.

    - `nuevo`: el episodio no tiene attestation. Se firma.
    - `repetido`: ya hay una attestation con exactamente los mismos datos
      firmados. No se firma ni se agrega otra linea; `existente` es la que hay.
    - `conflicto`: el episodio ya tiene attestation y el pedido trae otros
      datos. No se firma.
    """

    estado: Literal["nuevo", "repetido", "conflicto"]
    existente: Attestation | None = None


class IndiceDeJournal:
    """Indice en memoria `episode_id -> attestations` de un directorio de JSONL.

    Se arma leyendo todos los `attestations-*.jsonl` y despues solo los bytes
    nuevos de cada archivo: guarda hasta donde leyo. Por eso sirve tambien si
    otro proceso (el HTTP o el consumer) agrega lineas al mismo directorio.

    Una linea que no se puede leer se saltea con un log de error: no bloquea
    las attestations de los demas episodios. Una linea sin salto final (escritura
    a medias) se deja para la pasada siguiente.
    """

    def __init__(self, log_dir: Path) -> None:
        self.log_dir = log_dir
        self._leido: dict[Path, int] = {}
        self._por_episodio: dict[str, list[Attestation]] = {}

    def refrescar(self) -> None:
        if not self.log_dir.exists():
            return
        for path in sorted(self.log_dir.glob("attestations-*.jsonl")):
            desde = self._leido.get(path, 0)
            tamano = path.stat().st_size
            if tamano == desde:
                continue
            if tamano < desde:
                # El journal es append-only: esto no deberia pasar. Se relee
                # entero; lo ya indexado se conserva.
                logger.error(
                    "journal_achicado archivo=%s antes=%d ahora=%d", path.name, desde, tamano
                )
                desde = 0
            with path.open("rb") as f:
                f.seek(desde)
                datos = f.read()
            fin = datos.rfind(b"\n")
            if fin < 0:
                continue
            for linea in datos[: fin + 1].splitlines():
                if linea.strip():
                    self._indexar(path, linea)
            self._leido[path] = desde + fin + 1

    def _indexar(self, path: Path, linea: bytes) -> None:
        try:
            att = Attestation.model_validate_json(linea)
        except ValidationError:
            logger.error("journal_linea_ilegible archivo=%s", path.name)
            return
        existentes = self._por_episodio.setdefault(att.episode_id.lower(), [])
        if att not in existentes:
            existentes.append(att)

    def cotejar(
        self,
        *,
        episode_id: str,
        tenant_id: str,
        final_chain_hash: str,
        total_events: int,
        ts_episode_closed: str,
    ) -> ResultadoDeCotejo:
        """Relee lo nuevo del journal y compara el pedido con lo ya firmado.

        Dos pedidos son el mismo si coinciden todos los datos que entran al
        buffer firmado (tenant, hash final, total de eventos y `ts` de cierre).
        """
        self.refrescar()
        existentes = self._por_episodio.get(episode_id.lower(), [])
        if not existentes:
            return ResultadoDeCotejo("nuevo")
        for att in existentes:
            if (
                att.tenant_id.lower() == tenant_id.lower()
                and att.final_chain_hash == final_chain_hash
                and att.total_events == total_events
                and att.ts_episode_closed == ts_episode_closed
            ):
                return ResultadoDeCotejo("repetido", att)
        return ResultadoDeCotejo("conflicto", existentes[0])


_INDICES: dict[Path, IndiceDeJournal] = {}


def indice_para(log_dir: Path) -> IndiceDeJournal:
    """Indice del directorio, uno por proceso y por directorio."""
    indice = _INDICES.get(log_dir)
    if indice is None:
        indice = _INDICES[log_dir] = IndiceDeJournal(log_dir)
    return indice
