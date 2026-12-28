"""ANV5-CTR-006: un texto con NUL no llega al CTR.

Postgres rechaza U+0000 en JSONB: el evento fallaba al persistirse, agotaba los
reintentos del worker y terminaba en la DLQ, dejando un hueco en la cadena.

  - Texto libre del alumno (mensaje, nota, reflexion): 422.
  - Codigo y salida de programas: no se rechaza (se perderia cada snapshot);
    el caracter se quita en `CTRClient.publish_event`, por donde sale todo
    evento.
  - El `seq` de un evento emitido sin sesion (reanudar, reflexion) sale de
    `proximo_seq` del CTR, que no reusa los `seq` de eventos descartados.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID, uuid4

import fakeredis.aioredis
import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from pydantic import ValidationError
from tutor_service.routes import episodes as ruta
from tutor_service.services.clients import CTRClient
from tutor_service.services.session import SessionManager
from tutor_service.services.texto_seguro import limpiar_para_ctr, rechazar_nul
from tutor_service.services.tutor_core import TutorCore, _proximo_seq

CTR = "http://ctr:8007"
_ALUMNO = UUID("aaaaaaaa-0000-0000-0000-00000000000a")


# ── Texto libre: se rechaza ──────────────────────────────────────────


def test_rechazar_nul_deja_pasar_texto_normal() -> None:
    assert rechazar_nul("año\n\tñandú 🙂") == "año\n\tñandú 🙂"


def test_rechazar_nul_falla_con_nul() -> None:
    with pytest.raises(ValueError, match="nulo"):
        rechazar_nul("hola\x00mundo")


@pytest.mark.parametrize(
    ("modelo", "datos"),
    [
        (ruta.MessageRequest, {"content": "no entiendo\x00 el ciclo"}),
        (ruta.AnotacionCreadaRequest, {"contenido": "mi nota\x00"}),
        (
            ruta.ReflectionRequest,
            {
                "que_aprendiste": "recursion\x00",
                "dificultad_encontrada": "",
                "que_haria_distinto": "",
                "tiempo_completado_ms": 10,
            },
        ),
        (
            ruta.ReflectionRequest,
            {
                "que_aprendiste": "",
                "dificultad_encontrada": "",
                "que_haria_distinto": "\x00",
                "tiempo_completado_ms": 10,
            },
        ),
    ],
)
def test_los_textos_libres_del_alumno_rechazan_nul(modelo: Any, datos: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        modelo(**datos)


def test_los_textos_libres_sin_nul_siguen_pasando() -> None:
    assert ruta.MessageRequest(content="hola").content == "hola"
    assert ruta.AnotacionCreadaRequest(contenido="nota").contenido == "nota"


def test_el_endpoint_de_mensajes_responde_422_y_no_llega_al_tutor(monkeypatch) -> None:
    from tutor_service import main

    def _no_deberia_llamarse() -> None:
        raise AssertionError("un mensaje con NUL no puede llegar al tutor")

    monkeypatch.setattr(ruta, "_get_tutor", _no_deberia_llamarse)
    respuesta = TestClient(main.app).post(
        f"/api/v1/episodes/{uuid4()}/message",
        json={"content": "hola\x00"},
        headers={
            "X-User-Id": str(uuid4()),
            "X-Tenant-Id": str(uuid4()),
            "X-User-Email": "alumno@utn.edu.ar",
            "X-User-Roles": "estudiante",
        },
    )
    assert respuesta.status_code == 422


# ── Codigo y salidas: se limpia al publicar ──────────────────────────


def test_el_codigo_con_nul_no_se_rechaza_en_la_entrada() -> None:
    """Rechazarlo perderia el evento, y cada snapshot siguiente traeria el mismo NUL."""
    req = ruta.CodigoEjecutadoRequest(code="print(chr(0))", stdout="\x00\n", duration_ms=1)
    assert req.stdout == "\x00\n"


def test_limpiar_para_ctr_quita_nul_en_todos_los_niveles() -> None:
    evento = {
        "seq": 3,
        "event_type": "codigo_ejecutado",
        "payload": {
            "code": "print(chr(0))",
            "stdout": "a\x00b\n",
            "cla\x00ve": ["x\x00", {"y": "\x00"}],
            "duration_ms": 12,
            "ok": True,
            "nada": None,
        },
    }
    limpio = limpiar_para_ctr(evento)
    assert "\x00" not in json.dumps(limpio, ensure_ascii=False)
    assert limpio["payload"]["stdout"] == "ab\n"
    assert limpio["payload"]["clave"] == ["x", {"y": ""}]
    assert limpio["payload"]["duration_ms"] == 12
    assert limpio["payload"]["ok"] is True
    assert limpio["seq"] == 3


def test_limpiar_para_ctr_reemplaza_sustitutos_sueltos() -> None:
    """Un sustituto suelto no se puede codificar en UTF-8: el hash del CTR fallaria."""
    limpio = limpiar_para_ctr({"payload": {"content": "a\ud800b"}})
    assert limpio["payload"]["content"] == "a\ufffdb"
    limpio["payload"]["content"].encode("utf-8")


def test_limpiar_para_ctr_no_cambia_un_evento_sano() -> None:
    evento = {"seq": 1, "payload": {"content": "año 🙂 \n\t", "lista": [1, 2.5, None]}}
    assert limpiar_para_ctr(evento) == evento


@pytest.mark.asyncio
@respx.mock
async def test_publish_event_manda_el_evento_sin_nul() -> None:
    ruta_ctr = respx.post(f"{CTR}/api/v1/events").mock(
        return_value=httpx.Response(202, json={"message_id": "1-0"})
    )
    await CTRClient(CTR).publish_event(
        event={
            "seq": 2,
            "event_type": "edicion_codigo",
            "payload": {"snapshot": "x = 1\x00\n", "origin": "pasted"},
        },
        tenant_id=uuid4(),
        caller_id=uuid4(),
    )
    enviado = json.loads(ruta_ctr.calls.last.request.content)
    assert enviado["payload"]["snapshot"] == "x = 1\n"
    assert enviado["payload"]["origin"] == "pasted"
    assert enviado["seq"] == 2


# ── El seq sin sesion sale de `proximo_seq` ──────────────────────────


def test_proximo_seq_usa_el_campo_del_ctr_y_cae_a_events_count() -> None:
    assert _proximo_seq({"events_count": 7, "proximo_seq": 9}) == 9
    assert _proximo_seq({"events_count": 7}) == 7
    assert _proximo_seq({"events_count": 7, "proximo_seq": None}) == 7


class _CTRFalso:
    def __init__(self, episodio: dict[str, Any]) -> None:
        self.episodio = episodio
        self.publicados: list[dict[str, Any]] = []

    async def publish_event(self, event: dict, tenant_id: UUID, caller_id: UUID) -> str:
        self.publicados.append(event)
        return "1-0"

    async def get_episode(self, episode_id: UUID, tenant_id: UUID, caller_id: UUID) -> dict:
        return self.episodio


async def test_la_reflexion_no_reusa_el_seq_de_un_evento_descartado() -> None:
    """Con un hueco, `events_count` es un `seq` ya consumido: el evento iria a la DLQ."""
    tenant_id, episode_id = uuid4(), uuid4()
    ctr = _CTRFalso(
        {
            "id": str(episode_id),
            "tenant_id": str(tenant_id),
            "student_pseudonym": str(_ALUMNO),
            "estado": "closed",
            "events_count": 7,
            "seq_perdidos": 2,
            "proximo_seq": 9,
            "prompt_system_hash": "a" * 64,
            "classifier_config_hash": "b" * 64,
            "curso_config_hash": "c" * 64,
            "events": [],
        }
    )
    redis_client = fakeredis.aioredis.FakeRedis(decode_responses=True)
    tutor = TutorCore(
        governance=None,  # type: ignore[arg-type]
        content=None,  # type: ignore[arg-type]
        ai_gateway=None,  # type: ignore[arg-type]
        ctr=ctr,  # type: ignore[arg-type]
        sessions=SessionManager(redis_client),
    )

    seq = await tutor.record_reflexion_completada(
        episode_id=episode_id,
        tenant_id=tenant_id,
        user_id=_ALUMNO,
        que_aprendiste="a",
        dificultad_encontrada="b",
        que_haria_distinto="c",
        prompt_version="reflection/v1.0.0",
        tiempo_completado_ms=1,
    )
    await redis_client.aclose()

    assert seq == 9
    assert ctr.publicados[0]["seq"] == 9
