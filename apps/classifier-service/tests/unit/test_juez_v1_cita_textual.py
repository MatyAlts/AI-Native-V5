"""Cita textual en el juez v1 (ANV5-AI-007).

Antes, a una REFLEXIVA del juez v1 le alcanzaba con una evidencia no vacía: el
modelo podía citar una frase que el alumno nunca escribió y el veredicto
gobernaba la etiqueta oficial. Ahora la evidencia de V, E y J que sostiene una
REFLEXIVA tiene que aparecer textual en lo que escribió el alumno, con el
mismo verificador que usan los jueces v2 y v3.

No cambia el prompt de v1 ni su `PROMPT_VERSION` (huella fijada acá abajo).
"""

from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from classifier_service.config import settings
from classifier_service.routes.classify_ep import _aplicar_juez_eje_fino
from classifier_service.services import regimen_llm
from classifier_service.services.clients import AIGatewayClient
from classifier_service.services.regimen_llm import (
    PROMPT_VERSION,
    RESPONSE_JSON_SCHEMA,
    VERIFICADOR_CITAS_VERSION,
    clasificar_regimen_llm,
    construir_mensajes,
    normalizar_regimen_llm_persistido,
)

TENANT = uuid4()

MENSAJE_1 = "tengo que usar 'a', ya que 'w' volveria a escribir de 0 el archivo"
MENSAJE_2 = "probe con dos productos y el segundo queda al final"
NOTA = "uso append porque necesito conservar lo anterior"
TUTOR = "el modo 'a' agrega al final sin borrar lo anterior"

EVENTOS: list[dict[str, Any]] = [
    {"seq": 1, "event_type": "prompt_enviado", "payload": {"content": MENSAJE_1}},
    {"seq": 2, "event_type": "tutor_respondio", "payload": {"content": TUTOR}},
    {"seq": 3, "event_type": "prompt_enviado", "payload": {"content": MENSAJE_2}},
    {"seq": 4, "event_type": "anotacion_creada", "payload": {"content": NOTA}},
    {"seq": 5, "event_type": "edicion_codigo", "payload": {"snapshot": "f = open('p.txt', 'r')"}},
    {"seq": 6, "event_type": "edicion_codigo", "payload": {"snapshot": "f = open('p.txt', 'a')"}},
]


def _salida(
    *,
    v: str = MENSAJE_1,
    e: str = MENSAJE_2,
    j: str = NOTA,
    a: str = "razona los modos sin que se lo pidan",
    regimen: str = "REFLEXIVA",
    presentes: tuple[str, str, str, str] = ("presente", "presente", "presente", "presente"),
    confianza: float = 0.95,
) -> dict[str, Any]:
    return {
        "verbalizacion": {"presente": presentes[0], "evidencia": v},
        "verificacion": {"presente": presentes[1], "evidencia": e},
        "justificacion": {"presente": presentes[2], "evidencia": j},
        "autonomia": {"presente": presentes[3], "evidencia": a},
        "regimen": regimen,
        "confianza": confianza,
        "justificacion_global": "prueba",
    }


def _complete(salida: dict[str, Any]) -> Any:
    async def _fn(**_kwargs: Any) -> Any:
        return SimpleNamespace(content=json.dumps(salida, ensure_ascii=False), output_tokens=50)

    return _fn


async def _juzgar(salida: dict[str, Any], eventos: list[dict[str, Any]] | None = None) -> Any:
    return await clasificar_regimen_llm(
        events=EVENTOS if eventos is None else eventos,
        enunciado="x",
        episode_id="e1",
        complete=_complete(salida),
        model="modelo-de-prueba",
        tenant_id=TENANT,
    )


# ── La cita inventada no gobierna ────────────────────────────────────────────


async def test_reflexiva_con_citas_textuales_del_alumno_sigue_siendo_ok() -> None:
    r = await _juzgar(_salida())
    assert r.estado == "ok" and r.regimen == "REFLEXIVA"


