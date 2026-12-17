#!/usr/bin/env python3
"""Smoke test de Sentry: manda UN error de prueba usando el wiring real.

Pasa por `platform_observability.setup_observability()` (el mismo camino que
usan los 12 servicios), así que valida a la vez: que `sentry-sdk` está
instalado, que el DSN es válido, y que el evento sale con el entorno, el tag
`service` y sin PII.

Uso:
    SENTRY_DSN=<dsn> uv run python scripts/sentry-smoke.py \
        --service tutor-service --environment staging

El DSN se lee SOLO de la variable de entorno SENTRY_DSN (nunca se pasa por
argumento ni se imprime). El evento lleva el mensaje fijo
"sentry-smoke-test" y no incluye datos de usuarios, alumnos ni requests.

Salida: exit 0 si el SDK generó el evento y se hizo flush (la entrega se
confirma mirando Sentry, el SDK no la reporta), 1 si falla la inicialización,
2 si falta DSN.
"""

from __future__ import annotations

import argparse
import os
import sys
import uuid


def main() -> int:
    # CLAUDE.md "Scripts con stdout en Windows": la consola cp1252 rompe con
    # Unicode; forzamos UTF-8 para no devolver exit != 0 por el encoding.
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[union-attr]

    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--service",
        default="sentry-smoke",
        help="Valor del tag `service` (default: sentry-smoke).",
    )
    parser.add_argument(
        "--environment",
        default="smoke-test",
        help="Entorno en Sentry. Usá uno propio para no mezclar con prod.",
    )
    args = parser.parse_args()

    dsn = os.environ.get("SENTRY_DSN", "").strip()
    if not dsn:
        print("ERROR: falta la variable de entorno SENTRY_DSN.", file=sys.stderr)
        return 2

    try:
        import sentry_sdk
        from platform_observability import setup_observability
    except ImportError as exc:
        print(f"ERROR: dependencia faltante ({exc.name}). Corré con `uv run`.", file=sys.stderr)
        return 1

    setup_observability(
        service_name=args.service,
        environment=args.environment,
        otel_enabled=False,  # solo probamos Sentry
        sentry_dsn=dsn,
    )

    if sentry_sdk.get_client().dsn is None:
        print("ERROR: Sentry no quedó inicializado (¿DSN inválido?).", file=sys.stderr)
        return 1

    marker = uuid.uuid4().hex[:8]
    try:
        raise RuntimeError(f"sentry-smoke-test {marker}")
    except RuntimeError as exc:
        event_id = sentry_sdk.capture_exception(exc)

    # flush() espera a que la cola se vacíe pero NO informa si Sentry aceptó
    # el evento: la confirmación real es verlo en la UI.
    sentry_sdk.flush(timeout=10.0)
    print(f"service={args.service} environment={args.environment}")
    print(f"event_id={event_id} marker={marker}")
    if not event_id:
        print("ERROR: el SDK no generó event_id.", file=sys.stderr)
        return 1
    print(
        f"Evento encolado y flush hecho. Confirmá en Sentry buscando `sentry-smoke-test {marker}`."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
