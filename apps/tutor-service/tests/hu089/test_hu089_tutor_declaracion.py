"""Aceptación HU-089 (tutor-service): sin la declaración «¿Estás listo para el
TP?» no se abre un episodio de un TP que el alumno no empezó (orquestador,
antes de construir; el constructor no la modifica).

Contexto. HU-085 bloqueaba sólo en el campus. Con la URL directa del TP el
alumno creaba la entrega y abría episodios sin declarar. El lado
evaluation-service (crear la entrega) está en
`apps/evaluation-service/tests/hu089/test_hu089_bloqueo_declaracion.py`; acá va
el otro camino: abrir el episodio de un ejercicio sin tener entrega.

Quién decide. El tutor NO lee la base ni decide nada: le pregunta al
evaluation-service, que es dueño de `entregas` (N01: con entrega propia no hay
nada pendiente) y lee `unidades`/`declaraciones_unidad` en la misma base.
Mismo patrón que `_validate_ejercicio_secuencialidad`, que ya le pega al
evaluation-service con los headers del alumno.

DISEÑO PEDIDO
-------------
- `tutor_service/services/evaluation_client.py::EvaluationClient(base_url,
  timeout=3.0)` con `async declaracion_pendiente(tarea_id, tenant_id,
  student_pseudonym) -> UUID | None`: `GET {base_url}/api/v1/entregas/
  declaracion-pendiente?tarea_practica_id=<tp>` con headers del ALUMNO
  (`X-User-Id`=alumno, `X-Tenant-Id`, `X-User-Email`, `X-User-Roles:
  estudiante`). Responde `{"pendiente": bool, "unidad_id": str | null}`:
  devuelve la unidad si `pendiente`, si no `None`. Ante red caída o un status
  distinto de 200, LEVANTA (el que decide qué hacer es `TutorCore`).
- `TutorCore.__init__(..., evaluation: EvaluationClient | None = None)`; con
  `None` no se chequea nada (como `academic`). `routes/episodes.py::_get_tutor`
  lo cablea con `EvaluationClient(settings.evaluation_service_url)`.
- `TutorCore.open_episode`: al principio (después de validar la TP, antes de
  buscar episodios abiertos, de crear sesión o de publicar al CTR), si
  `evaluation.declaracion_pendiente(...)` devuelve una unidad ->
  `HTTPException(403, detail={"code": "declaracion_pendiente", "unidad_id":
  "<uuid>", "message": MENSAJE})`. Vale con o sin `ejercicio_id`.
- N02, decisión: si el evaluation-service no responde (excepción, 5xx), el
  episodio se abre igual y se loguea un WARNING que dice «declaracion». No se
  traba a un alumno por un servicio caído; el gate fuerte es el de crear la
  entrega, que vive en la misma base que la declaración.

C04  Sin declarar y sin entrega, abrir un episodio de un ejercicio de ese TP ->
     403 `declaracion_pendiente` con la `unidad_id`; no se publica nada al CTR.
C04c El cliente pide al endpoint correcto con la identidad del alumno.
N01  Si el evaluation-service dice que no hay nada pendiente (por ejemplo,
     porque ya tiene entrega), el episodio se abre normal.
N02  Si el evaluation-service no responde, el episodio se abre y queda un
     WARNING en el log.
N03  La pregunta va con el alumno que abre, no con otro (la declaración es por
     alumno).
N05  `_get_tutor()` cablea el cliente (sin esto el chequeo existe y no corre,
     como pasó con el detector de sobreuso en 2026-06-10).
"""

from __future__ import annotations

import importlib
import logging
from collections.abc import AsyncIterator
from typing import Any
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import fakeredis.aioredis
import httpx
import pytest
import respx
from fastapi import HTTPException
from tutor_service.services.academic_client import TareaPracticaResponse
from tutor_service.services.clients import PromptConfig, RetrievalResult
from tutor_service.services.session import SessionManager
from tutor_service.services.tutor_core import TutorCore

TENANT = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
COMISION = UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")
TP = UUID("77777777-7777-7777-7777-777777777777")
UNIDAD = UUID("22222222-2222-2222-2222-222222222222")
ALUMNO = UUID("a1a1a1a1-0000-0000-0000-000000000001")
OTRO = UUID("b2b2b2b2-0000-0000-0000-000000000002")
EVAL = "http://evaluation.test"

MENSAJE = "Antes de empezar, completá «¿Estás listo para el TP?» en la Introducción de la unidad."


def _evaluation_client_cls():
    try:
        mod = importlib.import_module("tutor_service.services.evaluation_client")
    except ModuleNotFoundError:
        pytest.fail("Falta tutor_service.services.evaluation_client (HU-089)")
    cls = getattr(mod, "EvaluationClient", None)
    if cls is None:
        pytest.fail("Falta EvaluationClient en services/evaluation_client.py (HU-089)")
    return cls


