"""reconciliar-attestations.py: episodios cerrados que no tienen attestation.

ADR-021: al cerrarse un episodio el ctr-service pide una attestation externa
(Ed25519) por el stream `attestation.requests`. El pedido sale despues del
commit y es fail-soft: si Redis falla en ese momento, el episodio queda
cerrado y sin attestation, y nada lo vuelve a pedir. Este script cruza los
episodios cerrados de `ctr_store` con el journal de attestations y lista los
que no figuran.

SOLO LEE. No escribe en la base (la transaccion es READ ONLY), no publica en
Redis y no vuelve a pedir ninguna attestation: informa, y la decision de que
hacer con cada episodio es de quien opera.

Cada episodio cerrado sin linea en el journal cae en una de tres categorias:

  - con_huecos      tiene `seq_perdidos > 0`. Es lo esperado: un episodio con
                    eventos descartados se cierra sin pedir attestation
                    (ANV5-CTR-006). Se informa aparte y no cuenta como falta.
  - dentro_del_slo  cerro hace menos de `--slo-horas` (default 24, el SLO del
                    ADR-021). Puede estar todavia en la cola.
  - faltante        cerro hace mas que el SLO, no tiene huecos y no esta en el
                    journal. Estos son los que hay que mirar.

Uso:
    CTR_STORE_URL=postgresql+asyncpg://... uv run python scripts/reconciliar-attestations.py \\
        --jsonl-dir <directorio del journal> --tenant <uuid> [--tenant <uuid> ...]

    # Solo los cerrados en los ultimos 7 dias, salida en JSON
    ... --since-hours 168 --json

La URL sale de `CTR_STORE_URL` (o `CTR_DB_URL`). Las tablas tienen RLS: hay
que pasar cada tenant con `--tenant`. Sin `--tenant` se hace una sola consulta
sin fijar tenant, que solo devuelve filas con una conexion no sujeta a RLS.

Exit codes:
    0  ningun episodio en la categoria `faltante`
    1  hay al menos un `faltante`
    2  error de uso o de I/O (sin URL, directorio inexistente o sin journals)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

CON_HUECOS = "con_huecos"
DENTRO_DEL_SLO = "dentro_del_slo"
FALTANTE = "faltante"

# `to_jsonb(e) ->> 'seq_perdidos'` en vez de la columna: el script tambien
# corre contra una base que todavia no tiene la migracion 20261228_0004.
_CONSULTA = """
SELECT e.id::text AS episode_id,
       e.tenant_id::text AS tenant_id,
       e.closed_at AS closed_at,
       e.events_count AS events_count,
       COALESCE((to_jsonb(e) ->> 'seq_perdidos')::int, 0) AS seq_perdidos,
       e.integrity_compromised AS integrity_compromised
FROM episodes e
WHERE e.estado = 'closed'
  AND (CAST(:desde AS timestamptz) IS NULL OR e.closed_at >= CAST(:desde AS timestamptz))
