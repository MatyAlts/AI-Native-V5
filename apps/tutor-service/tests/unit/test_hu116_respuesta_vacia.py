"""Aceptación HU-116 (tutor-service) · una respuesta vacía no se guarda.

Aunque el ai-gateway ya no debería mandarla, el tutor no puede dar por buena
una respuesta sin texto: se guardaba en la conversación (y la tanda de vacías
seguidas del Pre sugiere que eso la hacía repetir) y salía un `done` mudo.

C04  Si el modelo no devuelve texto, `interact` no termina en `done`: falla
     (o emite `error`), no publica `tutor_respondio` y no guarda el turno.
N03  Después de una vacía, la pregunta siguiente funciona y la conversación
     queda system, user, assistant: sin el turno vacío.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import fakeredis.aioredis
import pytest
from tutor_service.services.clients import PromptConfig, RetrievalResult, RetrievedChunk
from tutor_service.services.session import SessionManager
from tutor_service.services.tutor_core import TutorCore


# Copias de los fakes de test_tutor_core.py (los tests no son un paquete importable).
class FakeGovernanceClient:
    async def get_prompt(self, name: str, version: str) -> PromptConfig:
        return PromptConfig(
            name=name,
            version=version,
            content="Eres un tutor socrático. Guía sin dar la respuesta.",
            hash="abc" + "0" * 61,
        )


class FakeContentClient:
    def __init__(self) -> None:
        self.called_with: list[dict] = []

    async def retrieve(
        self,
        query: str,
        comision_id: UUID,
        top_k: int,
        tenant_id: UUID,
        caller_id: UUID,
        materia_id: UUID | None = None,
    ) -> RetrievalResult:
        self.called_with.append(
            {
                "query": query,
                "comision_id": comision_id,
                "tenant_id": tenant_id,
                "top_k": top_k,
            }
        )
        return RetrievalResult(
            chunks=[
                RetrievedChunk(
                    id=uuid4(),
                    contenido="La recursión es una técnica donde una función se llama a sí misma.",
                    material_nombre="Apunte 3 - Recursión.pdf",
                    score_rerank=0.92,
                ),
            ],
            chunks_used_hash="deadbeef" + "0" * 56,
            latency_ms=45.0,
        )


class FakeCTRClient:
    def __init__(self) -> None:
        self.published_events: list[dict] = []

    async def publish_event(self, event: dict, tenant_id: UUID, caller_id: UUID) -> str:
        self.published_events.append(event)
        return f"fake-msg-id-{len(self.published_events)}"

    async def find_open_episode(
        self,
        tenant_id: UUID,
        caller_id: UUID,
        student_pseudonym: UUID,
        problema_id: UUID,
        ejercicio_id: UUID | None = None,
    ) -> dict | None:
        # Sin episodio existente por default → open_episode crea uno nuevo.
        return None


class GatewayConRespuestas:
    """Devuelve, en orden, las respuestas dadas (una lista de chunks por turno)."""

    def __init__(self, turnos: list[list[str]]) -> None:
        self.turnos = turnos
        self.n = 0
        self.ultimos_mensajes: list[dict] = []

    async def stream(
        self,
        messages: list[dict],
        model: str,
        tenant_id: UUID,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        materia_id: UUID | None = None,
    ) -> AsyncIterator[dict]:
        self.ultimos_mensajes = messages
        chunks = self.turnos[min(self.n, len(self.turnos) - 1)]
        self.n += 1
        for c in chunks:
            yield {"type": "chunk", "content": c}
        yield {"type": "usage", "provider": "openrouter", "tokens_input": 8000, "tokens_output": 0}


@pytest.fixture
async def redis_client():
    c = fakeredis.aioredis.FakeRedis(decode_responses=True)
    yield c
    await c.aclose()


async def _abrir(tutor: TutorCore) -> UUID:
    return await tutor.open_episode(
        tenant_id=uuid4(),
        comision_id=uuid4(),
        student_pseudonym=uuid4(),
        problema_id=uuid4(),
        curso_config_hash="c" * 64,
        classifier_config_hash="b" * 64,
    )


async def _preguntar(tutor: TutorCore, ep: UUID, texto: str) -> tuple[list[dict], Exception | None]:
    eventos: list[dict] = []
    try:
        async for e in tutor.interact(ep, texto):
            eventos.append(e)
    except Exception as exc:
        return eventos, exc
    return eventos, None


def _tutor(redis_client, gateway, ctr) -> TutorCore:
    return TutorCore(
        governance=FakeGovernanceClient(),
        content=FakeContentClient(),
        ai_gateway=gateway,
        ctr=ctr,
        sessions=SessionManager(redis_client),
    )


@pytest.mark.parametrize("vacia", [[], [""], ["", "  ", "\n"]])
async def test_c04_respuesta_vacia_no_termina_en_done_ni_se_guarda(redis_client, vacia) -> None:
    ctr = FakeCTRClient()
    tutor = _tutor(redis_client, GatewayConRespuestas([vacia]), ctr)
    ep = await _abrir(tutor)
    ctr.published_events.clear()

    eventos, exc = await _preguntar(tutor, ep, "¿cómo ves mi lógica?")

    tipos = [e["type"] for e in eventos]
    assert "done" not in tipos
    assert exc is not None or "error" in tipos
    assert [
        e["event_type"] for e in ctr.published_events if e["event_type"] == "tutor_respondio"
    ] == []
    state = await SessionManager(redis_client).get(ep)
    assert state is not None
    assert [m["role"] for m in state.messages] == ["system"]


async def test_n03_despues_de_una_vacia_la_siguiente_anda_sin_turno_vacio(redis_client) -> None:
    ctr = FakeCTRClient()
    gateway = GatewayConRespuestas([[""], ["¿Qué ", "probaste?"]])
    tutor = _tutor(redis_client, gateway, ctr)
    ep = await _abrir(tutor)

    await _preguntar(tutor, ep, "¿cómo ves mi lógica?")
    eventos, exc = await _preguntar(tutor, ep, "¿cómo ves mi lógica?")

    assert exc is None
    assert eventos[-1]["type"] == "done"
    assert "".join(e["content"] for e in eventos if e["type"] == "chunk") == "¿Qué probaste?"
    # Lo que se le mandó al modelo en el segundo turno no arrastra un assistant vacío.
    assert all(m["content"].strip() for m in gateway.ultimos_mensajes if m["role"] == "assistant")
    state = await SessionManager(redis_client).get(ep)
    assert [m["role"] for m in state.messages] == ["system", "user", "assistant"]
    assert state.messages[2]["content"] == "¿Qué probaste?"