@pytest.mark.parametrize("dimension", ["v", "e", "j"])
async def test_reflexiva_con_cita_inventada_no_se_acepta(dimension: str) -> None:
    inventada = "primero pienso el algoritmo y despues verifico cada caso borde"
    r = await _juzgar(_salida(**{dimension: inventada}))
    assert r.estado == "salida_invalida"
    assert r.regimen is None
    assert "no aparece textual" in r.razon and inventada in r.razon
    # El veredicto crudo se conserva para auditar.
    assert r.raw is not None and r.raw.regimen == "REFLEXIVA"


async def test_una_cita_del_tutor_no_vale() -> None:
    r = await _juzgar(_salida(j=TUTOR))
    assert r.estado == "salida_invalida" and r.regimen is None


async def test_una_parafrasis_no_vale() -> None:
    r = await _juzgar(_salida(v="hay que usar el modo a porque w reescribe el archivo"))
    assert r.estado == "salida_invalida"


async def test_cita_de_codigo_que_ya_no_esta_en_el_ultimo_snapshot_no_vale() -> None:
    """El juez v1 solo lee el último snapshot: lo demás no pudo citarlo."""
    r = await _juzgar(_salida(e="f = open('p.txt', 'r')"))
    assert r.estado == "salida_invalida"
    r = await _juzgar(_salida(e="f = open('p.txt', 'a')"))
    assert r.estado == "ok"


async def test_tolera_mayusculas_espacios_comillas_y_recortes() -> None:
    r = await _juzgar(
        _salida(
            v="\"Tengo que usar 'a' ...   volveria a escribir de 0\"",
            e="  PROBE con dos productos ",
            j="«uso append porque necesito conservar lo anterior»",
        )
    )
    assert r.estado == "ok" and r.regimen == "REFLEXIVA"


async def test_la_cita_inventada_gana_sobre_la_baja_confianza() -> None:
    """El motivo que queda es el más grave: evidencia que no existe."""
    r = await _juzgar(_salida(v="frase que nadie escribio", confianza=0.2))
    assert r.estado == "salida_invalida"


# ── Límites declarados de v1 ─────────────────────────────────────────────────


async def test_autonomia_descriptiva_no_invalida() -> None:
    """Los ejemplos del prompt v1 describen la conducta en autonomía, no la citan."""
    r = await _juzgar(_salida(a="cuestiona la propuesta del tutor por iniciativa propia"))
    assert r.estado == "ok"


async def test_superficial_no_se_descarta_por_su_evidencia() -> None:
    """Descartar una SUPERFICIAL la devolvería al proxy, que puede decir reflexiva."""
    r = await _juzgar(
        _salida(
            v="",
            e="",
            j="",
            a="pidió 'como lo arreglo' en vez de razonar el error",
            regimen="SUPERFICIAL",
            presentes=("ausente", "ausente", "ausente", "ausente"),
        )
    )
    assert r.estado == "ok" and r.regimen == "SUPERFICIAL"


async def test_dimension_no_presente_no_se_verifica() -> None:
    """Solo cuenta la evidencia de las dimensiones que sostienen la REFLEXIVA."""
    r = await _juzgar(
        _salida(
            j="texto que no esta en la traza",
            presentes=("presente", "presente", "ausente", "presente"),
        )
    )
    assert r.estado == "ok" and r.regimen == "REFLEXIVA"


# ── En el pipeline: conserva el proxy y va a revisión ────────────────────────


class _Resultado:
    def __init__(self, features: dict[str, Any]) -> None:
        self.features = features
        self.appropriation = "apropiacion_superficial"
        self.reason = "proxy conductual (subgrupo)"


