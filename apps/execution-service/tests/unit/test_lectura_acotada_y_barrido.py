"""La salida se lee de a bloques con tope, y los contenedores viejos se limpian.

Antes la corrida acumulaba TODO lo que imprimia el programa en memoria del
runner y recien despues lo cortaba. Ahora se lee de a bloques, se corta al
pasar el tope (el programa se mata y cuenta como error) y un barrido quita los
contenedores de corridas anteriores.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from execution_service import runner_main
from execution_service.config import settings
from execution_service.services import docker_runner

LIMITE = settings.execution_max_output_bytes


class _Entrada:
    def write(self, _datos: bytes) -> None:
        pass

    async def drain(self) -> None:
        pass

    def close(self) -> None:
        pass


class _Salida:
    """Pipe que entrega bloques sin fin hasta que lo matan."""

    def __init__(self, proc: _Proceso, *, infinita: bool, contenido: bytes = b"") -> None:
        self._proc = proc
        self._infinita = infinita
        self._resto = contenido
        self.leido = 0

    async def read(self, n: int = -1) -> bytes:
        await asyncio.sleep(0)
        if self._proc.matado:
            return b""
        if self._infinita:
            self.leido += n
            return b"x" * n
        bloque, self._resto = self._resto[:n], self._resto[n:]
        self.leido += len(bloque)
        return bloque


class _Proceso:
    def __init__(self, *, out_infinita: bool, err_infinita: bool, out: bytes = b"") -> None:
        self.matado = False
        self.returncode: int | None = None
        self.stdin = _Entrada()
        self.stdout = _Salida(self, infinita=out_infinita, contenido=out)
        self.stderr = _Salida(self, infinita=err_infinita)

    def kill(self) -> None:
        self.matado = True
        self.returncode = -9

    async def wait(self) -> int:
        if self.returncode is None:
            self.returncode = 0
        return self.returncode


def _parchar(monkeypatch: pytest.MonkeyPatch, proc: _Proceso) -> list[str]:
    muertos: list[str] = []

    async def _crear(*_a: object, **_k: object) -> _Proceso:
        return proc

    async def _matar(nombre: str) -> None:
        muertos.append(nombre)

    monkeypatch.setattr(docker_runner.asyncio, "create_subprocess_exec", _crear)
    monkeypatch.setattr(docker_runner, "_matar_contenedor", _matar)
    return muertos


@pytest.mark.parametrize("por", ["stdout", "stderr"])
async def test_salida_sin_fin_se_corta_y_se_mata_el_contenedor(
    monkeypatch: pytest.MonkeyPatch, por: str
) -> None:
    proc = _Proceso(out_infinita=por == "stdout", err_infinita=por == "stderr")
    muertos = _parchar(monkeypatch, proc)

    r = await asyncio.wait_for(
        docker_runner._correr(["docker", "run", "img"], "", source_code="x", compila=True),
        timeout=5,
    )

    assert r.salida_excedida is True
    assert r.timed_out is False
    assert r.exit_code != 0
    assert len(muertos) == 1 and muertos[0].startswith("exec-")
    assert proc.matado
    leido = proc.stdout.leido if por == "stdout" else proc.stderr.leido
    assert leido <= LIMITE + 2 * docker_runner._BLOQUE_LECTURA
    texto = r.stdout if por == "stdout" else r.stderr
    assert "salida cortada" in texto
    assert "bucle" in texto


async def test_salida_corta_pasa_intacta_y_sin_kill(monkeypatch: pytest.MonkeyPatch) -> None:
    proc = _Proceso(out_infinita=False, err_infinita=False, out=b"Hola\n42\n")
    muertos = _parchar(monkeypatch, proc)

    r = await docker_runner._correr(["docker", "run", "img"], "", source_code="x", compila=True)

    assert r.stdout == "Hola\n42\n"
    assert r.salida_excedida is False
    assert r.exit_code == 0
    assert muertos == []


async def test_salida_justo_en_el_tope_no_se_corta(monkeypatch: pytest.MonkeyPatch) -> None:
    proc = _Proceso(out_infinita=False, err_infinita=False, out=b"a" * LIMITE)
    muertos = _parchar(monkeypatch, proc)

    r = await docker_runner._correr(["docker", "run", "img"], "", source_code="x", compila=True)

    assert r.salida_excedida is False
    assert len(r.stdout) == LIMITE
    assert muertos == []


def test_el_contenedor_lleva_etiqueta_y_limite_interno() -> None:
    java = docker_runner._docker_args()
    py = docker_runner._docker_args_python()
    pse = docker_runner._docker_args_pseint()
    for args in (java, py, pse):
        assert "--label=sandbox=exec" in args
        assert "timeout -s KILL" in args[-1]
    # la compilacion de Java queda fuera del limite interno
    assert "javac Main.java 2>&1 || exit 101; timeout -s KILL" in java[-1]


class _FakeDocker:
    def __init__(self, ids: dict[str, datetime], falla: bool = False) -> None:
        self.ids = ids
        self.falla = falla
        self.kills: list[str] = []

    async def __call__(self, *args: str) -> tuple[int, str]:
        if self.falla:
            return 1, ""
        if args[0] == "ps":
            return 0, "\n".join(self.ids)
        if args[0] == "inspect":
            return 0, self.ids[args[-1]].strftime("%Y-%m-%dT%H:%M:%S.123456789Z")
        if args[0] == "kill":
            self.kills.append(args[-1])
            return 0, ""
        raise AssertionError(args)


async def test_barrido_mata_solo_los_que_superan_la_edad(monkeypatch: pytest.MonkeyPatch) -> None:
    ahora = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)
    fake = _FakeDocker(
        {"viejo": ahora - timedelta(seconds=300), "joven": ahora - timedelta(seconds=5)}
    )
    monkeypatch.setattr(docker_runner, "_docker", fake)

    matados = await docker_runner.barrer_huerfanos(40, ahora=ahora)

    assert fake.kills == ["viejo"]
    assert matados == 1


async def test_barrido_con_edad_cero_mata_todos(monkeypatch: pytest.MonkeyPatch) -> None:
    ahora = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)
    fake = _FakeDocker({"a": ahora - timedelta(seconds=1), "b": ahora - timedelta(seconds=2)})
    monkeypatch.setattr(docker_runner, "_docker", fake)

    await docker_runner.barrer_huerfanos(0, ahora=ahora)

    assert sorted(fake.kills) == ["a", "b"]


async def test_barrido_de_arranque_no_toca_los_recientes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ahora = datetime.now(UTC)
    fake = _FakeDocker(
        {"viejo": ahora - timedelta(seconds=300), "joven": ahora - timedelta(seconds=5)}
    )
    monkeypatch.setattr(docker_runner, "_docker", fake)

    await runner_main._barrer_al_arrancar()

    assert fake.kills == ["viejo"]


async def test_barrido_no_propaga_errores_del_daemon(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(docker_runner, "_docker", _FakeDocker({}, falla=True))

    assert await docker_runner.barrer_huerfanos(40) == 0
