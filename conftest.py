"""Conftest global del monorepo Python.

Agrega los paths de src/ de cada servicio y paquete al sys.path para que
pytest resuelva imports correctamente en los tests.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).parent

# Varios servicios validan su configuracion al importarse y, sin entorno
# declarado, asumen produccion.
os.environ.setdefault("ENVIRONMENT", "development")

# Agregar src/ de cada paquete y servicio
for base in (ROOT / "packages", ROOT / "apps"):
    if not base.exists():
        continue
    for subdir in base.iterdir():
        src = subdir / "src"
        if src.is_dir():
            sys.path.insert(0, str(src))