@pytest.fixture
def juez_v1(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(settings, "eje_fino_llm_enabled", True)
    monkeypatch.setattr(settings, "eje_fino_juez_version", "v1")

    def _instalar(salida: dict[str, Any]) -> None:
        async def _fake(self: Any, **_kwargs: Any) -> Any:
            return SimpleNamespace(content=json.dumps(salida, ensure_ascii=False), output_tokens=50)

        monkeypatch.setattr(AIGatewayClient, "complete", _fake)

    return _instalar


async def test_v1_con_cita_inventada_no_gobierna_la_etiqueta(juez_v1: Any) -> None:
    juez_v1(_salida(v="analizo el problema paso a paso antes de escribir codigo"))
    result = _Resultado({"subgrupo": {"key": "colaborador_funcional"}})
    await _aplicar_juez_eje_fino(result, EVENTOS, uuid4(), {}, uuid4())

    # La etiqueta del proxy conductual queda como estaba y el episodio va a revisión.
    assert result.appropriation == "apropiacion_superficial"
    assert result.reason == "proxy conductual (subgrupo)"
    assert result.features["needs_review"] is True
    assert result.features["needs_review_reason"].startswith("juez_eje_fino_salida_invalida: ")
    rl = result.features["regimen_llm"]
    assert rl["estado"] == "salida_invalida" and rl["regimen"] is None
    assert rl["verificador_citas_version"] == VERIFICADOR_CITAS_VERSION


async def test_v1_con_citas_textuales_gobierna_como_antes(juez_v1: Any) -> None:
    juez_v1(_salida())
    result = _Resultado({"subgrupo": {"key": "colaborador_funcional"}})
    await _aplicar_juez_eje_fino(result, EVENTOS, uuid4(), {}, uuid4())

    assert result.appropriation == "apropiacion_reflexiva"
    assert "needs_review" not in result.features
    assert result.features["regimen_llm"]["estado"] == "ok"


# ── Lo que no cambia ─────────────────────────────────────────────────────────


def test_el_prompt_de_v1_y_su_version_no_cambian() -> None:
    """Huella de lo que recibe el modelo, calculada sobre `main` antes del cambio."""
    assert PROMPT_VERSION == "eje_fino_v1.2.0"
    ctx = {
        "transcript": "ALUMNO: hola",
        "codigo_y_notas": "(sin código ni anotaciones)",
        "n_exec": 1,
        "n_prompts": 1,
    }
    blob = json.dumps(
        {
            "prompt_version": PROMPT_VERSION,
            "mensajes": construir_mensajes(ctx, "enunciado", "ep-1"),
            "schema": RESPONSE_JSON_SCHEMA,
        },
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    assert (
        hashlib.sha256(blob.encode()).hexdigest()
        == "c31e9691d5eda0b02bc22e7313edc62c959b879719a97f3fedd04723bdac9f24"
    )


def test_un_veredicto_viejo_se_lee_sin_version_de_verificador() -> None:
    """Persistido antes del cambio: queda «sin dato», no la versión actual."""
    viejo = {
        "estado": "ok",
        "regimen": "REFLEXIVA",
        "confianza": 0.9,
        "raw": _salida(v="x", e="x", j="x"),
        "razon": "Clasificación consistente con la regla y confianza suficiente.",
        "model_used": "modelo-de-prueba",
        "prompt_version": PROMPT_VERSION,
    }
    leido = normalizar_regimen_llm_persistido(viejo)
    assert leido is not None
    assert leido["estado"] == "ok" and leido["verificador_citas_version"] is None


def test_un_veredicto_nuevo_con_salida_invalida_se_lee() -> None:
    nuevo = {
        "estado": "salida_invalida",
        "regimen": None,
        "confianza": 0.9,
        "raw": _salida(),
        "razon": "x",
        "model_used": "m",
        "prompt_version": PROMPT_VERSION,
        "verificador_citas_version": VERIFICADOR_CITAS_VERSION,
    }
    assert normalizar_regimen_llm_persistido(nuevo) == {
        **nuevo,
        "raw": regimen_llm.RegimenLLMRaw.model_validate(nuevo["raw"]).model_dump(mode="json"),
    }
