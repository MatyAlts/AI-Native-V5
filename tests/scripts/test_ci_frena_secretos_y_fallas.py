"""El CI frena con secretos o librerias con fallas (pip-audit y gitleaks bloqueantes)."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parents[2]

CEROS = "0" * 40


def _script(nombre: str):
    spec = importlib.util.spec_from_file_location(
        nombre.replace("-", "_"), RAIZ / "scripts" / f"{nombre}.py"
    )
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _job() -> dict:
    ci = yaml.safe_load((RAIZ / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    return ci["jobs"]["dependency-audit"]


def _paso(nombre: str) -> dict:
    return next(p for p in _job()["steps"] if p.get("name") == nombre)


def _excepciones():
    return _script("pip-audit-excepciones")


def _git(repo: Path, *args: str) -> str:
    base = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    return subprocess.run(  # noqa: S603
        [*base, *args], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()


def _commit(repo: Path, nombre: str) -> str:
    (repo / nombre).write_text(nombre, encoding="utf-8")
    _git(repo, "add", nombre)
    _git(repo, "commit", "-q", "-m", nombre)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo_con_merge(tmp_path: Path) -> tuple[Path, str, set[str]]:
    """main en `antes`; despues se mergea una rama que trae otra rama mergeada adentro."""
    _git(tmp_path, "init", "-q", "-b", "main")
    antes = _commit(tmp_path, "base")
    _git(tmp_path, "update-ref", "refs/remotes/origin/main", antes)
    _git(tmp_path, "switch", "-q", "-c", "pr")
    propio = _commit(tmp_path, "propio")
    _git(tmp_path, "switch", "-q", "-c", "otra", antes)
    ajeno = _commit(tmp_path, "entra-por-merge")
    _git(tmp_path, "switch", "-q", "pr")
    _git(tmp_path, "merge", "-q", "--no-ff", "-m", "merge otra", "otra")
    return tmp_path, antes, {propio, ajeno}


@pytest.mark.parametrize(
    ("evento", "antes_del_push", "rama"),
    [
        ("pull_request", "", "1/merge"),
        ("push", "antes", "main"),
        ("push", CEROS, "sentry"),
        ("push", "f" * 40, "sentry"),
        ("push", CEROS, "main"),
    ],
)
def test_gitleaks_ve_todos_los_commits_que_entran(
    repo_con_merge, evento: str, antes_del_push: str, rama: str
) -> None:
    repo, antes, nuevos = repo_con_merge
    if antes_del_push == "antes":
        antes_del_push = antes
    commits = _script("ci-gitleaks").rango(repo, evento, "main", antes_del_push, rama)
    assert nuevos <= set(_git(repo, "rev-list", commits).split())


def test_un_binario_con_otro_sha256_no_se_ejecuta() -> None:
    with pytest.raises(ValueError, match="sha256"):
        _script("ci-gitleaks").verificar(b"otro binario")


def test_el_paso_gitleaks_corre_el_script_propio() -> None:
    paso = _paso("gitleaks")
    assert paso["run"] == "python3 scripts/ci-gitleaks.py"
    assert "--first-parent" not in (RAIZ / "scripts" / "ci-gitleaks.py").read_text("utf-8")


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
    modulo.leer(modulo.LISTA.read_text(encoding="utf-8"))


def test_una_lista_sin_excepciones_es_valida() -> None:
    assert _excepciones().leer("# solo comentarios\n\n") == []


@pytest.mark.parametrize(
    "linea",
    ["PYSEC-1", "PYSEC-1 | 2026-12-29 |", "PYSEC-1 | ayer | motivo", "PYSEC-1 | | motivo"],
)
def test_una_excepcion_sin_fecha_o_motivo_se_rechaza(linea: str) -> None:
    with pytest.raises(ValueError):
        _excepciones().leer(linea)
