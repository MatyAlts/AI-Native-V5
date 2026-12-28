"""El `.dockerignore` de la raiz filtra el contexto sin romper ningun COPY.

Simula el contexto de build sobre los archivos versionados y comprueba que:
- `.git` y los archivos `.env*` no entran al contexto;
- todo lo que copian los Dockerfiles (COPY y bind mounts) sigue presente.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]


def _regex(patron: str) -> re.Pattern[str]:
    salida, i = "", 0
    while i < len(patron):
        c = patron[i]
        if patron.startswith("**/", i):
            salida += "(?:.*/)?"
            i += 3
        elif patron.startswith("**", i):
            salida += ".*"
            i += 2
        elif c == "*":
            salida += "[^/]*"
            i += 1
        elif c == "?":
            salida += "[^/]"
            i += 1
        else:
            salida += re.escape(c)
            i += 1
    return re.compile(f"^{salida}$")


def _reglas() -> list[tuple[bool, re.Pattern[str]]]:
    reglas = []
    for cruda in (RAIZ / ".dockerignore").read_text(encoding="utf-8").splitlines():
        linea = cruda.strip()
        if not linea or linea.startswith("#"):
            continue
        negada = linea.startswith("!")
        reglas.append((negada, _regex(linea.lstrip("!").strip("/"))))
    return reglas


def _entra(ruta: str, reglas) -> bool:
    """Ultima regla que coincide con la ruta o con un directorio padre gana."""
    partes = ruta.split("/")
    prefijos = ["/".join(partes[: n + 1]) for n in range(len(partes))]
    entra = True
    for negada, rx in reglas:
        if any(rx.match(p) for p in prefijos):
            entra = negada
    return entra


def _archivos() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files"], cwd=RAIZ, capture_output=True, text=True, check=True
    ).stdout
    return [f for f in out.splitlines() if f]


def _dockerfiles() -> list[Path]:
    return [
        RAIZ / p for p in _archivos() if re.search(r"(^|/)(Dockerfile[^/]*|[^/]*\.Dockerfile)$", p)
    ]


def _fuentes_copiadas() -> set[str]:
    fuentes: set[str] = set()
    for df in _dockerfiles():
        for linea in df.read_text(encoding="utf-8").splitlines():
            s = linea.strip()
            if s.startswith("COPY ") and "--from" not in s:
                args = [a for a in s.split()[1:] if not a.startswith("--")]
                fuentes.update(a for a in args[:-1] if a != ".")
            for m in re.finditer(r"source=([^,\s]+)", s):
                if not m.group(1).startswith("/"):
                    fuentes.add(m.group(1))
    return fuentes


def test_dockerignore_existe():
    assert (RAIZ / ".dockerignore").is_file()


def test_excluye_git_y_archivos_de_entorno():
    reglas = _reglas()
    assert not _entra(".git", reglas)
    assert not _entra(".git/config", reglas)
    assert not _entra(".env", reglas)
    assert not _entra("apps/api-gateway/.env", reglas)
    assert not _entra("apps/api-gateway/.env.prod", reglas)
    for f in _archivos():
        base = f.rsplit("/", 1)[-1]
        if base.startswith(".env"):
            assert not _entra(f, reglas), f"{f} entra al contexto"


def test_los_copy_de_los_dockerfiles_siguen_en_el_contexto():
    reglas = _reglas()
    archivos = _archivos()
    fuentes = _fuentes_copiadas()
    # Sanidad: el simulador ve lo que sabemos que se copia.
    for esperado in (
        "infrastructure/nginx-frontends.conf",
        "tests/fixtures/",
        "scripts/check-clerk-key.sh",
    ):
        assert esperado in fuentes, f"no se detecto el COPY de {esperado}"
    for fuente in sorted(fuentes):
        base = fuente.rstrip("/")
        incluidos = [
            f for f in archivos if (f == base or f.startswith(base + "/")) and _entra(f, reglas)
        ]
        assert incluidos, f"{fuente}: ningun archivo versionado queda en el contexto"
        todos = [f for f in archivos if f == base or f.startswith(base + "/")]
        perdidos = [f for f in todos if f not in incluidos]
        assert not perdidos, f"{fuente}: se pierden {perdidos[:5]}"


def test_copy_de_todo_el_repo_conserva_el_workspace():
    """La etapa de build de los servicios hace `COPY . /app` + `uv sync --package`.

    uv necesita el workspace completo (todos los `pyproject.toml` y el lock)
    aunque instale un solo paquete.
    """
    reglas = _reglas()
    for f in _archivos():
        if re.match(r"(apps|packages)/[^/]+/(pyproject\.toml|src/)", f):
            assert _entra(f, reglas), f
    assert _entra("uv.lock", reglas)
    assert _entra("pyproject.toml", reglas)
    assert _entra("ai-native-prompts/manifest.yaml", reglas)
