"""El CI frena con secretos o librerias con fallas (pip-audit y gitleaks bloqueantes)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parents[2]

_spec = importlib.util.spec_from_file_location(
    "pip_audit_excepciones", RAIZ / "scripts" / "pip-audit-excepciones.py"
)


def _job() -> dict:
    ci = yaml.safe_load((RAIZ / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    return ci["jobs"]["dependency-audit"]


def _paso(nombre: str) -> dict:
    return next(p for p in _job()["steps"] if p.get("name") == nombre)


def _excepciones():
    modulo = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(modulo)
    return modulo


@pytest.mark.parametrize("nombre", ["pip-audit", "gitleaks"])
def test_el_paso_frena(nombre: str) -> None:
    assert "continue-on-error" not in _job()
    paso = _paso(nombre)
    assert "continue-on-error" not in paso
    # Cada uno informa aunque el anterior haya fallado.
    assert paso["if"] == "${{ !cancelled() }}"


def test_pip_audit_toma_las_excepciones_solo_de_la_lista() -> None:
    run = _paso("pip-audit")["run"]
    assert "scripts/pip-audit-excepciones.py" in run
    assert "--ignore-vuln" not in run
    assert "|| true" not in run


def test_la_lista_del_repo_es_valida() -> None:
    modulo = _excepciones()
    assert modulo.leer(modulo.LISTA.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "linea",
    ["PYSEC-1", "PYSEC-1 | 2026-12-29 |", "PYSEC-1 | ayer | motivo", "PYSEC-1 | | motivo"],
)
def test_una_excepcion_sin_fecha_o_motivo_se_rechaza(linea: str) -> None:
    with pytest.raises(ValueError):
        _excepciones().leer(linea)
