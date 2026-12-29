"""academic-service no depende de python-jose (libreria sin mantenimiento).

Si academic llega a validar tokens, se usa PyJWT, igual que el api-gateway.
"""

from __future__ import annotations

import ast
import tomllib
from pathlib import Path

SERVICIO = Path(__file__).resolve().parents[2]
RAIZ = SERVICIO.parents[1]


def test_python_jose_no_esta_declarada_en_el_pyproject() -> None:
    with (SERVICIO / "pyproject.toml").open("rb") as f:
        dependencias = tomllib.load(f)["project"]["dependencies"]

    assert [d for d in dependencias if d.lower().startswith("python-jose")] == []


def test_python_jose_no_esta_en_el_lock() -> None:
    with (RAIZ / "uv.lock").open("rb") as f:
        paquetes = tomllib.load(f)["package"]

    assert "python-jose" not in {p["name"] for p in paquetes}


def test_academic_no_importa_jose() -> None:
    culpables: list[str] = []
    for archivo in sorted((SERVICIO / "src").rglob("*.py")):
        for nodo in ast.walk(ast.parse(archivo.read_text(encoding="utf-8"))):
            if isinstance(nodo, ast.Import):
                modulos = [alias.name for alias in nodo.names]
            elif isinstance(nodo, ast.ImportFrom):
                modulos = [nodo.module or ""]
            else:
                continue
            if any(m.split(".")[0] == "jose" for m in modulos):
                culpables.append(f"{archivo.relative_to(SERVICIO)}:{nodo.lineno}")

    assert culpables == []
