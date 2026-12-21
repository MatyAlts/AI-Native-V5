"""Las llamadas directas del tutor llevan el token de service-account.

No pasan por el api-gateway, así que no traen su firma: con
`REQUIRE_GATEWAY_SIGNATURE` prendido en el destino, sin el token darían 401.
El caso más delicado es el CTR, donde una escritura rechazada es un evento
perdido de la traza.
"""

from __future__ import annotations

from uuid import uuid4

import httpx
import pytest
import respx
from tutor_service.config import settings
from tutor_service.services.academic_client import AcademicClient
from tutor_service.services.clients import ContentClient, CTRClient
from tutor_service.services.evaluation_client import EvaluationClient

TOKEN = "token-de-servicio-para-tests"
HEADER = "x-internal-service-token"
CTR = "http://ctr:8007"
CONTENT = "http://content:8009"
ACADEMIC = "http://academic:8002"
EVALUATION = "http://evaluation:8004"


async def _llamar_a_todos() -> dict[str, httpx.Request]:
    capturadas: dict[str, httpx.Request] = {}

    def _capturar(nombre: str, respuesta: httpx.Response):
        def _side_effect(request: httpx.Request) -> httpx.Response:
            capturadas[nombre] = request
            return respuesta

        return _side_effect

    respx.post(f"{CTR}/api/v1/events").mock(
        side_effect=_capturar("ctr", httpx.Response(202, json={"message_id": "1-0"}))
    )
    respx.post(f"{CONTENT}/api/v1/retrieve").mock(
        side_effect=_capturar(
            "content",
            httpx.Response(200, json={"chunks": [], "chunks_used_hash": "h", "latency_ms": 1}),
        )
    )
    respx.get(url__startswith=f"{ACADEMIC}/api/v1/comisiones/").mock(
        side_effect=_capturar("academic", httpx.Response(404))
    )
    respx.get(f"{EVALUATION}/api/v1/entregas/declaracion-pendiente").mock(
        side_effect=_capturar("evaluation", httpx.Response(200, json={"pendiente": False}))
    )

    tenant, user = uuid4(), uuid4()
    await CTRClient(CTR).publish_event({"x": 1}, tenant_id=tenant, caller_id=user)
    await ContentClient(CONTENT).retrieve(
        query="q", top_k=1, tenant_id=tenant, caller_id=user, materia_id=uuid4()
    )
    await AcademicClient(ACADEMIC).get_comision(uuid4(), tenant_id=tenant, caller_id=user)
    await EvaluationClient(EVALUATION).declaracion_pendiente(
        uuid4(), tenant_id=tenant, student_pseudonym=user
    )
    return capturadas


@respx.mock
async def test_mandan_el_token_cuando_esta_configurado(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "internal_service_token", TOKEN)

    capturadas = await _llamar_a_todos()

    assert set(capturadas) == {"ctr", "content", "academic", "evaluation"}
    for nombre, request in capturadas.items():
        assert request.headers.get(HEADER) == TOKEN, nombre


@respx.mock
async def test_sin_token_configurado_no_mandan_el_header(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "internal_service_token", "")

    capturadas = await _llamar_a_todos()

    for nombre, request in capturadas.items():
        assert HEADER not in request.headers, nombre
