"""Tests de resume_episode (ADR-055, fix plataforma 2026-06-10 #2).

Cubre:
  - Happy path: episodio paused → sesión reconstruida (seq=events_count,
    historia conversacional, código, model del episodio) SIN emitir eventos.
  - Continuidad de seq: el primer evento post-resume sale con el seq que el
    partition_worker espera (events_count).
  - Gates: 404 episodio inexistente, 403 estudiante ajeno / tenant ajeno,
    409 episodio cerrado.
  - Heal: episodio "open" sin sesión (TTL Redis vencido) también se reanuda.
  - Idempotencia: sesión viva → no se toca ni se relee el CTR.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import fakeredis.aioredis
import pytest
from fastapi import HTTPException
from tutor_service.services.clients import PromptConfig, RetrievalResult
from tutor_service.services.session import SessionManager
from tutor_service.services.tutor_core import TutorCore

PROMPT_HASH = "abc" + "0" * 61


class _FakeGov:
    async def get_prompt(self, name: str, version: str) -> PromptConfig:
        return PromptConfig(name=name, version=version, content="prompt-sistema", hash=PROMPT_HASH)


class _FakeContent:
    async def retrieve(
        self, query: str, comision_id: UUID, top_k: int, tenant_id: UUID, caller_id: UUID
    ) -> RetrievalResult:
        return RetrievalResult(chunks=[], chunks_used_hash="d" * 64, latency_ms=1.0)


class _FakeAI:
    async def stream(
        self,
        messages: list[dict],
        model: str,
        tenant_id: UUID,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> AsyncIterator[dict]:
        if False:
            yield {"type": "chunk", "content": ""}


class _FakeCTR:
    """CTR fake con get_episode configurable (forma EpisodeWithEvents)."""

    def __init__(self) -> None:
        self.published_events: list[dict[str, Any]] = []
        self.episodes: dict[str, dict] = {}
        self.get_episode_calls = 0

    async def publish_event(self, event: dict, tenant_id: UUID, caller_id: UUID) -> str:
        self.published_events.append(event)
        return f"msg-{len(self.published_events)}"

    async def get_episode(self, episode_id: UUID, tenant_id: UUID, caller_id: UUID) -> dict | None:
        self.get_episode_calls += 1
        return self.episodes.get(str(episode_id))


def _ts(seq: int) -> str:
    return datetime(2026, 6, 10, 12, 0, seq, tzinfo=UTC).isoformat().replace("+00:00", "Z")


def _paused_episode(
    episode_id: UUID,
    tenant_id: UUID,
    student_id: UUID,
    estado: str = "paused",
) -> dict:
    """EpisodeWithEvents de un episodio con 5 eventos: abierto, prompt,
    respuesta, edición de código y abandono."""
    comision_id = uuid4()
    problema_id = uuid4()

    def _event(seq: int, event_type: str, payload: dict) -> dict:
        return {
            "event_uuid": str(uuid4()),
            "episode_id": str(episode_id),
            "seq": seq,
            "event_type": event_type,
            "ts": _ts(seq),
            "payload": payload,
            "prompt_system_hash": PROMPT_HASH,
            "prompt_system_version": "v1.0.0",
            "classifier_config_hash": "b" * 64,
        }

    return {
        "id": str(episode_id),
        "tenant_id": str(tenant_id),
        "comision_id": str(comision_id),
        "student_pseudonym": str(student_id),
        "problema_id": str(problema_id),
        "estado": estado,
        "opened_at": _ts(0),
        "closed_at": None,
        "events_count": 5,
        "last_chain_hash": "e" * 64,
        "integrity_compromised": False,
        "prompt_system_hash": PROMPT_HASH,
        "classifier_config_hash": "b" * 64,
        "curso_config_hash": "c" * 64,
        "events": [
            _event(
                0,
                "episodio_abierto",
                {
                    "student_pseudonym": str(student_id),
                    "problema_id": str(problema_id),
                    "comision_id": str(comision_id),
                    "curso_config_hash": "c" * 64,
                    "model": "claude-haiku-test",
                },
            ),
            _event(1, "prompt_enviado", {"content": "como hago un while?", "prompt_kind": "free"}),
            _event(2, "tutor_respondio", {"content": "que condicion tendria que cortar?"}),
            _event(3, "edicion_codigo", {"snapshot": "while True:\n    pass", "origin": "typed"}),
            _event(
                4,
                "episodio_abandonado",
                {"reason": "beforeunload", "last_activity_seconds_ago": 0.0},
            ),
        ],
    }


@pytest.fixture
async def redis_client():
    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    yield client
    await client.aclose()


@pytest.fixture
def fake_ctr() -> _FakeCTR:
    return _FakeCTR()


@pytest.fixture
def tutor(redis_client, fake_ctr) -> TutorCore:
    return TutorCore(
        governance=_FakeGov(),
        content=_FakeContent(),
        ai_gateway=_FakeAI(),
        ctr=fake_ctr,
        sessions=SessionManager(redis_client),
    )


async def test_resume_reconstruye_sesion_sin_emitir_eventos(
    tutor: TutorCore, fake_ctr: _FakeCTR
) -> None:
    tenant_id, student_id, episode_id = uuid4(), uuid4(), uuid4()
    ep = _paused_episode(episode_id, tenant_id, student_id)
    fake_ctr.episodes[str(episode_id)] = ep

    ctx = await tutor.resume_episode(episode_id=episode_id, tenant_id=tenant_id, user_id=student_id)

    # NO se emitió ningún evento al CTR (ADR-055: reanudación derivable).
    assert fake_ctr.published_events == []

    # Contexto devuelto para navegación del frontend.
    assert ctx["episode_id"] == episode_id
    assert ctx["problema_id"] == UUID(ep["problema_id"])
    assert ctx["ejercicio_id"] is None

    # La sesión quedó reconstruida con el seq que el worker espera.
    state = await tutor.sessions.get(episode_id)
    assert state is not None
    assert state.seq == 5  # events_count del episodio persistido
    assert state.tenant_id == tenant_id
    assert state.student_pseudonym == student_id
    assert state.model == "claude-haiku-test"
    assert state.prompt_system_hash == PROMPT_HASH
    assert state.curso_config_hash == "c" * 64
    assert state.current_code == "while True:\n    pass"

    # Historia: system + user + assistant (el abandono no entra al contexto).
    roles = [m["role"] for m in state.messages]
    assert roles == ["system", "user", "assistant"]
    assert state.messages[1]["content"] == "como hago un while?"


async def test_resume_primer_evento_posterior_usa_seq_esperado(
    tutor: TutorCore, fake_ctr: _FakeCTR
) -> None:
    """El partition_worker exige seq == events_count: el primer evento luego
    del resume tiene que salir con seq=5 (el abandono fue seq=4)."""
    tenant_id, student_id, episode_id = uuid4(), uuid4(), uuid4()
    fake_ctr.episodes[str(episode_id)] = _paused_episode(episode_id, tenant_id, student_id)

    await tutor.resume_episode(episode_id=episode_id, tenant_id=tenant_id, user_id=student_id)
    seq = await tutor.emit_codigo_ejecutado(
        episode_id=episode_id,
        user_id=student_id,
        payload={"code": "print(1)", "stdout": "1", "stderr": "", "duration_ms": 3.0},
    )

    assert seq == 5
    assert fake_ctr.published_events[-1]["seq"] == 5
    assert fake_ctr.published_events[-1]["event_type"] == "codigo_ejecutado"


async def test_resume_404_si_episodio_no_existe(tutor: TutorCore) -> None:
    with pytest.raises(HTTPException) as exc_info:
        await tutor.resume_episode(episode_id=uuid4(), tenant_id=uuid4(), user_id=uuid4())
    assert exc_info.value.status_code == 404


async def test_resume_403_si_estudiante_ajeno(tutor: TutorCore, fake_ctr: _FakeCTR) -> None:
    tenant_id, student_id, episode_id = uuid4(), uuid4(), uuid4()
    fake_ctr.episodes[str(episode_id)] = _paused_episode(episode_id, tenant_id, student_id)

    with pytest.raises(HTTPException) as exc_info:
        await tutor.resume_episode(
            episode_id=episode_id,
            tenant_id=tenant_id,
            user_id=uuid4(),  # otro estudiante
        )
    assert exc_info.value.status_code == 403
    assert await tutor.sessions.get(episode_id) is None


async def test_resume_403_si_tenant_ajeno(tutor: TutorCore, fake_ctr: _FakeCTR) -> None:
    tenant_id, student_id, episode_id = uuid4(), uuid4(), uuid4()
    fake_ctr.episodes[str(episode_id)] = _paused_episode(episode_id, tenant_id, student_id)

    other_tenant = uuid4()
    with pytest.raises(HTTPException) as exc_info:
        await tutor.resume_episode(
            episode_id=episode_id, tenant_id=other_tenant, user_id=student_id
        )
    assert exc_info.value.status_code == 403


async def test_resume_409_si_episodio_cerrado(tutor: TutorCore, fake_ctr: _FakeCTR) -> None:
    tenant_id, student_id, episode_id = uuid4(), uuid4(), uuid4()
    fake_ctr.episodes[str(episode_id)] = _paused_episode(
        episode_id, tenant_id, student_id, estado="closed"
    )

    with pytest.raises(HTTPException) as exc_info:
        await tutor.resume_episode(episode_id=episode_id, tenant_id=tenant_id, user_id=student_id)
    assert exc_info.value.status_code == 409
    assert await tutor.sessions.get(episode_id) is None


async def test_resume_heal_de_episodio_open_sin_sesion(
    tutor: TutorCore, fake_ctr: _FakeCTR
) -> None:
    """Episodio `open` cuya sesión Redis venció por TTL sin abandono: el
    resume lo cura reconstruyendo la sesión (gate documentado en ADR-055)."""
    tenant_id, student_id, episode_id = uuid4(), uuid4(), uuid4()
    fake_ctr.episodes[str(episode_id)] = _paused_episode(
        episode_id, tenant_id, student_id, estado="open"
    )

    await tutor.resume_episode(episode_id=episode_id, tenant_id=tenant_id, user_id=student_id)
    state = await tutor.sessions.get(episode_id)
    assert state is not None
    assert state.seq == 5


async def test_resume_desbloquea_episodio_con_integridad_comprometida(
    tutor: TutorCore, fake_ctr: _FakeCTR
) -> None:
    """Un episodio marcado `integrity_compromised` se reanuda a proposito.

    Ese estado lo pone el partition_worker cuando un evento no pudo entrar en
    la cadena y termino en la DLQ. A partir de ahi el contador de seq quedo
    adelantado respecto de `events_count` y todo evento nuevo del episodio se
    rechaza: el alumno escribe y nada se guarda.

    Bloquear la reanudacion lo dejaria sin poder ni entrar al ejercicio, que
    es peor. Reanudar repone el contador desde `events_count` y lo desbloquea;
    la marca del episodio no se toca — el hueco en la cadena queda registrado.
    """
    tenant_id, student_id, episode_id = uuid4(), uuid4(), uuid4()
    fake_ctr.episodes[str(episode_id)] = _paused_episode(
        episode_id, tenant_id, student_id, estado="integrity_compromised"
    )

    await tutor.resume_episode(episode_id=episode_id, tenant_id=tenant_id, user_id=student_id)

    state = await tutor.sessions.get(episode_id)
    assert state is not None
    assert state.seq == 5  # events_count del episodio persistido

    # El proximo evento reserva exactamente `events_count`: el seq que el
    # partition_worker espera. La cadena vuelve a avanzar.
    assert await tutor.sessions.next_seq(state) == 5


async def test_resume_idempotente_con_sesion_viva(tutor: TutorCore, fake_ctr: _FakeCTR) -> None:
    """Si la sesión ya existe (doble click / dos pestañas), el resume devuelve
    el atajo idempotente sin resetear el seq.

    Nota authz (fix #12): el GET al CTR corre ANTES del atajo idempotente para
    validar dueño/tenant, por lo que el caso idempotente SÍ relee el CTR (1 GET
    extra). Lo que se preserva es no tocar la sesión ni recomputar el estado.
    """
    tenant_id, student_id, episode_id = uuid4(), uuid4(), uuid4()
    fake_ctr.episodes[str(episode_id)] = _paused_episode(episode_id, tenant_id, student_id)

    await tutor.resume_episode(episode_id=episode_id, tenant_id=tenant_id, user_id=student_id)
    state_before = await tutor.sessions.get(episode_id)
    assert state_before is not None

    # Avanzar el seq simulando actividad post-resume.
    await tutor.sessions.next_seq(state_before)

    ctx = await tutor.resume_episode(episode_id=episode_id, tenant_id=tenant_id, user_id=student_id)

    state_after = await tutor.sessions.get(episode_id)
    assert state_after is not None
    assert state_after.seq == 6  # NO se reseteó al events_count persistido
    assert ctx["episode_id"] == episode_id


async def test_resume_403_si_estudiante_ajeno_con_sesion_viva(
    tutor: TutorCore, fake_ctr: _FakeCTR
) -> None:
    """Regresión authz (fix #12): un no-dueño NO puede colarse por el atajo
    idempotente. Aunque el episodio tenga sesión viva, el resume valida
    dueño/tenant ANTES del early-return y devuelve 403 — nunca 200 con el
    contexto de otro alumno.
    """
    tenant_id, student_id, episode_id = uuid4(), uuid4(), uuid4()
    fake_ctr.episodes[str(episode_id)] = _paused_episode(episode_id, tenant_id, student_id)

    # El dueño legítimo reanuda: queda una sesión viva en Redis.
    await tutor.resume_episode(episode_id=episode_id, tenant_id=tenant_id, user_id=student_id)
    assert await tutor.sessions.get(episode_id) is not None

    # Un estudiante ajeno intenta reanudar el MISMO episodio con sesión viva.
    intruder = uuid4()
    with pytest.raises(HTTPException) as exc_info:
        await tutor.resume_episode(episode_id=episode_id, tenant_id=tenant_id, user_id=intruder)
    assert exc_info.value.status_code == 403

    # La sesión del dueño sigue intacta — no se devolvió su contexto al intruso.
    state = await tutor.sessions.get(episode_id)
    assert state is not None
    assert state.student_pseudonym == student_id


# ── tutor-ve-salida-de-ejecucion ────────────────────────────────────


def _con_eventos(ep: dict, extra: list[tuple[str, dict]]) -> dict:
    """Reemplaza el abandono final por `extra` (seq 4..)."""
    base = ep["events"][:4]
    plantilla = base[0]
    for i, (et, payload) in enumerate(extra, start=4):
        base.append(
            {
                **plantilla,
                "event_uuid": str(uuid4()),
                "seq": i,
                "event_type": et,
                "ts": _ts(i),
                "payload": payload,
            }
        )
    ep["events"] = base
    ep["events_count"] = len(base)
    return ep


def _ejecucion(code: str, stdout: str = "", stderr: str = "") -> dict:
    return {
        "code": code,
        "stdout": stdout,
        "stderr": stderr,
        "duration_ms": 7.0,
        "runtime": "pyodide-0.26",
    }


async def _reanudar(tutor: TutorCore, fake_ctr: _FakeCTR, extra: list[tuple[str, dict]]):
    tenant_id, student_id, episode_id = uuid4(), uuid4(), uuid4()
    fake_ctr.episodes[str(episode_id)] = _con_eventos(
        _paused_episode(episode_id, tenant_id, student_id), extra
    )
    await tutor.resume_episode(episode_id=episode_id, tenant_id=tenant_id, user_id=student_id)
    state = await tutor.sessions.get(episode_id)
    assert state is not None
    return state


async def test_resume_reconstruye_last_execution_identico_al_de_la_sesion_viva(
    tutor: TutorCore, fake_ctr: _FakeCTR
) -> None:
    from tutor_service.services.contexto_ejecucion import construir_ultima_ejecucion

    payload = _ejecucion("print(x)", stdout="o" * 3000, stderr="Traceback\n" + "e" * 5000)
    state = await _reanudar(tutor, fake_ctr, [("codigo_ejecutado", payload)])

    assert state.last_execution == construir_ultima_ejecucion(payload)
    assert state.last_execution["stderr"].startswith("[... ")
    assert state.current_code == "print(x)"


async def test_resume_con_dos_ejecuciones_gana_la_ultima(
    tutor: TutorCore, fake_ctr: _FakeCTR
) -> None:
    state = await _reanudar(
        tutor,
        fake_ctr,
        [
            ("codigo_ejecutado", _ejecucion("a", stderr="NameError primero")),
            ("codigo_ejecutado", _ejecucion("b", stdout="segundo")),
        ],
    )
    assert state.last_execution["stdout"] == "segundo"
    assert state.last_execution["stderr"] == ""


async def test_resume_con_edicion_posterior_marca_desactualizada(
    tutor: TutorCore, fake_ctr: _FakeCTR
) -> None:
    from tutor_service.services.contexto_ejecucion import formatear_bloque

    state = await _reanudar(
        tutor,
        fake_ctr,
        [
            ("codigo_ejecutado", _ejecucion("a = 1", stderr="boom")),
            ("edicion_codigo", {"snapshot": "a = 2", "origin": "typed"}),
        ],
    )
    assert state.current_code == "a = 2"
    assert "edito el codigo despues de ejecutarlo" in formatear_bloque(
        state.last_execution, state.current_code
    )


async def test_resume_ejecucion_que_termina_tarde_no_pisa_una_edicion_posterior(
    tutor: TutorCore, fake_ctr: _FakeCTR
) -> None:
    """Misma regla que la sesión viva: los eventos llegan a 1 s de distancia
    (`_ts`), y una corrida de 5 s que termina después de una edición hecha
    mientras corría no pisa el código del editor al reanudar."""
    larga = {**_ejecucion("viejo", stdout="nombe"), "duration_ms": 5000.0}
    state = await _reanudar(
        tutor,
        fake_ctr,
        [
            ("edicion_codigo", {"snapshot": "viejo", "origin": "student_typed"}),
            ("edicion_codigo", {"snapshot": "completo", "origin": "student_typed"}),
            ("codigo_ejecutado", larga),
        ],
    )
    assert state.current_code == "completo"
    assert state.last_execution["stdout"] == "nombe"


async def test_resume_ejecucion_corta_despues_de_editar_si_pisa(
    tutor: TutorCore, fake_ctr: _FakeCTR
) -> None:
    state = await _reanudar(
        tutor,
        fake_ctr,
        [
            ("edicion_codigo", {"snapshot": "a = 1", "origin": "student_typed"}),
            ("codigo_ejecutado", _ejecucion("a = 2")),
        ],
    )
    assert state.current_code == "a = 2"


async def test_resume_una_ejecucion_no_cuenta_como_edicion(
    tutor: TutorCore, fake_ctr: _FakeCTR
) -> None:
    """Dos ejecuciones seguidas no se tapan entre sí al reanudar: solo una
    `edicion_codigo` marca el editor. La segunda corrida (1,5 s, arranca a
    los 0,5 s) es posterior a la única edición (0 s), aunque termine después
    de la primera corrida (1 s). Si la primera contara como edición, la
    segunda quedaría como vieja y el tutor seguiría con `x`."""
    segunda = {**_ejecucion("y"), "duration_ms": 1500.0}
    state = await _reanudar(
        tutor,
        fake_ctr,
        [
            ("edicion_codigo", {"snapshot": "x", "origin": "student_typed"}),
            ("codigo_ejecutado", _ejecucion("x")),
            ("codigo_ejecutado", segunda),
        ],
    )
    assert state.current_code == "y"


async def test_resume_sin_codigo_ejecutado_deja_last_execution_none(
    tutor: TutorCore, fake_ctr: _FakeCTR
) -> None:
    state = await _reanudar(tutor, fake_ctr, [])
    assert state.last_execution is None


# ── HU-009 C07: el resultado de Probar sobrevive a reanudar ─────────


def _probar(total: int, passed: int) -> dict:
    return {
        "test_count_total": total,
        "test_count_passed": passed,
        "test_count_failed": total - passed,
        "tests_publicos": total,
        "tests_hidden": 0,
        "ejecucion_ms": 10,
    }


async def test_resume_reconstruye_el_ultimo_probar(tutor: TutorCore, fake_ctr: _FakeCTR) -> None:
    from tutor_service.services.contexto_ejecucion import (
        construir_ultimo_probar,
        formatear_bloque_probar,
    )

    state = await _reanudar(
        tutor,
        fake_ctr,
        [
            ("edicion_codigo", {"snapshot": "a = 1", "origin": "typed"}),
            ("tests_ejecutados", _probar(2, 1)),
            ("tests_ejecutados", _probar(2, 2)),
        ],
    )
    # Igual que la sesion viva, y gana el ultimo (no se acumulan).
    assert state.last_probar == construir_ultimo_probar(_probar(2, 2), "a = 1")
    bloque = formatear_bloque_probar(state.last_probar, state.current_code)
    assert "2 de 2" in bloque
    assert "edito el codigo despues de Probar" not in bloque


async def test_resume_probar_con_edicion_posterior_avisa(
    tutor: TutorCore, fake_ctr: _FakeCTR
) -> None:
    from tutor_service.services.contexto_ejecucion import formatear_bloque_probar

    state = await _reanudar(
        tutor,
        fake_ctr,
        [
            ("edicion_codigo", {"snapshot": "a = 1", "origin": "typed"}),
            ("tests_ejecutados", _probar(2, 2)),
            ("edicion_codigo", {"snapshot": "a = 2", "origin": "typed"}),
        ],
    )
    assert "edito el codigo despues de Probar" in formatear_bloque_probar(
        state.last_probar, state.current_code
    )


async def test_resume_sin_probar_deja_last_probar_none(
    tutor: TutorCore, fake_ctr: _FakeCTR
) -> None:
    state = await _reanudar(tutor, fake_ctr, [])
    assert state.last_probar is None
