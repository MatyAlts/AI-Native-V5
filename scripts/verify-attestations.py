"""verify-attestations.py — verifica firmas Ed25519 de un journal de attestations.

ADR-021: tool CLI standalone para auditores externos. Recibe un directorio
con archivos `attestations-YYYY-MM-DD.jsonl` y la clave publica PEM, valida
que cada attestation este firmada correctamente con esa clave.

Uso:
    uv run python scripts/verify-attestations.py \\
        --jsonl-dir apps/integrity-attestation-service/attestations/ \\
        --pubkey-pem apps/integrity-attestation-service/dev-keys/dev-public.pem

    # Con verbose para ver cada linea verificada
    uv run python scripts/verify-attestations.py --jsonl-dir <dir> --pubkey-pem <pem> -v

Exit codes:
    0 — todas las firmas validan con claves del llavero
    1 — al menos una firma invalida
    2 — error de uso o de I/O (directorio inexistente o sin journals, PEM corrupto)

Llavero: `--pubkey-pem` se puede repetir (o usar `--keyring-dir` con varios
`*.pem`); solo se verifican lineas cuyo `signer_pubkey_id` este en el llavero.
Un directorio sin journals sale con 2, salvo `--permitir-vacio`.

Diseno bit-exact con el servicio: reusamos `compute_canonical_buffer` y
`verify_buffer` del modulo `integrity_attestation_service.services.signing`.
Si un auditor quisiera reimplementar la tool en otro lenguaje (Go, Rust),
el ADR-021 documenta el buffer canonico bit-a-bit suficiente para reproducir
las verificaciones sin acceso al codigo Python.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

# El monorepo uv instala todos los packages editables en el venv comun.
# `import integrity_attestation_service` funciona desde cualquier lado al
# correr con `uv run`.
from integrity_attestation_service.services.signing import (
    compute_canonical_buffer,
    compute_signer_pubkey_id,
    load_public_key,
    verify_buffer,
)


def _print_ok(msg: str) -> None:
    print(f"[OK]   {msg}")


def _print_fail(msg: str) -> None:
    print(f"[FAIL] {msg}", file=sys.stderr)


def _print_warn(msg: str) -> None:
    print(f"[WARN] {msg}")


_DUPLICATES_DISPLAY_LIMIT = 10  # cuantos duplicados listar antes de truncar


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
    except (KeyError, ValueError) as e:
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


def main() -> int:  # noqa: PLR0911, PLR0912, PLR0915 — secuencia lineal de pasos, extraer funciones empeoraria legibilidad
    parser = argparse.ArgumentParser(
        description="Verifica firmas Ed25519 de un journal de attestations (ADR-021)"
    )
    parser.add_argument(
        "--jsonl-dir",
        type=Path,
        required=True,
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
        "--permitir-vacio",
        action="store_true",
        help="Un directorio sin journals sale con 0 en vez de 2",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Reporta cada linea verificada (no solo las fallas)",
    )
    args = parser.parse_args()

    if not args.jsonl_dir.is_dir():
        print(f"[FATAL] No existe directorio: {args.jsonl_dir}", file=sys.stderr)
        return 2
    pems: list[Path] = list(args.pubkey_pem)
    if args.keyring_dir is not None:
        if not args.keyring_dir.is_dir():
            print(f"[FATAL] No existe directorio: {args.keyring_dir}", file=sys.stderr)
            return 2
        pems.extend(sorted(args.keyring_dir.glob("*.pem")))
    if not pems:
        print("[FATAL] Falta --pubkey-pem o --keyring-dir", file=sys.stderr)
        return 2

    keyring: dict[str, Any] = {}
    for pem in pems:
        if not pem.is_file():
            print(f"[FATAL] No existe pubkey PEM: {pem}", file=sys.stderr)
            return 2
        try:
            key = load_public_key(pem)
        except Exception as e:
            print(f"[FATAL] Error cargando pubkey {pem}: {e}", file=sys.stderr)
            return 2
        keyring[compute_signer_pubkey_id(key)] = key

    print(f"Verificando con llavero: {', '.join(sorted(keyring))}")
    print(f"Directorio: {args.jsonl_dir}")
    print()

    files = sorted(args.jsonl_dir.glob("attestations-*.jsonl"))
    if not files:
        print(f"[WARN] No hay archivos attestations-*.jsonl en {args.jsonl_dir}")
        return 0 if args.permitir_vacio else 2

    total = 0
    fails = 0
    # episode_id -> [(final_chain_hash, total_events), ...] de cada linea.
    por_episodio: dict[str, list[tuple[str, int | str]]] = defaultdict(list)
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
                por_episodio[att["episode_id"]].append(
                    (att.get("final_chain_hash", ""), att.get("total_events", ""))
                )

    # Duplicados (mismo episode_id firmado mas de una vez): se informan como
    # WARN. La estructura por_episodio guarda (hash, total) de cada linea para
    # poder distinguir reenvios identicos de lineas distintas.
    duplicates = {ep: len(v) for ep, v in por_episodio.items() if len(v) > 1}

    print()
    print("=" * 60)
    print(f"Total attestations procesadas:  {total}")
    print(f"Firmas validas:                  {total - fails}")
    print(f"Firmas invalidas:                {fails}")
    if duplicates:
        print(f"Duplicados (mismo episode_id):   {len(duplicates)}")
        for ep, count in sorted(duplicates.items())[:_DUPLICATES_DISPLAY_LIMIT]:
            print(f"  - {ep}: {count} attestations")
        if len(duplicates) > _DUPLICATES_DISPLAY_LIMIT:
            print(f"  (... y {len(duplicates) - _DUPLICATES_DISPLAY_LIMIT} mas)")
    if fails_by_file:
        print()
        print("Fallas por archivo:")
        for fname, count in sorted(fails_by_file.items()):
            print(f"  {fname}: {count}")

    return 1 if fails > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