ORDER BY e.closed_at
"""


@dataclass(frozen=True)
class SinAttestation:
    episode_id: str
    tenant_id: str
    closed_at: str | None
    events_count: int
    seq_perdidos: int
    integrity_compromised: bool
    categoria: str


def episodios_del_journal(jsonl_dir: Path) -> tuple[set[str], int, int]:
    """(episode_ids con attestation, archivos leidos, lineas ilegibles)."""
    ids: set[str] = set()
    ilegibles = 0
    archivos = sorted(jsonl_dir.glob("attestations-*.jsonl"))
    for archivo in archivos:
        for linea in archivo.read_text(encoding="utf-8").splitlines():
            if not linea.strip():
                continue
            try:
                episode_id = json.loads(linea).get("episode_id")
            except (json.JSONDecodeError, AttributeError):
                ilegibles += 1
                continue
            if isinstance(episode_id, str) and episode_id:
                ids.add(episode_id.lower())
            else:
                ilegibles += 1
    return ids, len(archivos), ilegibles


def clasificar(
    episodios: list[dict[str, Any]],
    con_attestation: set[str],
    *,
    ahora: datetime,
    slo: timedelta,
) -> list[SinAttestation]:
    """Episodios cerrados que no estan en el journal, con su categoria."""
    salida: list[SinAttestation] = []
    for ep in episodios:
        if str(ep["episode_id"]).lower() in con_attestation:
            continue
        closed_at = ep.get("closed_at")
        if int(ep.get("seq_perdidos") or 0) > 0:
            categoria = CON_HUECOS
        elif closed_at is not None and ahora - closed_at < slo:
            categoria = DENTRO_DEL_SLO
        else:
            categoria = FALTANTE
        salida.append(
            SinAttestation(
                episode_id=str(ep["episode_id"]),
                tenant_id=str(ep["tenant_id"]),
                closed_at=closed_at.isoformat() if closed_at is not None else None,
                events_count=int(ep["events_count"]),
                seq_perdidos=int(ep.get("seq_perdidos") or 0),
                integrity_compromised=bool(ep.get("integrity_compromised")),
                categoria=categoria,
            )
        )
    return salida


async def _episodios_cerrados(
    dsn: str, tenants: list[str], desde: datetime | None
) -> list[dict[str, Any]]:
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(dsn)
    filas: list[dict[str, Any]] = []
    try:
        for tenant in tenants or [None]:  # type: ignore[list-item]
            async with engine.connect() as conn:
                await conn.execute(text("SET TRANSACTION READ ONLY"))
                if tenant is not None:
                    await conn.execute(
                        text("SELECT set_config('app.current_tenant', :t, true)"), {"t": tenant}
                    )
                resultado = await conn.execute(text(_CONSULTA), {"desde": desde})
                filas.extend(dict(f) for f in resultado.mappings())
                await conn.rollback()
    finally:
        await engine.dispose()
    return filas


def _imprimir(sin: list[SinAttestation], total_cerrados: int, total_journal: int) -> None:
    por_categoria = {
        c: [s for s in sin if s.categoria == c] for c in (FALTANTE, DENTRO_DEL_SLO, CON_HUECOS)
    }
    print(f"Episodios cerrados revisados:      {total_cerrados}")
    print(f"Episodios con attestation (journal): {total_journal}")
    print(f"Cerrados sin attestation:          {len(sin)}")
    print(f"  faltantes (fuera del SLO):       {len(por_categoria[FALTANTE])}")
    print(f"  dentro del SLO:                  {len(por_categoria[DENTRO_DEL_SLO])}")
    print(f"  con huecos (no se pide):         {len(por_categoria[CON_HUECOS])}")
    for categoria in (FALTANTE, DENTRO_DEL_SLO, CON_HUECOS):
        if not por_categoria[categoria]:
            continue
        print()
        print(f"[{categoria}]")
        for s in por_categoria[categoria]:
            print(
                f"  {s.episode_id}  tenant={s.tenant_id}  cerrado={s.closed_at}  "
                f"eventos={s.events_count}  seq_perdidos={s.seq_perdidos}  "
                f"integrity_compromised={str(s.integrity_compromised).lower()}"
            )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Lista episodios cerrados sin attestation en el journal (solo lectura)"
    )
    parser.add_argument("--jsonl-dir", type=Path, required=True, help="Directorio del journal")
    parser.add_argument(
        "--tenant", action="append", default=[], help="Tenant a recorrer (repetible)"
    )
    parser.add_argument(
        "--since-hours", type=float, help="Solo episodios cerrados en las ultimas H horas"
    )
    parser.add_argument(
        "--slo-horas", type=float, default=24.0, help="SLO de la attestation (default 24)"
    )
    parser.add_argument("--json", action="store_true", help="Salida en JSON")
    args = parser.parse_args()

    dsn = os.environ.get("CTR_STORE_URL") or os.environ.get("CTR_DB_URL")
    if not dsn:
        print("[FATAL] Falta CTR_STORE_URL (o CTR_DB_URL)", file=sys.stderr)
        return 2
    if not args.jsonl_dir.is_dir():
        print(f"[FATAL] No existe directorio: {args.jsonl_dir}", file=sys.stderr)
        return 2
    con_attestation, archivos, ilegibles = episodios_del_journal(args.jsonl_dir)
    if archivos == 0:
        print(f"[FATAL] No hay archivos attestations-*.jsonl en {args.jsonl_dir}", file=sys.stderr)
        return 2

    ahora = datetime.now(UTC)
    desde = ahora - timedelta(hours=args.since_hours) if args.since_hours else None
    cerrados = asyncio.run(_episodios_cerrados(dsn, args.tenant, desde))
    sin = clasificar(cerrados, con_attestation, ahora=ahora, slo=timedelta(hours=args.slo_horas))

    if args.json:
        print(
            json.dumps(
                {
                    "cerrados_revisados": len(cerrados),
                    "con_attestation_en_journal": len(con_attestation),
                    "lineas_ilegibles": ilegibles,
                    "sin_attestation": [asdict(s) for s in sin],
                },
                indent=2,
            )
        )
    else:
        if not args.tenant:
            print("[WARN] Sin --tenant: con RLS activo la consulta no devuelve filas.")
        if ilegibles:
            print(f"[WARN] {ilegibles} lineas del journal no se pudieron leer.")
        _imprimir(sin, len(cerrados), len(con_attestation))
    return 1 if any(s.categoria == FALTANTE for s in sin) else 0


if __name__ == "__main__":
    sys.exit(main())
