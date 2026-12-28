"""Controles de gasto del camino del tutor.

- El historial que viaja al modelo tiene tope; la sesión guarda todo.
- El límite de mensajes por minuto no se apaga si Redis falla.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import fakeredis.aioredis
import pytest
from fastapi import HTTPException
from tutor_service.config import settings
from tutor_service.routes import episodes
from tutor_service.services.clients import PromptConfig, RetrievalResult
from tutor_service.services.session import SessionManager
from tutor_service.services.tutor_core import TutorCore
from tutor_service.services.ventana_historial import ventana_de_historial


class _Governance:
    async def get_prompt(self, name: str, version: str) -> PromptConfig:
        return PromptConfig(name=name, version=version, content="prompt", hash="a" * 64)


class _Content:
    async def retrieve(self, **_kwargs: Any) -> RetrievalResult:
        return RetrievalResult(chunks=[], chunks_used_hash="0" * 64, latency_ms=1.0)


class _AI:
    def __init__(self) -> None:
        self.last_messages: list[dict] = []

    async def stream(self, messages: list[dict], **_kwargs: Any) -> AsyncIterator[dict]:
        self.last_messages = messages
        yield {"type": "chunk", "content": "respuesta"}


class _CTR:
    async def publish_event(self, event: dict, tenant_id: UUID, caller_id: UUID) -> str:
        return "id"

    async def find_open_episode(self, **_kwargs: Any) -> dict | None:
        return None


@pytest.fixture
async def redis_client():
    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    yield client
    await client.aclose()


@pytest.fixture
def fake_ai() -> _AI:
    return _AI()


@pytest.fixture
def tutor(redis_client, fake_ai) -> TutorCore:
    return TutorCore(
        governance=_Governance(),
        content=_Content(),
        ai_gateway=fake_ai,
        ctr=_CTR(),
        sessions=SessionManager(redis_client),
    )


def _historial(turnos: int, largo: int = 10) -> list[dict[str, str]]:
    mensajes = [{"role": "system", "content": "prompt del tutor"}]
    for i in range(turnos):
        mensajes.append({"role": "user", "content": f"u{i}".ljust(largo, "x")})
        mensajes.append({"role": "assistant", "content": f"a{i}".ljust(largo, "x")})
    return mensajes


def test_historial_corto_viaja_entero() -> None:
    mensajes = _historial(3)
    assert ventana_de_historial(mensajes, max_mensajes=40, max_chars=60_000) == mensajes


def test_tope_de_mensajes_conserva_system_y_los_ultimos_turnos() -> None:
    mensajes = _historial(100)
    ventana = ventana_de_historial(mensajes, max_mensajes=40, max_chars=60_000)

    assert ventana[0] == mensajes[0]
    assert len(ventana) == 41
    assert ventana[1:] == mensajes[-40:]
    assert ventana[1]["role"] == "user"


def test_tope_de_caracteres_corta_por_turno_entero() -> None:
    mensajes = _historial(10, largo=1000)  # 2000 caracteres por turno
    ventana = ventana_de_historial(mensajes, max_mensajes=40, max_chars=5000)

    cola = ventana[1:]
    assert len(cola) == 4  # dos turnos enteros; el tercero no entra
    assert cola == mensajes[-4:]
    assert cola[0]["role"] == "user"


def test_el_ultimo_turno_va_aunque_supere_el_tope() -> None:
    mensajes = _historial(3, largo=1000)
    ventana = ventana_de_historial(mensajes, max_mensajes=40, max_chars=10)
    assert ventana == [mensajes[0], *mensajes[-2:]]


def test_tope_impar_no_deja_una_respuesta_sin_su_pregunta() -> None:
    ventana = ventana_de_historial(_historial(10), max_mensajes=5, max_chars=60_000)
    assert [m["role"] for m in ventana] == ["system", "user", "assistant", "user", "assistant"]


def test_no_modifica_la_lista_original() -> None:
    mensajes = _historial(50)
    copia = [dict(m) for m in mensajes]
    ventana_de_historial(mensajes, max_mensajes=4, max_chars=60_000)
    assert mensajes == copia


async def test_episodio_largo_manda_ventana_y_la_sesion_guarda_todo(
    tutor: TutorCore,
    fake_ai,
    redis_client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "history_max_messages", 4)
    episode_id = await tutor.open_episode(
        tenant_id=uuid4(),
        comision_id=uuid4(),
        student_pseudonym=uuid4(),
        problema_id=uuid4(),
        curso_config_hash="c" * 64,
        classifier_config_hash="b" * 64,
    )
    for i in range(6):
        async for _ in tutor.interact(episode_id, f"pregunta {i}"):
            pass

    enviados = fake_ai.last_messages
    previos = [m for m in enviados[:-1] if m["role"] in ("user", "assistant")]
    assert len(previos) == 4
    assert previos[0]["content"] == "pregunta 3"
    assert enviados[0]["role"] == "system"
    assert "pregunta 5" in enviados[-1]["content"]

    state = await SessionManager(redis_client).get(episode_id)
    assert state is not None
    assert len(state.messages) == 1 + 12
    assert state.messages[1]["content"] == "pregunta 0"


class _RedisCaido:
    async def incr(self, _key: str) -> int:
        raise ConnectionError("redis no responde")


async def test_limite_de_mensajes_falla_cerrado_si_redis_no_responde(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(episodes, "_get_redis", _RedisCaido)

    with pytest.raises(HTTPException) as exc:
        await episodes._enforce_message_rate_limit(uuid4())

    assert exc.value.status_code == 503


async def test_limite_de_mensajes_corta_al_superar_el_tope(
    redis_client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(episodes, "_get_redis", lambda: redis_client)
    monkeypatch.setattr(settings, "message_rate_limit_per_minute", 2)
    user_id = uuid4()

    await episodes._enforce_message_rate_limit(user_id)
    await episodes._enforce_message_rate_limit(user_id)
    with pytest.raises(HTTPException) as exc:
        await episodes._enforce_message_rate_limit(user_id)

    assert exc.value.status_code == 429
