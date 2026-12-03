"""HU-079 · Aceptación (execution-service): un caso que se pasa del tiempo se reintenta una vez.

Corrida 07 (02/12/2026): en la corrección con IA de PSeInt el PRIMER caso público
de cada ejercicio volvió con salida vacía y fallado, y los demás pasaron. La
investigación lo reprodujo: el primer `docker run` se pasa de los 10 s (arranque
del contenedor o imagen bajándose) y `_correr` devuelve `timed_out=True` con
stdout vacío. El código del alumno estaba bien.

Contrato: en `executor.run_cases`, si una corrida vuelve con `timed_out`, ese
caso se corre UNA vez más y vale el segundo resultado. Un bucle infinito real
falla las dos veces.

C01  Primer intento con timeout y segundo bien: el caso pasa con la salida real.
N01  Si las dos veces se pasa del tiempo, el caso queda en error y se corrió dos
     veces (no hay reintentos infinitos).
N02  Un caso que falla de verdad (salida distinta, sin timeout) no se reintenta.
N03  El reintento se usa UNA vez por corrida: un bucle infinito con varios casos
     no duplica el tiempo de todos (la corrección le da 90 s al sandbox entero).
"""

from __future__ import annotations

from uuid import uuid4

from execution_service.services import executor
from execution_service.services.academic_client import Ejercicio, TestCase
from execution_service.services.docker_runner import DockerRunResult
from execution_service.services.executor import run_cases
from execution_service.services.result_mapper import CaseStatus

DOBLE = "Algoritmo doble\n\tDefinir n Como Entero\n\tLeer n\n\tEscribir n * 2\nFinAlgoritmo\n"


def _tc(i: int, stdin: str, expected: str) -> TestCase:
    return TestCase(
        id=f"t{i}",
        name=f"caso {i}",
        type="stdin_stdout",
        code=stdin,
        expected=expected,
        is_public=True,
        weight=1.0,
    )


def _ej(cases: list[TestCase]) -> Ejercicio:
    return Ejercicio(id=uuid4(), language="pseint", inicial_codigo=None, test_cases=cases)


def _ok(stdout: str) -> DockerRunResult:
    return DockerRunResult(
        exit_code=0, stdout=stdout, stderr="", timed_out=False, compile_failed=False
    )


_TIMEOUT = DockerRunResult(exit_code=-1, stdout="", stderr="", timed_out=True, compile_failed=False)


def _runner(guion: list[DockerRunResult], llamadas: list[str]):
    """Runner falso: devuelve el guion en orden y después el doble del stdin."""

    class _Falso:
        def __init__(self, *a, **k) -> None:
            pass

        async def run_pseint(self, source_code: str, stdin: str = "") -> DockerRunResult:
            llamadas.append(stdin)
            if guion:
                return guion.pop(0)
            return _ok(f"{int(stdin.strip()) * 2}\n")

    return _Falso


async def test_c01_timeout_del_primer_intento_se_reintenta(monkeypatch) -> None:
    llamadas: list[str] = []
    monkeypatch.setattr(executor, "RunnerClient", _runner([_TIMEOUT], llamadas))
    r = await run_cases(
        source_code=DOBLE, ejercicio=_ej([_tc(1, "21\n", "42\n"), _tc(2, "5\n", "10\n")])
    )
    assert r.cases[0].status == CaseStatus.PASS, f"el primer caso quedó {r.cases[0].status}"
    assert r.cases[0].got == "42\n"
    assert r.cases[1].status == CaseStatus.PASS
    assert llamadas == ["21\n", "21\n", "5\n"]


async def test_n01_dos_timeouts_quedan_en_error_sin_mas_reintentos(monkeypatch) -> None:
    llamadas: list[str] = []
    monkeypatch.setattr(executor, "RunnerClient", _runner([_TIMEOUT, _TIMEOUT], llamadas))
    r = await run_cases(source_code=DOBLE, ejercicio=_ej([_tc(1, "21\n", "42\n")]))
    assert r.cases[0].status != CaseStatus.PASS
    assert llamadas == ["21\n", "21\n"]


async def test_n02_un_fallo_real_no_se_reintenta(monkeypatch) -> None:
    llamadas: list[str] = []
    monkeypatch.setattr(executor, "RunnerClient", _runner([_ok("43\n")], llamadas))
    r = await run_cases(source_code=DOBLE, ejercicio=_ej([_tc(1, "21\n", "42\n")]))
    assert r.cases[0].status == CaseStatus.FAIL
    assert llamadas == ["21\n"]


async def test_n03_un_solo_reintento_por_corrida(monkeypatch) -> None:
    llamadas: list[str] = []
    guion = [_TIMEOUT] * 6
    monkeypatch.setattr(executor, "RunnerClient", _runner(guion, llamadas))
    r = await run_cases(
        source_code=DOBLE,
        ejercicio=_ej([_tc(1, "1\n", "2\n"), _tc(2, "2\n", "4\n"), _tc(3, "3\n", "6\n")]),
    )
    assert all(c.status != CaseStatus.PASS for c in r.cases)
    # 1 reintento en total: el primer caso dos veces, los otros una.
    assert llamadas == ["1\n", "1\n", "2\n", "3\n"]
