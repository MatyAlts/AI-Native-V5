"""Aceptación HU-116 (tutor-service) · el tope de la respuesta del tutor es 4.096.

Causa de las vacías, confirmada en OpenRouter (12/12/2026): DeepSeek V4.1 Flash
razona antes de responder y, con el tope de 2.048 tokens, a veces lo gasta
entero pensando (`finish_reason: length`) y no llega a escribir. Juani decidió
subir el tope a 4.096 en esta misma historia.

C06  Lo que el tutor le pide al ai-gateway en cada turno lleva `max_tokens` 4.096.
"""

from __future__ import annotations

import json
from uuid import uuid4

import httpx
import respx
from tutor_service.services.clients import AIGatewayClient

BASE = "http://ai-gateway.test"


@respx.mock
async def test_c06_el_turno_del_tutor_pide_4096_tokens() -> None:
    sse = 'data: {"type": "token", "content": "hola"}\n\ndata: {"type": "done"}\n\n'
    ruta = respx.post(f"{BASE}/api/v1/stream").mock(
        return_value=httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})
    )
    cliente = AIGatewayClient(BASE)

    # Así lo llama `TutorCore.interact`: sin pasar `max_tokens`.
    async for _ in cliente.stream(
        messages=[{"role": "user", "content": "¿cómo ves mi lógica?"}],
        model="deepseek/deepseek-v4.1-flash-20261017",
        tenant_id=uuid4(),
    ):
        pass

    assert ruta.called
    enviado = json.loads(ruta.calls.last.request.content)
    assert enviado["max_tokens"] == 4096
