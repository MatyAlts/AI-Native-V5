"""Endurecimiento del contenedor de cada corrida.

Los flags valen para los tres lenguajes: salen de `_docker_args_base`.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from execution_service.config import settings
from execution_service.services import docker_runner


class _CorteError(Exception):
    """Corta la prueba apenas se ve con que se lanzo el proceso."""


ARGUMENTOS = {
    "java": docker_runner._docker_args,
    "python": docker_runner._docker_args_python,
    "pseint": docker_runner._docker_args_pseint,
}


@pytest.fixture(params=sorted(ARGUMENTOS))
def args(request: pytest.FixtureRequest) -> list[str]:
    return ARGUMENTOS[request.param]()


def test_sin_swap(args: list[str]) -> None:
    memoria = f"{settings.execution_memory_limit_kb}k"
    assert f"--memory={memoria}" in args
    assert f"--memory-swap={memoria}" in args


def test_limites_de_archivos(args: list[str]) -> None:
    assert "--ulimit=nofile=512:512" in args
    assert f"--ulimit=fsize={64 * 1024 * 1024}:{64 * 1024 * 1024}" in args


def test_una_corrida_no_descarga_imagenes(args: list[str]) -> None:
    assert "--pull=never" in args


def test_el_tmpfs_no_permite_ejecutar(args: list[str]) -> None:
    tmpfs = next(a for a in args if a.startswith("--tmpfs="))
    opciones = tmpfs.split(":", 1)[1].split(",")
    assert "noexec" in opciones
    assert "nosuid" in opciones
    assert "nodev" in opciones
    assert "exec" not in opciones


def test_los_controles_de_siempre_siguen(args: list[str]) -> None:
    for flag in (
        "--network=none",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--read-only",
        f"--user={docker_runner.CONTAINER_USER}",
    ):
        assert flag in args


def test_las_opciones_van_antes_de_la_imagen(args: list[str]) -> None:
    """Lo que va despues de la imagen es el comando del contenedor, no un flag."""
    imagen = next(i for i, a in enumerate(args) if a == "sh") - 1
    for i, a in enumerate(args):
        if a.startswith("--"):
            assert i < imagen, a


async def test_el_fuente_no_va_en_la_linea_de_comandos(monkeypatch: pytest.MonkeyPatch) -> None:
    fuente = "class Main { /* codigo-del-alumno */ }"
    visto: dict[str, object] = {}

    async def _exec(*argv: str, **kwargs: object) -> None:
        visto["argv"] = argv
        visto["env"] = kwargs.get("env")
        raise _CorteError

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _exec)

    with pytest.raises(_CorteError):
        await docker_runner._correr(
            docker_runner._docker_args(), "", source_code=fuente, compila=True
        )

    argv = visto["argv"]
    assert isinstance(argv, tuple)
    assert not any("codigo-del-alumno" in a for a in argv)
    assert argv[argv.index("SRC") - 1] == "-e"
    env = visto["env"]
    assert isinstance(env, dict)
    assert env["SRC"] == fuente


def test_la_imagen_del_runner_instala_solo_su_paquete() -> None:
    dockerfile = Path(__file__).resolve().parents[2] / "Dockerfile.runner"
    texto = dockerfile.read_text(encoding="utf-8")
    ordenes = [ln for ln in texto.splitlines() if not ln.lstrip().startswith("#")]
    assert any("uv sync --package platform-execution-service" in ln for ln in ordenes)
    assert not any("--all-packages" in ln for ln in ordenes)
