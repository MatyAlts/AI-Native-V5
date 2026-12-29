#!/usr/bin/env python3
"""Imprime los `--ignore-vuln` de pip-audit a partir de `.pip-audit-excepciones`.

Falla si una excepcion no tiene ID, fecha valida y motivo. Solo stdlib y salida
ASCII (consola cp1252 de Windows).
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

LISTA = Path(__file__).resolve().parent.parent / ".pip-audit-excepciones"


def leer(texto: str) -> list[str]:
    ids: list[str] = []
    for n, cruda in enumerate(texto.splitlines(), 1):
        linea = cruda.strip()
        if not linea or linea.startswith("#"):
            continue
        partes = [p.strip() for p in linea.split("|", 2)]
        if len(partes) != 3 or not all(partes) or " " in partes[0]:
            raise ValueError(f"linea {n}: se espera `ID | AAAA-MM-DD | motivo`")
        try:
            date.fromisoformat(partes[1])
        except ValueError:
            raise ValueError(f"linea {n}: fecha invalida `{partes[1]}`") from None
        ids.append(partes[0])
    return ids


def main() -> int:
    try:
        ids = leer(LISTA.read_text(encoding="utf-8"))
    except ValueError as e:
        print(f"[FAIL] {LISTA.name}: {e}", file=sys.stderr)
        return 1
    print(" ".join(f"--ignore-vuln={i}" for i in ids))
    return 0


if __name__ == "__main__":
    sys.exit(main())
