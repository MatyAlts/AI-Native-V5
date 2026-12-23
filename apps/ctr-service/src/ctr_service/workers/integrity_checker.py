"""Verificador de integridad del CTR como job batch.

Recorre episodios cerrados y recomputa su cadena de hashes. Cualquier
episodio cuya cadena no pueda validarse se marca `integrity_compromised=true`
y se emite un evento `ctr.integrity.violation` con los detalles.

Diseñado para correrse como Kubernetes CronJob cada N horas, o como
comando manual on-demand por el equipo de seguridad.

Uso:
    python -m ctr_service.workers.integrity_checker --tenant-ids ID [ID ...] \\
        [--limit N] [--since-hours H] [--dry-run]

Cada episodio se contrasta con su propio estado (`events_count`,
`last_chain_hash`) además de recomputar los hashes. El listado se hace por
tenant, fijando `app.current_tenant` antes de cada consulta.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from platform_observability import setup_error_reporting
from sqlalchemy import func, select, text, update

from ctr_service.config import settings
from ctr_service.db.session import get_engine, get_session_factory
from ctr_service.metrics import ctr_episodes_integrity_compromised_total
from ctr_service.models import Episode, Event
from ctr_service.services.hashing import verify_chain_against_episode

logger = logging.getLogger(__name__)


@dataclass
class VerificationReport:
    episodes_scanned: int
    episodes_valid: int
    episodes_corrupted: int
    new_compromised: list[UUID]  # los que detectamos ahora
    already_compromised: list[UUID]  # ya marcados antes
    duration_seconds: float
    cerrados_visibles: int = 0  # cerrados que el checker ve en los tenants dados
    dry_run: bool = False

    @property
    def sin_episodios_visibles(self) -> bool:
        """True si no se vio ningún episodio cerrado: lista de tenants mal."""
        return self.cerrados_visibles == 0

    def summary(self) -> str:
        lines = [
            f"Episodios escaneados: {self.episodes_scanned}",
            f"Episodios cerrados visibles: {self.cerrados_visibles}",
            f"  Íntegros: {self.episodes_valid}",
            f"  Corruptos: {self.episodes_corrupted}",
            f"    Recién detectados: {len(self.new_compromised)}",
            f"    Ya marcados: {len(self.already_compromised)}",
            f"Duración: {self.duration_seconds:.2f}s",
        ]
        if self.new_compromised:
            lines.append("")
            lines.append(
                "IDs que serían marcados (dry-run):"
                if self.dry_run
                else "IDs recién marcados como comprometidos:"
            )
            for eid in self.new_compromised[:20]:
                lines.append(f"  - {eid}")
            if len(self.new_compromised) > 20:
                lines.append(f"  ... y {len(self.new_compromised) - 20} más")
        return "\n".join(lines)


class IntegrityChecker:
    """Recorre episodios y verifica la cadena de cada uno."""

    def __init__(self, session_factory) -> None:
        self.session_factory = session_factory

    async def run(
        self,
        limit: int | None = None,
        since: datetime | None = None,
        tenant_ids: Sequence[UUID] | None = None,
        dry_run: bool = False,
    ) -> VerificationReport:
        """Escanea episodios cerrados y verifica cadenas.

        Args:
            limit: max episodios a chequear (None = todos).
            since: solo episodios cerrados después de este timestamp.
            tenant_ids: tenants a recorrer; antes de cada consulta se fija
                `app.current_tenant`. Sin lista, una sola consulta sin fijar
                tenant (solo útil con una conexión que no está sujeta a RLS).
            dry_run: informa pero no marca `integrity_compromised`.
        """
        start = datetime.now(UTC)
        new_compromised: list[UUID] = []
        already_compromised: list[UUID] = []
        valid = 0
        scanned = 0
        cerrados_visibles = 0

        episodes: list[Episode] = []
        scopes: Sequence[UUID | None] = list(tenant_ids) if tenant_ids else [None]
        for tenant_id in scopes:
            async with self.session_factory() as session:
                if tenant_id is not None:
                    await session.execute(
                        text("SELECT set_config('app.current_tenant', :t, true)"),
                        {"t": str(tenant_id)},
                    )
                estados = ["closed", "integrity_compromised"]
                count_stmt = (
                    select(func.count()).select_from(Episode).where(Episode.estado.in_(estados))
                )
                stmt = select(Episode).where(Episode.estado.in_(estados))
                if since:
                    stmt = stmt.where(Episode.closed_at >= since)
                stmt = stmt.order_by(Episode.closed_at.desc())
                if limit:
                    stmt = stmt.limit(limit)

                if tenant_id is not None:
                    cerrados_visibles += int((await session.execute(count_stmt)).scalar_one())
                result = await session.execute(stmt)
                episodes.extend(result.scalars().all())
        if tenant_id is None:
            cerrados_visibles = len(episodes)
        if limit:
            episodes = episodes[:limit]

        for ep in episodes:
            scanned += 1
            if ep.integrity_compromised:
                already_compromised.append(ep.id)
                continue

            is_valid = await self._verify_episode(ep)
            if is_valid:
                valid += 1
            else:
                logger.error("integrity_violation episode_id=%s", ep.id)
                new_compromised.append(ep.id)
                if not dry_run:
                    await self._mark_compromised(ep.id, ep.tenant_id)

        duration = (datetime.now(UTC) - start).total_seconds()
        return VerificationReport(
            episodes_scanned=scanned,
            episodes_valid=valid,
            episodes_corrupted=len(new_compromised) + len(already_compromised),
            new_compromised=new_compromised,
            already_compromised=already_compromised,
            duration_seconds=duration,
            cerrados_visibles=cerrados_visibles,
            dry_run=dry_run,
        )

    async def _verify_episode(self, episode: Episode) -> bool:
        """Verifica la cadena criptográfica de un solo episodio.

        Returns True si la cadena es consistente y completa respecto del estado
        del episodio (hashes, seq, conteo y último hash), False si no.
        """
        async with self.session_factory() as session:
            # Setear tenant para RLS antes de leer
            await session.execute(
                text("SELECT set_config('app.current_tenant', :t, true)"),
                {"t": str(episode.tenant_id)},
            )

            # El `episode` recibido viene del listado y puede haber cambiado.
            # Se relee con bloqueo compartido (el worker escribe con FOR UPDATE)
            # para comparar los eventos contra el estado del mismo momento.
            locked = await session.execute(
                select(Episode)
                .where(Episode.id == episode.id)
                .with_for_update(read=True)
                .execution_options(populate_existing=True)
            )
            current = locked.scalar_one()

            result = await session.execute(
                select(Event).where(Event.episode_id == episode.id).order_by(Event.seq)
            )
            events = list(result.scalars().all())

        tuples = [
            (
                {
                    "event_uuid": str(ev.event_uuid),
                    "episode_id": str(ev.episode_id),
                    "tenant_id": str(ev.tenant_id),
                    "seq": ev.seq,
                    "event_type": ev.event_type,
                    "ts": ev.ts.isoformat().replace("+00:00", "Z"),
                    "payload": ev.payload,
                    "prompt_system_hash": ev.prompt_system_hash,
                    "prompt_system_version": ev.prompt_system_version,
                    "classifier_config_hash": ev.classifier_config_hash,
                },
                ev.self_hash,
                ev.chain_hash,
                ev.prev_chain_hash,
            )
            for ev in events
        ]
        check = verify_chain_against_episode(tuples, current.events_count, current.last_chain_hash)
        return check.valid

    async def _mark_compromised(self, episode_id: UUID, tenant_id: UUID) -> None:
        """Marca el episodio como comprometido + persiste.

        Emite la métrica `ctr_episodes_integrity_compromised_total{tenant_id}`
        con label tenant — episode_id NO entra como label (cardinalidad).
        Target estricto del piloto: 0. Cualquier incremento dispara I01 del
        runbook (`docs/pilot/runbook.md`).
        """
        async with self.session_factory() as session:
            await session.execute(
                text("SELECT set_config('app.current_tenant', :t, true)"),
                {"t": str(tenant_id)},
            )
            await session.execute(
                update(Episode)
                .where(Episode.id == episode_id)
                .values(
                    integrity_compromised=True,
                    estado="integrity_compromised",
                )
            )
            await session.commit()

        ctr_episodes_integrity_compromised_total.add(1, {"tenant_id": str(tenant_id)})


# ── CLI entry ───────────────────────────────────────────────────────────


async def run_cli(args: argparse.Namespace) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    setup_error_reporting(
        service_name="ctr-integrity-checker",
        environment=settings.environment,
        sentry_dsn=settings.sentry_dsn,
    )

    engine = get_engine()
    session_factory = get_session_factory()
    checker = IntegrityChecker(session_factory)

    since: datetime | None = None
    if args.since_hours is not None:
        since = datetime.now(UTC) - timedelta(hours=args.since_hours)

    try:
        report = await checker.run(
            limit=args.limit,
            since=since,
            tenant_ids=args.tenant_ids,
            dry_run=args.dry_run,
        )
        print(report.summary())

        # Exit code:
        #   0 = todo íntegro
        #   1 = violaciones detectadas (CronJob las marca como alerta)
        #   2 = ya había violaciones pre-existentes (informativo, no alerta)
        #   3 = no se vio ningún episodio cerrado: la lista de tenants está mal
        #       o no alcanza la base; no se puede afirmar que "todo está íntegro"
        if report.sin_episodios_visibles:
            print("ERROR: no se vio ningún episodio cerrado en los tenants indicados")
            return 3
        if report.new_compromised and not args.dry_run:
            return 1
        return 0
    finally:
        await engine.dispose()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Verificador de integridad del CTR")
    parser.add_argument(
        "--tenant-ids",
        type=UUID,
        nargs="+",
        required=True,
        help="Tenants a verificar (uno o más UUID)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Máximo de episodios a verificar (None=todos)",
    )
    parser.add_argument(
        "--since-hours",
        type=int,
        default=24,
        help="Solo episodios cerrados en las últimas N horas (default: 24)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Informar sin marcar episodios como comprometidos",
    )
    return parser


def main() -> None:
    args = build_parser().parse_args()
    exit_code = asyncio.run(run_cli(args))
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
