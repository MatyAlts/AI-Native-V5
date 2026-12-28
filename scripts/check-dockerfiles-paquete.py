#!/usr/bin/env python3
"""Chequea que cada imagen de servicio Python instale y copie solo su paquete.

Revisa `apps/*/Dockerfile*`. Para cada uno, con el nombre del paquete que
declara el `pyproject.toml` de esa carpeta, falla si:

  - usa `--all-packages` (instala las dependencias de todos los servicios);
  - no tiene ningun `uv sync`, o alguno no lleva `--package <su paquete>`,
    `--no-dev` y `--frozen` (o `--locked`);
  - la etapa final copia el repo entero (`COPY . ...` o
    `COPY --from=<etapa> /app /app`);
  - la etapa final no copia `/app/.venv`, la carpeta del propio paquete o la de
    un paquete del workspace del que depende (directa o indirectamente). Sin
    esa carpeta el paquete queda instalado como editable apuntando a un
    directorio que no existe, y el import falla recien al arrancar.

Solo stdlib (necesita `tomllib`, Python 3.11 o mas) y salida ASCII (consola
cp1252 de Windows).
"""

from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def _nombre_normalizado(nombre: str) -> str:
    return re.sub(r"[-_.]+", "-", nombre).lower()


def _nombre_de_requisito(requisito: str) -> str:
    m = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", requisito)
    return _nombre_normalizado(m.group(1)) if m else ""


def paquetes_del_workspace(raiz: Path) -> dict[str, tuple[str, list[str]]]:
    """Nombre del paquete -> (carpeta relativa, dependencias declaradas)."""
    with (raiz / "pyproject.toml").open("rb") as f:
        miembros = tomllib.load(f)["tool"]["uv"]["workspace"]["members"]
    paquetes: dict[str, tuple[str, list[str]]] = {}
    for patron in miembros:
        for carpeta in sorted(raiz.glob(patron)):
            archivo = carpeta / "pyproject.toml"
            if not archivo.is_file():
                continue
            with archivo.open("rb") as f:
                proyecto = tomllib.load(f)["project"]
            deps = [_nombre_de_requisito(d) for d in proyecto.get("dependencies", [])]
            paquetes[_nombre_normalizado(proyecto["name"])] = (
                carpeta.relative_to(raiz).as_posix(),
                deps,
            )
    return paquetes


def carpetas_necesarias(paquete: str, paquetes: dict[str, tuple[str, list[str]]]) -> list[str]:
    """Carpetas del paquete y de los paquetes del workspace de los que depende."""
    vistos: list[str] = []
    pendientes = [paquete]
    while pendientes:
        actual = pendientes.pop()
        if actual in vistos or actual not in paquetes:
            continue
        vistos.append(actual)
        pendientes.extend(paquetes[actual][1])
    return sorted(paquetes[n][0] for n in vistos)


def instrucciones(texto: str) -> list[str]:
    """Instrucciones del Dockerfile, con las continuaciones `\\` unidas."""
    salida: list[str] = []
    actual = ""
    for cruda in texto.splitlines():
        linea = cruda.strip()
        if not actual and (not linea or linea.startswith("#")):
            continue
        if linea.startswith("#"):
            continue
        if linea.endswith("\\"):
            actual += linea[:-1] + " "
            continue
        salida.append((actual + linea).strip())
        actual = ""
    if actual.strip():
        salida.append(actual.strip())
    return salida


def _etapa_final(instr: list[str]) -> list[str]:
    etapa: list[str] = []
    for i in instr:
        if re.match(r"FROM\s", i, re.IGNORECASE):
            etapa = []
        etapa.append(i)
    return etapa


def _fuentes_copy(instruccion: str) -> tuple[bool, list[str]]:
    """(viene de otra etapa, fuentes) de una instruccion COPY."""
    args = instruccion.split()[1:]
    de_etapa = any(a.startswith("--from=") for a in args)
    rutas = [a for a in args if not a.startswith("--")]
    return de_etapa, rutas[:-1]


def _errores_de_instalacion(instr: list[str], paquete: str) -> list[str]:
    errores: list[str] = []
    if any("--all-packages" in i for i in instr):
        errores.append("usa --all-packages: instala las dependencias de todos los servicios")

    syncs = [i for i in instr if re.match(r"RUN\s", i, re.IGNORECASE) and "uv sync" in i]
    if not syncs:
        errores.append("no tiene ningun `uv sync`")
    for s in syncs:
        m = re.search(r"--package[=\s]+(\S+)", s)
        if m is None:
            errores.append(f"un `uv sync` no lleva --package {paquete}")
        elif _nombre_normalizado(m.group(1)) != paquete:
            errores.append(f"un `uv sync` instala {m.group(1)} y el paquete es {paquete}")
        if "--no-dev" not in s:
            errores.append("un `uv sync` no lleva --no-dev")
        if "--frozen" not in s and "--locked" not in s:
            errores.append("un `uv sync` no lleva --frozen: puede resolver versiones nuevas")
    return errores


def _errores_de_copia(instr: list[str], necesarias: list[str]) -> list[str]:
    errores: list[str] = []
    copiadas: list[str] = []
    for i in _etapa_final(instr):
        if not re.match(r"COPY\s", i, re.IGNORECASE):
            continue
        de_etapa, fuentes = _fuentes_copy(i)
        for fuente in fuentes:
            limpia = fuente.rstrip("/")
            if (de_etapa and limpia == "/app") or (not de_etapa and limpia in {".", "./"}):
                errores.append(f"la etapa final copia el repo entero (`{i}`)")
            elif de_etapa and limpia.startswith("/app/"):
                copiadas.append(limpia.removeprefix("/app/"))

    if ".venv" not in copiadas:
        errores.append("la etapa final no copia /app/.venv")
    for carpeta in necesarias:
        # Vale copiar la carpeta, un padre suyo o su `src`.
        cubierta = any(
            c == carpeta or carpeta.startswith(c + "/") or c == f"{carpeta}/src" for c in copiadas
        )
        if not cubierta:
            errores.append(f"la etapa final no copia /app/{carpeta} (paquete del que depende)")
    return errores


def errores_de(texto: str, paquete: str, necesarias: list[str]) -> list[str]:
    """Errores de un Dockerfile cuyo paquete es `paquete`."""
    instr = instrucciones(texto)
    return _errores_de_instalacion(instr, paquete) + _errores_de_copia(instr, necesarias)


def revisar(raiz: Path) -> list[str]:
    paquetes = paquetes_del_workspace(raiz)
    por_carpeta = {carpeta: nombre for nombre, (carpeta, _) in paquetes.items()}
    errores: list[str] = []
    for f in sorted(raiz.glob("apps/*/Dockerfile*")):
        rel = f.relative_to(raiz).as_posix()
        paquete = por_carpeta.get(f.parent.relative_to(raiz).as_posix())
        if paquete is None:
            errores.append(f"{rel}: la carpeta no es un paquete del workspace")
            continue
        necesarias = carpetas_necesarias(paquete, paquetes)
        errores.extend(
            f"{rel}: {e}" for e in errores_de(f.read_text(encoding="utf-8"), paquete, necesarias)
        )
    return errores


def main() -> int:
    errores = revisar(RAIZ)
    for e in errores:
        print(f"[FAIL] {e}")
    if errores:
        return 1
    total = len(list(RAIZ.glob("apps/*/Dockerfile*")))
    print(f"[OK] {total} Dockerfiles instalan y copian solo su paquete")
    return 0


if __name__ == "__main__":
    sys.exit(main())
