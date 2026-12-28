"""verify-attestations.py — verifica un journal de attestations (ADR-021).

Tool CLI standalone para auditores externos. Hace tres cosas:

1. Firmas: cada linea de `attestations-YYYY-MM-DD.jsonl` tiene que estar
   firmada con una clave del llavero.
2. Duplicados: un episodio con dos lineas que dicen cosas distintas es un
   error. La misma attestation escrita dos veces solo se advierte.
3. Cruce con la base del CTR (opcional, solo lectura): cada cierre de la base
   tiene su attestation y cada attestation tiene su cierre, con el mismo hash.

Uso:
    # Firmas y duplicados
    uv run python scripts/verify-attestations.py \\
        --jsonl-dir ./attestations/ --pubkey-pem ./pubkey.pem

    # En la plataforma (llega a la base): exportar los cierres del CTR
    export CTR_AUDIT_DB_URL=...   # nunca en un archivo
    uv run python scripts/verify-attestations.py \\
        --exportar-cierres cierres.csv --ctr-db-url-env CTR_AUDIT_DB_URL

    # Donde esta el journal: cruzar con la exportacion
    uv run python scripts/verify-attestations.py \\
        --jsonl-dir ./attestations/ --pubkey-pem ./pubkey.pem \\
        --cruce-export cierres.csv

    # Con la clave de ejemplo del repo (solo desarrollo)
    uv run python scripts/verify-attestations.py --modo-desarrollo \\
        --jsonl-dir apps/integrity-attestation-service/attestations/ \\
        --pubkey-pem apps/integrity-attestation-service/dev-keys/dev-public.pem

Exit codes:
    0 — la verificacion paso
    1 — la verificacion fallo: firma invalida, firmante fuera del llavero,
        linea malformada, duplicados en conflicto, duplicados identicos con
        `--estricto`, o diferencias en el cruce con la base
    2 — error de uso o de I/O (directorio inexistente o sin journals, PEM
        corrupto, clave de ejemplo sin `--modo-desarrollo`, huella que no
        coincide, exportacion ilegible, base inaccesible)

Llavero: `--pubkey-pem` se puede repetir (o usar `--keyring-dir` con varios
`*.pem`); solo se verifican lineas cuyo `signer_pubkey_id` este en el llavero.
Un directorio sin journals sale con 2, salvo `--permitir-vacio`.

Formato de la exportacion de cierres (`cierres_ctr_v1`): una fila por evento
`episodio_cerrado`, con las columnas de `COLUMNAS_EXPORT`. CSV con encabezado,
o JSON (`{"formato": "cierres_ctr_v1", "cierres": [...]}`).

Diseno bit-exact con el servicio: reusamos `compute_canonical_buffer` y
`verify_buffer` del modulo `integrity_attestation_service.services.signing`.
Si un auditor quisiera reimplementar la tool en otro lenguaje (Go, Rust),
el ADR-021 documenta el buffer canonico bit-a-bit suficiente para reproducir
las verificaciones sin acceso al codigo Python.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import os
import sys
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

# El monorepo uv instala todos los packages editables en el venv comun.
# `import integrity_attestation_service` funciona desde cualquier lado al
# correr con `uv run`.
from integrity_attestation_service.services.signing import (
    DEV_PUBKEY_ID,
    compute_canonical_buffer,
    compute_signer_pubkey_id,
    load_public_key,
    verify_buffer,
)

FORMATO_EXPORT = "cierres_ctr_v1"

# Una fila por evento `episodio_cerrado` de la base del CTR.
COLUMNAS_EXPORT = (
    "episode_id",  # UUID del episodio
    "tenant_id",  # UUID del tenant
    "estado",  # estado actual del episodio (closed, open, paused, ...)
    "total_events",  # seq del evento de cierre + 1
    "final_chain_hash",  # chain_hash del evento seq = total_events - 1
    "ts_episode_closed",  # ts del evento de cierre, ISO-8601 UTC con Z
    "closed_at",  # cuando se persistio el cierre, ISO-8601 UTC con Z
    "cadena_completa",  # true si la cadena del episodio verifica entera
)

_DISPLAY_LIMIT = 10  # cuantos casos listar antes de truncar
_LOTE_DE_EPISODIOS = 200  # episodios por consulta de eventos


def _print_ok(msg: str) -> None:
    print(f"[OK]   {msg}")


def _print_fail(msg: str) -> None:
    print(f"[FAIL] {msg}", file=sys.stderr)


def _print_warn(msg: str) -> None:
    print(f"[WARN] {msg}")


def _print_fatal(msg: str) -> None:
    print(f"[FATAL] {msg}", file=sys.stderr)


class EntradaError(Exception):
    """Entrada ilegible o inaccesible: el script sale con 2."""


def _listar(titulo: str, casos: list[str], *, falla: bool) -> None:
    """Imprime un grupo de casos, truncado a `_DISPLAY_LIMIT`."""
    if not casos:
        return
    imprimir = _print_fail if falla else _print_warn
    imprimir(f"{titulo}: {len(casos)}")
    destino = sys.stderr if falla else sys.stdout
    for caso in casos[:_DISPLAY_LIMIT]:
        print(f"  - {caso}", file=destino)
    if len(casos) > _DISPLAY_LIMIT:
        print(f"  (... y {len(casos) - _DISPLAY_LIMIT} mas)", file=destino)


# ── Firmas ─────────────────────────────────────────────────────────────


def huella_sha256(public_key: Any) -> str:
    """SHA-256 completo de los 32 bytes de la clave publica.

    Sus primeros 12 caracteres son el `signer_pubkey_id` de cada linea.
    """
    raw = public_key.public_bytes(encoding=Encoding.Raw, format=PublicFormat.Raw)
    return hashlib.sha256(raw).hexdigest()


def _verify_line(
    raw_line: str,
    keyring: dict[str, Any],
    *,
    verbose: bool,
) -> tuple[bool, dict | None]:
    """Verifica una linea JSON contra el llavero {signer_pubkey_id: clave}.

    Devuelve (ok, attestation_parseada_o_None).
    """
    try:
        att = json.loads(raw_line)
    except json.JSONDecodeError as e:
        _print_fail(f"JSON invalido: {e}")
        return False, None
    if not isinstance(att, dict):
        _print_fail("linea que no es un objeto JSON")
        return False, None

    episode_id = att.get("episode_id", "<sin-episode_id>")

    # Solo se aceptan firmantes presentes en el llavero: una linea firmada con
    # una clave que no esta en el llavero no puede verificarse.
    sig_pubkey_id = att.get("signer_pubkey_id", "")
    public_key = keyring.get(sig_pubkey_id)
    if public_key is None:
        _print_fail(
            f"episode_id={episode_id} firmante {sig_pubkey_id!r} no esta en el "
            f"llavero ({', '.join(sorted(keyring))}). No se puede verificar."
        )
        return False, att

    # Reconstruir buffer canonico
    try:
        canonical = compute_canonical_buffer(
            episode_id=att["episode_id"],
            tenant_id=att["tenant_id"],
            final_chain_hash=att["final_chain_hash"],
            total_events=int(att["total_events"]),
            ts_episode_closed=att["ts_episode_closed"],
            schema_version=att.get("schema_version", "1.0.0"),
        )
    except (KeyError, ValueError, TypeError) as e:
        _print_fail(f"episode_id={episode_id} attestation malformada: {e}")
        return False, att

    # Verificar firma
    ok = verify_buffer(public_key, canonical, att.get("signature", ""))
    if ok:
        if verbose:
            _print_ok(
                f"episode_id={episode_id} ts_attested={att.get('ts_attested')} "
                f"final_chain_hash={att['final_chain_hash'][:16]}..."
            )
        return True, att
    _print_fail(
        f"episode_id={episode_id} FIRMA INVALIDA. "
        f"Posibles causas: pubkey incorrecta, attestation manipulada, "
        f"buffer canonico cambio entre runtime y este verificador."
    )
    return False, att


def _armar_llavero(args: argparse.Namespace) -> dict[str, Any]:
    """Carga las claves publicas y aplica las dos guardas de clave fijada."""
    pems: list[Path] = list(args.pubkey_pem)
    if args.keyring_dir is not None:
        if not args.keyring_dir.is_dir():
            raise EntradaError(f"No existe directorio: {args.keyring_dir}")
        pems.extend(sorted(args.keyring_dir.glob("*.pem")))
    if not pems:
        raise EntradaError("Falta --pubkey-pem o --keyring-dir")

    huellas_esperadas = {h.strip().lower() for h in args.huella_sha256}
    keyring: dict[str, Any] = {}
    for pem in pems:
        if not pem.is_file():
            raise EntradaError(f"No existe pubkey PEM: {pem}")
        try:
            key = load_public_key(pem)
        except Exception as e:
            raise EntradaError(f"Error cargando pubkey {pem}: {e}") from e
        pubkey_id = compute_signer_pubkey_id(key)
        huella = huella_sha256(key)
        if pubkey_id == DEV_PUBKEY_ID and not args.modo_desarrollo:
            raise EntradaError(
                f"{pem} es la clave de ejemplo del repositorio (pubkey_id={pubkey_id}). "
                "No sirve para auditar: cualquiera puede firmar con ella. "
                "Usar la clave institucional, o --modo-desarrollo en un entorno local."
            )
        if huellas_esperadas and huella not in huellas_esperadas:
            raise EntradaError(
                f"La huella de {pem} ({huella}) no es ninguna de las indicadas con --huella-sha256."
            )
        keyring[pubkey_id] = key
        print(f"Clave {pem.name}: pubkey_id={pubkey_id} huella_sha256={huella}")
    if args.modo_desarrollo:
        _print_warn("--modo-desarrollo: se acepta la clave de ejemplo. No vale como auditoria.")
    return keyring


# ── Duplicados ─────────────────────────────────────────────────────────


def _datos_firmados(att: dict) -> tuple[str, str, str, str]:
    """Lo que distingue dos attestations del mismo episodio."""
    return (
        str(att.get("tenant_id", "")).lower(),
        str(att.get("final_chain_hash", "")),
        str(att.get("total_events", "")),
        str(att.get("ts_episode_closed", "")),
    )


def clasificar_duplicados(
    lineas: list[dict],
) -> tuple[dict[str, int], dict[str, int]]:
    """Separa los episodios repetidos en identicos y en conflicto.

    Devuelve ({episodio: lineas} identicos, {episodio: versiones} en conflicto).
    Un episodio esta en conflicto si sus lineas difieren en tenant, hash final,
    total de eventos o `ts` de cierre.
    """
    por_episodio: dict[str, list[tuple[str, str, str, str]]] = defaultdict(list)
    for att in lineas:
        episodio = str(att.get("episode_id", "")).lower()
        if episodio:
            por_episodio[episodio].append(_datos_firmados(att))
    identicos: dict[str, int] = {}
    conflictos: dict[str, int] = {}
    for episodio, versiones in por_episodio.items():
        if len(versiones) < 2:
            continue
        distintas = len(set(versiones))
        if distintas > 1:
            conflictos[episodio] = distintas
        else:
            identicos[episodio] = len(versiones)
    return identicos, conflictos


# ── Exportacion de cierres del CTR ─────────────────────────────────────


def _iso_z(valor: Any) -> str:
    """datetime (o texto) a ISO-8601 UTC con sufijo Z; vacio si no hay valor."""
    if valor is None or valor == "":
        return ""
    if isinstance(valor, datetime):
        if valor.tzinfo is None:
            valor = valor.replace(tzinfo=UTC)
        return valor.astimezone(UTC).isoformat().replace("+00:00", "Z")
    return str(valor)


def _instante(texto: str) -> datetime | None:
    """Parsea un ISO-8601 con Z u offset. None si no se puede."""
    if not texto:
        return None
    try:
        dt = datetime.fromisoformat(texto.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def armar_cierres(
    episodios: list[dict[str, Any]],
    eventos_por_episodio: dict[str, list[dict[str, Any]]],
    verificar_cadena: Any,
) -> list[dict[str, Any]]:
    """Arma las filas de la exportacion desde filas crudas de la base.

    `episodios`: filas de `episodes` (id, tenant_id, estado, closed_at,
    events_count, last_chain_hash). `eventos_por_episodio`: filas de `events`
    de cada episodio. `verificar_cadena(tuplas, events_count, last_chain_hash)`
    es `verify_chain_against_episode` del ctr-service: la misma definicion de
    cadena completa que usa `POST /api/v1/audit/episodes/{id}/verify`.

    Sale una fila por evento `episodio_cerrado`. Un episodio en estado `closed`
    sin ese evento sale igual, con `total_events` vacio, para que el cruce lo
    informe.
    """
    filas: list[dict[str, Any]] = []
    for ep in episodios:
        episodio = str(ep["id"]).lower()
        eventos = sorted(eventos_por_episodio.get(episodio, []), key=lambda e: e["seq"])
        tuplas = []
        for e in eventos:
            payload = e["payload"]
            if isinstance(payload, str):
                payload = json.loads(payload)
            # Mismo dict que arma `verify_episode_chain` para recomputar self_hash.
            event_dict = {
                "event_uuid": str(e["event_uuid"]),
                "episode_id": str(e["episode_id"]),
                "tenant_id": str(e["tenant_id"]),
                "seq": e["seq"],
                "event_type": e["event_type"],
                "ts": _iso_z(e["ts"]),
                "payload": payload,
                "prompt_system_hash": e["prompt_system_hash"],
                "prompt_system_version": e["prompt_system_version"],
                "classifier_config_hash": e["classifier_config_hash"],
            }
            tuplas.append((event_dict, e["self_hash"], e["chain_hash"], e["prev_chain_hash"]))
        completa = bool(verificar_cadena(tuplas, ep["events_count"], ep["last_chain_hash"]).valid)
        base = {
            "episode_id": episodio,
            "tenant_id": str(ep["tenant_id"]).lower(),
            "estado": ep["estado"],
            "closed_at": _iso_z(ep["closed_at"]),
            "cadena_completa": completa,
        }
        cierres = [e for e in eventos if e["event_type"] == "episodio_cerrado"]
        for e in cierres:
            filas.append(
                {
                    **base,
                    "total_events": e["seq"] + 1,
                    "final_chain_hash": e["chain_hash"],
                    "ts_episode_closed": _iso_z(e["ts"]),
                }
            )
        if not cierres:
            filas.append(
                {**base, "total_events": "", "final_chain_hash": "", "ts_episode_closed": ""}
            )
    return filas


async def _filas_de_la_base(
    url: str, tenant_id: str | None
) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    """Lee episodios y eventos en una transaccion de solo lectura."""
    import asyncpg  # solo hace falta en el modo con base

    dsn = url.replace("postgresql+asyncpg://", "postgresql://", 1)
    conn = await asyncpg.connect(dsn)
    try:
        # REPEATABLE READ: episodios y eventos salen de la misma foto.
        async with conn.transaction(isolation="repeatable_read", readonly=True):
            if tenant_id:
                # Con un rol sujeto a RLS, sin esto no se ve ninguna fila.
                await conn.execute("SELECT set_config('app.current_tenant', $1, true)", tenant_id)
            filtro = "AND tenant_id = $1::uuid" if tenant_id else ""
            params = [tenant_id] if tenant_id else []
            episodios = [
                dict(r)
                for r in await conn.fetch(
                    f"""
                    SELECT id, tenant_id, estado, closed_at, events_count, last_chain_hash
                    FROM episodes
                    WHERE (estado = 'closed' OR id IN (
                        SELECT episode_id FROM events WHERE event_type = 'episodio_cerrado'
                    )) {filtro}
                    ORDER BY id
                    """,  # `filtro` es un literal fijo; el valor va por parametro
                    *params,
                )
            ]
            eventos: dict[str, list[dict[str, Any]]] = defaultdict(list)
            ids = [e["id"] for e in episodios]
            for i in range(0, len(ids), _LOTE_DE_EPISODIOS):
                for r in await conn.fetch(
                    """
                    SELECT episode_id, event_uuid, tenant_id, seq, event_type, ts, payload,
                           self_hash, chain_hash, prev_chain_hash,
                           prompt_system_hash, prompt_system_version, classifier_config_hash
                    FROM events
                    WHERE episode_id = ANY($1::uuid[])
                    ORDER BY episode_id, seq
                    """,
                    ids[i : i + _LOTE_DE_EPISODIOS],
                ):
                    eventos[str(r["episode_id"]).lower()].append(dict(r))
    finally:
        await conn.close()
    return episodios, eventos


def leer_cierres_de_la_base(url: str, tenant_id: str | None) -> list[dict[str, Any]]:
    """Exportacion de cierres leida directo de la base del CTR (solo lectura)."""
    # Solo en este modo: quien cruza contra un archivo no necesita el ctr-service.
    from ctr_service.services.hashing import (
        verify_chain_against_episode,
    )

    try:
        episodios, eventos = asyncio.run(_filas_de_la_base(url, tenant_id))
    except Exception as e:
        # No se imprime la URL: trae la credencial.
        raise EntradaError(f"No se pudo leer la base del CTR: {type(e).__name__}: {e}") from e
    return armar_cierres(episodios, eventos, verify_chain_against_episode)


def escribir_export(path: Path, filas: list[dict[str, Any]], tenant_id: str | None) -> None:
    if path.suffix.lower() == ".json":
        doc = {
            "formato": FORMATO_EXPORT,
            "generado_en": _iso_z(datetime.now(UTC).replace(microsecond=0)),
            "tenant_id": tenant_id,
            "cierres": [{c: f[c] for c in COLUMNAS_EXPORT} for f in filas],
        }
        path.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
        return
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNAS_EXPORT)
        w.writeheader()
        for fila in filas:
            w.writerow(
                {
                    c: (str(fila[c]).lower() if isinstance(fila[c], bool) else fila[c])
                    for c in COLUMNAS_EXPORT
                }
            )


def leer_export(path: Path) -> list[dict[str, Any]]:
    """Lee una exportacion `cierres_ctr_v1` (CSV con encabezado, o JSON)."""
    if not path.is_file():
        raise EntradaError(f"No existe la exportacion: {path}")
    try:
        if path.suffix.lower() == ".json":
            doc = json.loads(path.read_text(encoding="utf-8"))
            crudas = doc["cierres"] if isinstance(doc, dict) else doc
        else:
            with path.open(encoding="utf-8", newline="") as f:
                crudas = list(csv.DictReader(f))
        filas = []
        for cruda in crudas:
            faltan = [c for c in COLUMNAS_EXPORT if c not in cruda]
            if faltan:
                raise ValueError(f"faltan columnas: {', '.join(faltan)}")
            total = cruda["total_events"]
            filas.append(
                {
                    "episode_id": str(cruda["episode_id"]).strip().lower(),
                    "tenant_id": str(cruda["tenant_id"]).strip().lower(),
                    "estado": str(cruda["estado"]).strip(),
                    "total_events": int(total) if str(total).strip() else "",
                    "final_chain_hash": str(cruda["final_chain_hash"]).strip(),
                    "ts_episode_closed": str(cruda["ts_episode_closed"]).strip(),
                    "closed_at": str(cruda["closed_at"]).strip(),
                    "cadena_completa": str(cruda["cadena_completa"]).strip().lower()
                    in ("true", "t", "1"),
                }
            )
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise EntradaError(f"Exportacion ilegible ({path}): {e}") from e
    return filas


# ── Cruce ──────────────────────────────────────────────────────────────


def cruzar(  # noqa: PLR0912 - una rama por tipo de diferencia
    attestations: list[dict],
    cierres: list[dict[str, Any]],
    *,
    ahora: datetime,
    tolerancia: timedelta,
    desde: datetime | None,
    hasta: datetime | None,
) -> dict[str, list[str]]:
    """Cruza attestations con firma valida contra los cierres de la base.

    Devuelve los casos por tipo. Todos son fallas salvo `pendientes`
    (cierres recientes sin attestation, dentro de la tolerancia).
    """
    r: dict[str, list[str]] = {
        "sin_episodio": [],
        "no_coincide": [],
        "cadena_incompleta": [],
        "sin_attestation": [],
        "sin_evento_de_cierre": [],
        "pendientes": [],
    }
    por_episodio: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in cierres:
        por_episodio[c["episode_id"]].append(c)

    con_attestation: set[str] = set()
    vistas: set[tuple[str, tuple[str, str, str, str]]] = set()
    for att in attestations:
        episodio = str(att["episode_id"]).lower()
        clave = (episodio, _datos_firmados(att))
        if clave in vistas:
            continue
        vistas.add(clave)
        filas = por_episodio.get(episodio)
        if not filas:
            r["sin_episodio"].append(f"{episodio}: la base no tiene un cierre de ese episodio")
            continue
        total = int(att["total_events"])
        fila = next((f for f in filas if f["total_events"] == total), None)
        if fila is None:
            r["no_coincide"].append(
                f"{episodio}: la attestation dice total_events={total} y el evento "
                f"seq={total - 1} de la base no es un cierre"
            )
            continue
        difs = []
        if fila["final_chain_hash"] != att["final_chain_hash"]:
            difs.append(
                f"hash base={fila['final_chain_hash'][:16]}... "
                f"attestation={str(att['final_chain_hash'])[:16]}..."
            )
        if fila["tenant_id"] != str(att["tenant_id"]).lower():
            difs.append("tenant distinto")
        ts_base = _instante(fila["ts_episode_closed"])
        if ts_base is None or ts_base != _instante(str(att["ts_episode_closed"])):
            difs.append(
                f"ts de cierre base={fila['ts_episode_closed']} "
                f"attestation={att['ts_episode_closed']}"
            )
        if difs:
            r["no_coincide"].append(f"{episodio}: " + "; ".join(difs))
            continue
        con_attestation.add(episodio)
        if not fila["cadena_completa"]:
            r["cadena_incompleta"].append(
                f"{episodio}: la attestation coincide pero la cadena de la base no verifica entera"
            )

    for episodio, filas in sorted(por_episodio.items()):
        fila = filas[0]
        if fila["estado"] != "closed":
            continue
        if all(f["total_events"] == "" for f in filas):
            r["sin_evento_de_cierre"].append(
                f"{episodio}: estado closed sin evento episodio_cerrado"
            )
            continue
        if episodio in con_attestation:
            continue
        cerrado = _instante(fila["closed_at"])
        if cerrado is not None and (
            (desde is not None and cerrado < desde) or (hasta is not None and cerrado >= hasta)
        ):
            continue
        if cerrado is not None and ahora - cerrado < tolerancia:
            r["pendientes"].append(f"{episodio}: cerrado {fila['closed_at']}")
        else:
            r["sin_attestation"].append(
                f"{episodio}: cerrado {fila['closed_at'] or '(sin closed_at)'}"
            )
    return r


# ── CLI ────────────────────────────────────────────────────────────────


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Verifica un journal de attestations Ed25519 (ADR-021)"
    )
    parser.add_argument(
        "--jsonl-dir",
        type=Path,
        help="Directorio con archivos attestations-YYYY-MM-DD.jsonl",
    )
    parser.add_argument(
        "--pubkey-pem",
        type=Path,
        action="append",
        default=[],
        help="Clave publica Ed25519 en PEM (repetible: forma el llavero)",
    )
    parser.add_argument(
        "--keyring-dir",
        type=Path,
        help="Directorio con claves publicas *.pem que se suman al llavero",
    )
    parser.add_argument(
        "--huella-sha256",
        action="append",
        default=[],
        metavar="HEX",
        help="Huella esperada de la clave publica (repetible). Si se indica, "
        "toda clave del llavero tiene que tener una de estas huellas",
    )
    parser.add_argument(
        "--modo-desarrollo",
        action="store_true",
        help="Acepta la clave de ejemplo del repositorio. Solo para entornos locales",
    )
    parser.add_argument(
        "--permitir-vacio",
        action="store_true",
        help="Un directorio sin journals sale con 0 en vez de 2",
    )
    parser.add_argument(
        "--estricto",
        action="store_true",
        help="Los duplicados identicos tambien hacen fallar (salida 1)",
    )
    parser.add_argument(
        "--cruce-export",
        type=Path,
        help=f"Cruza con una exportacion de cierres del CTR ({FORMATO_EXPORT}, CSV o JSON)",
    )
    parser.add_argument(
        "--ctr-db-url-env",
        metavar="VARIABLE",
        help="Nombre de la variable de entorno con la URL de la base del CTR "
        "(solo lectura). Con --jsonl-dir cruza; con --exportar-cierres exporta",
    )
    parser.add_argument(
        "--ctr-db-url",
        help="URL de la base del CTR. Preferir --ctr-db-url-env: un parametro "
        "queda a la vista en la lista de procesos",
    )
    parser.add_argument(
        "--exportar-cierres",
        type=Path,
        metavar="ARCHIVO",
        help="Escribe la exportacion de cierres (.csv o .json) leyendo la base y termina",
    )
    parser.add_argument(
        "--tenant-id",
        help="Limita la exportacion y el cruce a un tenant. Necesario si el rol "
        "de base esta sujeto a RLS",
    )
    parser.add_argument(
        "--tolerancia-horas",
        type=float,
        default=24.0,
        help="Un cierre sin attestation mas reciente que esto se informa como "
        "pendiente y no falla (default 24, el SLO del ADR-021)",
    )
    parser.add_argument(
        "--desde",
        help="Solo se exige attestation a los cierres desde este instante (ISO-8601)",
    )
    parser.add_argument(
        "--hasta",
        help="Solo se exige attestation a los cierres anteriores a este instante (ISO-8601)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Reporta cada linea verificada (no solo las fallas)",
    )
    return parser


def _url_de_la_base(args: argparse.Namespace) -> str | None:
    if args.ctr_db_url_env:
        url = os.environ.get(args.ctr_db_url_env, "")
        if not url:
            raise EntradaError(f"La variable de entorno {args.ctr_db_url_env} esta vacia")
        return url
    return args.ctr_db_url


def _limite(texto: str | None, nombre: str) -> datetime | None:
    if texto is None:
        return None
    dt = _instante(texto)
    if dt is None:
        raise EntradaError(f"{nombre} no es un instante ISO-8601: {texto}")
    return dt


def _verificar(args: argparse.Namespace) -> int:  # noqa: PLR0912, PLR0915 — secuencia lineal de pasos
    url = _url_de_la_base(args)
    tenant = args.tenant_id.strip().lower() if args.tenant_id else None

    if args.exportar_cierres is not None:
        if url is None:
            raise EntradaError("--exportar-cierres necesita --ctr-db-url-env o --ctr-db-url")
        filas = leer_cierres_de_la_base(url, tenant)
        escribir_export(args.exportar_cierres, filas, tenant)
        print(f"Exportacion {FORMATO_EXPORT}: {len(filas)} cierres en {args.exportar_cierres}")
        if not filas:
            _print_warn(
                "La base no devolvio cierres. Si el rol esta sujeto a RLS, indicar --tenant-id."
            )
        return 0

    if args.jsonl_dir is None:
        raise EntradaError("Falta --jsonl-dir")
    if not args.jsonl_dir.is_dir():
        raise EntradaError(f"No existe directorio: {args.jsonl_dir}")
    if args.cruce_export is not None and url is not None:
        raise EntradaError("Elegir una sola fuente para el cruce: exportacion o base")
    desde = _limite(args.desde, "--desde")
    hasta = _limite(args.hasta, "--hasta")
    keyring = _armar_llavero(args)

    print(f"Verificando con llavero: {', '.join(sorted(keyring))}")
    print(f"Directorio: {args.jsonl_dir}")
    print()

    files = sorted(args.jsonl_dir.glob("attestations-*.jsonl"))
    if not files:
        print(f"[WARN] No hay archivos attestations-*.jsonl en {args.jsonl_dir}")
        return 0 if args.permitir_vacio else 2

    total = 0
    fails = 0
    parseadas: list[dict] = []
    validas: list[dict] = []
    fails_by_file: dict[str, int] = defaultdict(int)

    for path in files:
        print(f"--- {path.name} ---")
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            total += 1
            ok, att = _verify_line(line, keyring, verbose=args.verbose)
            if not ok:
                fails += 1
                fails_by_file[path.name] += 1
            if att and att.get("episode_id"):
                parseadas.append(att)
                if ok:
                    validas.append(att)

    identicos, conflictos = clasificar_duplicados(parseadas)

    print()
    print("=" * 60)
    print(f"Total attestations procesadas:  {total}")
    print(f"Firmas validas:                  {total - fails}")
    print(f"Firmas invalidas:                {fails}")
    print(f"Duplicados identicos:            {len(identicos)}")
    print(f"Duplicados en conflicto:         {len(conflictos)}")
    _listar(
        "Episodios con la misma attestation escrita mas de una vez",
        [f"{ep}: {n} lineas" for ep, n in sorted(identicos.items())],
        falla=args.estricto,
    )
    _listar(
        "Episodios con attestations que dicen cosas distintas",
        [f"{ep}: {n} versiones" for ep, n in sorted(conflictos.items())],
        falla=True,
    )
    if fails_by_file:
        print()
        print("Fallas por archivo:")
        for fname, count in sorted(fails_by_file.items()):
            print(f"  {fname}: {count}")

    fallo = fails > 0 or bool(conflictos) or (args.estricto and bool(identicos))

    if args.cruce_export is not None or url is not None:
        if url is not None:
            cierres = leer_cierres_de_la_base(url, tenant)
            origen = "base del CTR"
        else:
            cierres = leer_export(args.cruce_export)
            origen = str(args.cruce_export)
        if tenant:
            cierres = [c for c in cierres if c["tenant_id"] == tenant]
            validas = [a for a in validas if str(a.get("tenant_id", "")).lower() == tenant]
        r = cruzar(
            validas,
            cierres,
            ahora=datetime.now(UTC),
            tolerancia=timedelta(hours=args.tolerancia_horas),
            desde=desde,
            hasta=hasta,
        )
        cerrados = {c["episode_id"] for c in cierres if c["estado"] == "closed"}
        print()
        print("=" * 60)
        print(f"Cruce con: {origen}")
        print(f"Episodios cerrados en la base:   {len(cerrados)}")
        print(f"Attestations sin episodio:       {len(r['sin_episodio'])}")
        print(f"Attestations que no coinciden:   {len(r['no_coincide'])}")
        print(f"Cadenas incompletas en la base:  {len(r['cadena_incompleta'])}")
        print(f"Cerrados sin attestation:        {len(r['sin_attestation'])}")
        print(f"Cerrados sin evento de cierre:   {len(r['sin_evento_de_cierre'])}")
        print(f"Cierres recientes pendientes:    {len(r['pendientes'])}")
        if not cierres:
            _print_warn(
                "La fuente del cruce no trae cierres. Si el rol de base esta sujeto "
                "a RLS, indicar --tenant-id."
            )
        _listar("Attestations sin episodio en la base", r["sin_episodio"], falla=True)
        _listar("Attestations que no coinciden con la base", r["no_coincide"], falla=True)
        _listar("Cadenas incompletas en la base", r["cadena_incompleta"], falla=True)
        _listar("Episodios cerrados sin attestation", r["sin_attestation"], falla=True)
        _listar("Episodios cerrados sin evento de cierre", r["sin_evento_de_cierre"], falla=True)
        _listar(
            f"Cierres de las ultimas {args.tolerancia_horas:g} h todavia sin attestation",
            r["pendientes"],
            falla=False,
        )
        if any(v for k, v in r.items() if k != "pendientes"):
            fallo = True

    print()
    print("RESULTADO: FALLO" if fallo else "RESULTADO: OK")
    return 1 if fallo else 0


def main() -> int:
    args = _parser().parse_args()
    try:
        return _verificar(args)
    except EntradaError as e:
        _print_fatal(str(e))
        return 2


if __name__ == "__main__":
    sys.exit(main())
