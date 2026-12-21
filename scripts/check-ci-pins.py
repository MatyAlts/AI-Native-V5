#!/usr/bin/env python3
"""Chequeo de los workflows de .github/workflows.

Falla si:
  - un `uses:` de una accion externa no esta fijado por commit (40 hex);
  - un workflow no declara `permissions:` de nivel superior.

Las acciones locales (`./...`) y las imagenes de contenedor (`docker://`) se
saltean. Solo stdlib y salida ASCII (consola cp1252 de Windows).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
USES = re.compile(r"^\s*(?:-\s+)?uses:\s*(?P<ref>\S+)")
SHA = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")


def revisar_workflow(ruta: Path) -> list[str]:
    errores: list[str] = []
    lineas = ruta.read_text(encoding="utf-8").splitlines()
    if not any(re.match(r"^permissions:", ln) for ln in lineas):
        errores.append(f"{ruta.name}: falta `permissions:` de nivel superior")
    for n, ln in enumerate(lineas, 1):
        m = USES.match(ln)
        if not m:
            continue
        ref = m.group("ref").strip("\"'")
        if ref.startswith(("./", "docker://")):
            continue
        if not SHA.match(ref):
            errores.append(f"{ruta.name}:{n}: `{ref}` no esta fijado por commit")
    return errores


def main() -> int:
    errores: list[str] = []
    for ruta in sorted((RAIZ / ".github" / "workflows").glob("*.y*ml")):
        errores.extend(revisar_workflow(ruta))
    for e in errores:
        print(f"[FAIL] {e}")
    if errores:
        return 1
    print("[OK] workflows: acciones fijadas por commit y permissions declarado")
    return 0


if __name__ == "__main__":
    sys.exit(main())
