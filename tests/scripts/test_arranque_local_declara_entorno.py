"""Los scripts que levantan el stack local declaran ``ENVIRONMENT=development``.

Sin declararlo los servicios asumen produccion.
"""

from __future__ import annotations

from pathlib import Path

import pytest

_RAIZ = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    "script", ["dev-start-all.sh", "dev-start-direct.sh", "start-video-ready.sh"]
)
def test_declara_desarrollo_antes_de_arrancar_servicios(script: str) -> None:
    lineas = (_RAIZ / "scripts" / script).read_text(encoding="utf-8").splitlines()
    declaracion = 'export ENVIRONMENT="${ENVIRONMENT:-development}"'
    assert declaracion in lineas

    arranques = [
        i
        for i, linea in enumerate(lineas)
        if not linea.lstrip().startswith("#")
        and any(marca in linea for marca in ("uvicorn ", '"$UVICORN"', "bash scripts/"))
    ]
    assert lineas.index(declaracion) < min(arranques)