# ── Fakes mínimos (mismos que test_open_episode_tarea_practica_validation) ──


class FakeGovernanceClient:
    async def get_prompt(self, name: str, version: str) -> PromptConfig:
        return PromptConfig(name=name, version=version, content="Eres un tutor.", hash="a" * 64)


class FakeContentClient:
    async def retrieve(self, *args: Any, **kwargs: Any) -> RetrievalResult:
        return RetrievalResult(chunks=[], chunks_used_hash="0" * 64, latency_ms=1.0)


class FakeAIGatewayClient:
    async def stream(self, *args: Any, **kwargs: Any) -> AsyncIterator[dict]:
        yield {"type": "chunk", "content": "ok"}


class FakeCTRClient:
    def __init__(self) -> None:
        self.published_events: list[dict] = []
        self.buscados = 0

    async def publish_event(self, event: dict, tenant_id: UUID, caller_id: UUID) -> str:
        self.published_events.append(event)
        return f"msg-{len(self.published_events)}"

    async def find_open_episode(self, **kwargs: Any) -> dict | None:
        self.buscados += 1
        return None


class FakeEvaluation:
    """Responde lo que diga `respuesta`; si es una excepción, la levanta."""

    def __init__(self, respuesta: UUID | None | Exception) -> None:
        self.respuesta = respuesta
        self.llamadas: list[dict[str, Any]] = []

    async def declaracion_pendiente(self, *args: Any, **kwargs: Any) -> UUID | None:
        self.llamadas.append({"args": args, **kwargs})
        if isinstance(self.respuesta, Exception):
            raise self.respuesta
        return self.respuesta


@pytest.fixture
async def redis_client():
    client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    yield client
    await client.aclose()


def _academic() -> AsyncMock:
    """TP publicada, en plazo, de la comisión; el ejercicio es el 1 del TP."""
    academic = AsyncMock()
    academic.get_tarea_practica.return_value = TareaPracticaResponse(
        id=TP,
        tenant_id=TENANT,
        comision_id=COMISION,
        estado="published",
        fecha_inicio=None,
        fecha_fin=None,
    )
    academic.get_ejercicio_by_id.return_value = {"titulo": "Hola", "enunciado_md": "x"}
    academic.resolve_ejercicio_orden_in_tp.return_value = 1
    academic.get_comision.return_value = None
    academic.get_tarea_practica_full.return_value = None
    return academic


def _tutor(redis_client, ctr: FakeCTRClient, evaluation: FakeEvaluation) -> TutorCore:
    try:
        return TutorCore(
            governance=FakeGovernanceClient(),
            content=FakeContentClient(),
            ai_gateway=FakeAIGatewayClient(),
            ctr=ctr,
            sessions=SessionManager(redis_client),
            academic=_academic(),
            evaluation=evaluation,
        )
    except TypeError as e:
        pytest.fail(f"TutorCore no acepta evaluation= (HU-089): {e}")


async def _abrir(tutor: TutorCore, alumno: UUID = ALUMNO) -> UUID:
    return await tutor.open_episode(
        tenant_id=TENANT,
        comision_id=COMISION,
        student_pseudonym=alumno,
        problema_id=TP,
        curso_config_hash="c" * 64,
        classifier_config_hash="b" * 64,
        ejercicio_id=uuid4(),
    )


def _pregunto_por(llamada: dict[str, Any], valor: UUID) -> bool:
    valores = [*llamada["args"], *(v for k, v in llamada.items() if k != "args")]
    return any(str(v) == str(valor) for v in valores)


# ── C04 ────────────────────────────────────────────────────────────────


async def test_c04_sin_declarar_y_sin_entrega_no_abre_el_episodio(redis_client) -> None:
    ctr = FakeCTRClient()
    evaluation = FakeEvaluation(UNIDAD)
    tutor = _tutor(redis_client, ctr, evaluation)
    try:
        ep = await _abrir(tutor)
    except HTTPException as exc:
        assert exc.status_code == 403
        assert isinstance(exc.detail, dict), exc.detail
        assert exc.detail.get("code") == "declaracion_pendiente"
        assert exc.detail.get("unidad_id") == str(UNIDAD)
        assert exc.detail.get("message") == MENSAJE
        assert ctr.published_events == [], "se publicó al CTR antes de rechazar"
        assert ctr.buscados == 0, "el chequeo tiene que ir antes de buscar episodios abiertos"
        return
    pytest.fail(f"Se abrió el episodio {ep} sin declarar")


# ── N01 / N03 ──────────────────────────────────────────────────────────


