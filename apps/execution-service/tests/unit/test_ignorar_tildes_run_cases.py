"""ignorar-tildes-en-tests · la opcion del caso llega del academic-service al veredicto.

La tabla compartida (`test_comparacion_salida.py`) prueba `outputs_match` suelto.
Esto prueba el CAMINO: el JSON del caso en academic -> `TestCase.ignorar_tildes`
-> `run_cases` -> `to_sandbox_result`. Es el que usan Java y la correccion con IA,
y si se corta en algun punto la opcion se pierde en silencio y el caso vuelve a
fallar por las tildes.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from execution_service.services import academic_client, executor
from execution_service.services.academic_client import Ejercicio, TestCase
from execution_service.services.docker_runner import DockerRunResult
from execution_service.services.executor import run_cases
from execution_service.services.result_mapper import CaseStatus

ESPERADO = "Ingrese el número: El doble es 14\n"
SIN_TILDES = "Ingrese el numero: El doble es 14\n"


def _tc(*, ignorar_tildes: bool) -> TestCase:
    return TestCase(
        id="t1",
        name="pide el numero",
        type="stdin_stdout",
        code="7\n",
        expected=ESPERADO,
        is_public=True,
        weight=1.0,
        ignorar_tildes=ignorar_tildes,
    )


def _runner(stdout: str):
    class _Falso:
        def __init__(self, *a, **k) -> None:
            pass

        async def run_java(self, source_code: str, stdin: str = "") -> DockerRunResult:
            return DockerRunResult(
                exit_code=0, stdout=stdout, stderr="", timed_out=False, compile_failed=False
            )

    return _Falso


@pytest.mark.parametrize(
    ("ignorar", "esperado"),
    [(True, CaseStatus.PASS), (False, CaseStatus.FAIL)],
    ids=["opcion-prendida-pasa", "opcion-apagada-falla-como-siempre"],
)
async def test_java_sin_tildes_pasa_solo_con_la_opcion(monkeypatch, ignorar, esperado) -> None:
    monkeypatch.setattr(executor, "RunnerClient", _runner(SIN_TILDES))
    ej = Ejercicio(
        id=uuid4(), language="java", inicial_codigo=None, test_cases=[_tc(ignorar_tildes=ignorar)]
    )
    r = await run_cases(source_code="class Main {}", ejercicio=ej)
    assert r.cases[0].status == esperado


def test_testcase_sin_la_opcion_es_el_criterio_de_siempre() -> None:
    tc = TestCase(
        id="t1", name="x", type="stdin_stdout", code="", expected="a", is_public=True, weight=1.0
    )
    assert tc.ignorar_tildes is False


class _Resp:
    def __init__(self, body: dict) -> None:
        self.status_code = 200
        self._body = body

    def json(self) -> dict:
        return self._body


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [(True, True), (False, False), (None, False), ("true", False)],
    ids=["true", "false", "ausente", "string-no-prende"],
)
async def test_el_cliente_lee_la_opcion_del_json(monkeypatch, valor, esperado) -> None:
    caso = {"id": "t1", "name": "x", "type": "stdin_stdout", "code": "", "expected": "a"}
    if valor is not None:
        caso["ignorar_tildes"] = valor
    body = {"id": str(uuid4()), "language": "java", "test_cases": [caso]}

    class _Http:
        def __init__(self, *a, **k) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a) -> None:
            return None

        async def get(self, *a, **k) -> _Resp:
            return _Resp(body)

    monkeypatch.setattr(academic_client.httpx, "AsyncClient", _Http)
    ej = await academic_client.AcademicClient("http://academic").get_ejercicio(uuid4(), uuid4())
    assert ej.test_cases[0].ignorar_tildes is esperado
