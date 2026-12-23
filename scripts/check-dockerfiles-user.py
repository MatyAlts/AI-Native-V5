#!/usr/bin/env python3
"""Chequea que la etapa final de cada Dockerfile corra con un usuario sin root.

Revisa `apps/*/Dockerfile` e `infrastructure/*.Dockerfile`. Falla si la ultima
directiva `USER` de la etapa final falta, es `root` o es el uid 0.

Excepciones declaradas (con el motivo):
  - apps/execution-service/Dockerfile.runner: tiene su propio modelo de
    ejecucion y se revisa aparte (no matchea el patron `Dockerfile`).
  - infrastructure/frontends.Dockerfile: nginx escucha en el puerto 80; pasarlo
    a un usuario sin privilegios implica mover el puerto y el mapeo del panel
    de despliegue, y se hace en un cambio aparte.

Solo stdlib y salida ASCII (consola cp1252 de Windows).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
EXCEPCIONES = {"infrastructure/frontends.Dockerfile"}


def usuario_final(texto: str) -> str | None:
    etapa: list[str] = []
    for ln in texto.splitlines():
        if re.match(r"^\s*FROM\s", ln, re.IGNORECASE):
            etapa = []
        etapa.append(ln)
    ultimo = None
    for ln in etapa:
        m = re.match(r"^\s*USER\s+(\S+)", ln, re.IGNORECASE)
        if m:
            ultimo = m.group(1)
    return ultimo


def main() -> int:
    archivos = sorted(RAIZ.glob("apps/*/Dockerfile")) + sorted(
        RAIZ.glob("infrastructure/*.Dockerfile")
    )
    errores = []
    for f in archivos:
        rel = f.relative_to(RAIZ).as_posix()
        if rel in EXCEPCIONES:
            continue
        u = usuario_final(f.read_text(encoding="utf-8"))
        if u is None or u.split(":")[0] in {"root", "0"}:
            errores.append(f"{rel}: la etapa final no declara un USER sin root")
    for e in errores:
        print(f"[FAIL] {e}")
    if errores:
        return 1
    print(f"[OK] {len(archivos) - len(EXCEPCIONES)} Dockerfiles con USER sin root")
    return 0


if __name__ == "__main__":
    sys.exit(main())
