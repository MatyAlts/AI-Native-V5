"""Los flags nuevos del contenedor, con Docker REAL.

Un flag que rompe el lenguaje no se ve en un test de unidad: el argv esta bien
y la corrida falla. Aca se corre de verdad Java y Python con todo puesto
(`--memory-swap`, `--ulimit`, `--pull=never`, tmpfs `noexec`, fuente por
entorno) y se comprueba que cada control hace lo que dice.

Marcado `integration`, como `test_hu015_docker_real.py`: se corre a mano con
`pytest apps/execution-service/tests/integration -m integration`.
Sin Docker FALLA, no se saltea.
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
from uuid import uuid4

import pytest
from execution_service.config import settings
from execution_service.services import docker_runner

pytestmark = pytest.mark.integration

JAVA_IMAGE_LOCAL = "eclipse-temurin:21-jdk"
PYTHON_IMAGE_LOCAL = "python:3.12-slim"

JAVA_SUMA = """
import java.util.Scanner;
public class Main {
    public static void main(String[] args) {
        Scanner sc = new Scanner(System.in);
        int a = sc.nextInt();
        int b = sc.nextInt();
        System.out.println(a + b);
    }
}
"""


@pytest.fixture
def docker_real(monkeypatch):
    assert shutil.which("docker"), "necesita Docker real: no se saltea"
    monkeypatch.setattr(settings, "python_image", PYTHON_IMAGE_LOCAL)
    monkeypatch.setattr(settings, "java_image", JAVA_IMAGE_LOCAL)
    # La primera corrida en frio de la JVM puede pasar los 10 s en una maquina
    # de desarrollo; aca se prueban los flags, no el limite de tiempo.
    monkeypatch.setattr(settings, "execution_wall_time_limit_seconds", 60.0)


async def test_java_compila_y_corre_con_los_flags_nuevos(docker_real) -> None:
    r = await docker_runner.run_java(JAVA_SUMA, "2 40\n")
    assert r.exit_code == 0, r.stderr
    assert r.stdout.strip() == "42"


async def test_java_que_no_compila_sigue_dando_101(docker_real) -> None:
    r = await docker_runner.run_java("public class Main { esto no compila }", "")
    assert r.exit_code == 101


async def test_python_corre_con_los_flags_nuevos(docker_real) -> None:
    r = await docker_runner.run_python("print(int(input()) * 2)", "21\n")
    assert r.exit_code == 0, r.stderr
    assert r.stdout.strip() == "42"


async def test_el_fuente_con_comillas_y_saltos_llega_entero(docker_real) -> None:
    fuente = "print('a\\'b')\nprint(\"$HOME `x` \\\\ %s\")\n"
    r = await docker_runner.run_python(fuente, "")
    assert r.exit_code == 0, r.stderr
    assert r.stdout == "a'b\n$HOME `x` \\ %s\n"


async def test_no_se_puede_ejecutar_un_binario_desde_work(docker_real) -> None:
    fuente = (
        "import os, shutil, subprocess\n"
        "shutil.copy('/bin/true', '/work/t')\n"
        "os.chmod('/work/t', 0o755)\n"
        "try:\n"
        "    subprocess.run(['/work/t'], check=True)\n"
        "    print('EJECUTO')\n"
        "except PermissionError:\n"
        "    print('BLOQUEADO')\n"
    )
    r = await docker_runner.run_python(fuente, "")
    assert r.stdout.strip() == "BLOQUEADO", (r.stdout, r.stderr)


async def test_no_se_puede_escribir_un_archivo_mas_grande_que_el_tmpfs(docker_real) -> None:
    fuente = (
        "try:\n"
        "    with open('/work/grande', 'wb') as f:\n"
        "        for _ in range(100):\n"
        "            f.write(b'x' * 1024 * 1024)\n"
        "    print('ESCRIBIO')\n"
        "except OSError:\n"
        "    print('CORTADO')\n"
    )
    r = await docker_runner.run_python(fuente, "")
    assert "ESCRIBIO" not in r.stdout, (r.stdout, r.stderr)


async def test_el_limite_de_archivos_abiertos_se_aplica(docker_real) -> None:
    fuente = "import resource\nprint(resource.getrlimit(resource.RLIMIT_NOFILE))\n"
    r = await docker_runner.run_python(fuente, "")
    assert r.stdout.strip() == "(512, 512)", (r.stdout, r.stderr)


async def test_el_fuente_no_aparece_en_la_lista_de_procesos(docker_real) -> None:
    # Generada al correr: asi no figura en ningun archivo ni en el comando que
    # lanzo la prueba, solo en el fuente del alumno.
    marca = f"marca_{uuid4().hex}"
    fuente = f"import time\n# {marca}\ntime.sleep(4)\nprint('fin')\n"
    corrida = asyncio.create_task(docker_runner.run_python(fuente, ""))
    await asyncio.sleep(2)
    ps = subprocess.run(
        ["ps", "-axww", "-o", "args="],
        capture_output=True,
        text=True,
        check=True,
    )
    r = await corrida
    assert r.stdout.strip() == "fin", r.stderr
    del_cli = [ln for ln in ps.stdout.splitlines() if "docker run" in ln and "exec-" in ln]
    assert del_cli, "no se vio el proceso `docker run` de la corrida"
    assert not any(marca in ln for ln in ps.stdout.splitlines())


async def test_una_imagen_que_no_esta_no_se_descarga(docker_real, monkeypatch) -> None:
    monkeypatch.setattr(settings, "python_image", "python:0.0-no-existe")
    r = await docker_runner.run_python("print(1)", "")
    assert r.exit_code != 0
    assert "print" not in r.stdout