async def test_n01_sin_nada_pendiente_el_episodio_se_abre(redis_client) -> None:
    ctr = FakeCTRClient()
    evaluation = FakeEvaluation(None)
    tutor = _tutor(redis_client, ctr, evaluation)
    ep = await _abrir(tutor)
    assert isinstance(ep, UUID)
    assert len(evaluation.llamadas) == 1, "open_episode no consultó la declaración"
    assert any(e.get("event_type") == "episodio_abierto" for e in ctr.published_events)


async def test_n03_se_pregunta_por_el_alumno_que_abre_y_por_el_tp(redis_client) -> None:
    ctr = FakeCTRClient()
    evaluation = FakeEvaluation(None)
    tutor = _tutor(redis_client, ctr, evaluation)
    await _abrir(tutor, alumno=OTRO)
    assert len(evaluation.llamadas) == 1
    llamada = evaluation.llamadas[0]
    assert _pregunto_por(llamada, OTRO), f"no preguntó por el alumno que abre: {llamada}"
    assert not _pregunto_por(llamada, ALUMNO)
    assert _pregunto_por(llamada, TP), f"no preguntó por el TP: {llamada}"


# ── N02 ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "falla",
    [
        httpx.ConnectError("evaluation caído"),
        httpx.HTTPStatusError(
            "500",
            request=httpx.Request("GET", EVAL),
            response=httpx.Response(500),
        ),
    ],
)
async def test_n02_si_evaluation_no_responde_se_abre_y_se_loguea(
    redis_client, caplog, falla
) -> None:
    ctr = FakeCTRClient()
    evaluation = FakeEvaluation(falla)
    tutor = _tutor(redis_client, ctr, evaluation)
    with caplog.at_level(logging.WARNING):
        ep = await _abrir(tutor)
    assert isinstance(ep, UUID)
    assert len(evaluation.llamadas) == 1, "open_episode no consultó la declaración"
    avisos = [
        r
        for r in caplog.records
        if r.levelno >= logging.WARNING and "declaracion" in r.getMessage().lower()
    ]
    assert avisos, "no quedó un WARNING que mencione la declaracion"


# ── C04c: el cliente HTTP ──────────────────────────────────────────────


@respx.mock
async def test_c04c_el_cliente_pregunta_con_la_identidad_del_alumno() -> None:
    cls = _evaluation_client_cls()
    ruta = respx.get(f"{EVAL}/api/v1/entregas/declaracion-pendiente").mock(
        return_value=httpx.Response(200, json={"pendiente": True, "unidad_id": str(UNIDAD)})
    )
    res = await cls(EVAL).declaracion_pendiente(
        tarea_id=TP, tenant_id=TENANT, student_pseudonym=ALUMNO
    )
    assert res is not None and UUID(str(res)) == UNIDAD
    assert ruta.call_count == 1
    pedido = ruta.calls[0].request
    assert pedido.url.params.get("tarea_practica_id") == str(TP)
    assert pedido.headers.get("x-user-id") == str(ALUMNO)
    assert pedido.headers.get("x-tenant-id") == str(TENANT)
    assert "estudiante" in (pedido.headers.get("x-user-roles") or "")


@respx.mock
async def test_c04c_sin_pendiente_el_cliente_devuelve_none() -> None:
    cls = _evaluation_client_cls()
    respx.get(f"{EVAL}/api/v1/entregas/declaracion-pendiente").mock(
        return_value=httpx.Response(200, json={"pendiente": False, "unidad_id": None})
    )
    res = await cls(EVAL).declaracion_pendiente(
        tarea_id=TP, tenant_id=TENANT, student_pseudonym=ALUMNO
    )
    assert res is None


@respx.mock
async def test_n02_el_cliente_levanta_ante_un_500() -> None:
    cls = _evaluation_client_cls()
    respx.get(f"{EVAL}/api/v1/entregas/declaracion-pendiente").mock(
        return_value=httpx.Response(500, text="boom")
    )
    with pytest.raises(Exception):
        await cls(EVAL).declaracion_pendiente(
            tarea_id=TP, tenant_id=TENANT, student_pseudonym=ALUMNO
        )


# ── N05: cableado ──────────────────────────────────────────────────────


def test_n05_get_tutor_cablea_el_cliente_de_evaluation() -> None:
    cls = _evaluation_client_cls()
    from tutor_service.config import settings
    from tutor_service.routes import episodes

    previo = episodes._tutor
    episodes._tutor = None
    try:
        tutor = episodes._get_tutor()
        evaluation = getattr(tutor, "evaluation", None)
        assert isinstance(evaluation, cls), f"_get_tutor no cablea EvaluationClient: {evaluation}"
        assert evaluation.base_url == settings.evaluation_service_url.rstrip("/")
    finally:
        episodes._tutor = previo
