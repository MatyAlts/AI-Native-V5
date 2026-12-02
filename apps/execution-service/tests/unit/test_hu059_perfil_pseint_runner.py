"""Aceptación HU-059 + HU-061 (orquestador, antes de construir; el constructor
no la modifica). Criterios acordados con Juani el 29/11/2026.

Decisión de Juani: en PSeInt las variables SIEMPRE se declaran con `Definir`
(HU-059) y `=` también asigna (HU-061). Lo que anda en el navegador tiene que
andar igual en la corrección con IA.

Ojo: el runner del servidor NO corre PSeInt oficial. Corre la imagen
`PSEINT_IMAGE` (`infrastructure/pseint-sandbox.Dockerfile`), que trae el mismo
intérprete del navegador (`packages/pseint/src/cli.ts` empaquetado en
`/opt/pseint/run.js`). El perfil lo decide `correrCli` (probado en
`packages/pseint/tests/perfil-plataforma.test.ts`, C05); acá se fija el resto
de la cadena.

C05  El comando que arma el runner es exactamente `node /opt/pseint/run.js`,
     sin opciones que puedan apagar el perfil, y la imagen que se publica sale
     de `cli.ts`, que corre con `PERFIL_PLATAFORMA`. La prueba de humo del
     workflow que publica la imagen exige el perfil de la plataforma (`x = 5`
     asigna y una variable sin `Definir` sale con código 1), así no se puede
     publicar una imagen con el perfil viejo.
"""

from __future__ import annotations

import re
from pathlib import Path

from execution_service.config import settings
from execution_service.services import docker_runner

RAIZ = Path(__file__).resolve().parents[4]


def test_c05_el_comando_del_runner_es_el_punto_de_entrada_sin_opciones(monkeypatch) -> None:
    monkeypatch.setattr(
        settings, "pseint_image", "ghcr.io/ejemplo/pseint-sandbox@sha256:" + "0" * 64
    )
    args = docker_runner._docker_args_pseint('Algoritmo a\n\tEscribir "hola"\nFinAlgoritmo\n')
    comando = " ".join(args[args.index(settings.pseint_image) + 1 :])
    assert comando.endswith("node /opt/pseint/run.js"), comando
    assert "perfil" not in comando.lower() and "--" not in comando.split("run.js")[-1]


def test_c05_la_imagen_empaqueta_cli_ts_y_cli_ts_usa_el_perfil_de_la_plataforma() -> None:
    dockerfile = (RAIZ / "infrastructure/pseint-sandbox.Dockerfile").read_text(encoding="utf-8")
    assert "src/cli.ts" in dockerfile and "/out/run.js" in dockerfile
    cli = (RAIZ / "packages/pseint/src/cli.ts").read_text(encoding="utf-8")
    assert "PERFIL_PLATAFORMA" in cli, "cli.ts tiene que correr con PERFIL_PLATAFORMA"


def test_c05_la_prueba_de_humo_de_la_imagen_exige_el_perfil_de_la_plataforma() -> None:
    flujo = (RAIZ / ".github/workflows/pseint-sandbox.yml").read_text(encoding="utf-8")
    humo = flujo[flujo.index("Prueba de humo") :]
    assert re.search(r"\\t\w+ = \d", humo), "la prueba de humo no corre una asignación con `=`"
    assert re.search(r'test "\$\w+" = "1"', humo), (
        "la prueba de humo no exige código 1 para una variable sin Definir"
    )
