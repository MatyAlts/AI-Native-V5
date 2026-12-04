"""HU-095 · Aceptación (classifier-service): con veredicto Reflexiva del juez, el
episodio no queda como «Dependiente (sobreuso) · Intervenir».

Corrida 08 (03/12/2026): el alumno reflexivo recibió del juez Reflexiva 1,0 y
el panel igual le mostró, en «Señales del comportamiento», el subgrupo
«Dependiente (sobreuso)» con la sugerencia «Intervenir - se apoya de mas en el
tutor (overuse)». Pasa porque el juez MTAC (v2/v3) gobierna `appropriation`
pero conserva `features.subgrupo` tal como lo armó el árbol por reglas, y
`GET /classifications/{id}` (`_salida`) lo devuelve crudo. El docente lee dos
cosas que se contradicen: el juez dice que razonó, las reglas dicen intervenir.

La otra mitad de la historia (umbral de la ráfaga a 10 mensajes en 5 minutos)
vive en `apps/tutor-service/tests/hu095/`. Lo que ve el panel, en
`apps/web-teacher/tests/Hu095SobreusoReflexiva.test.tsx`.

DISEÑO PEDIDO (el constructor lo cumple; no modifica este archivo):
- En `classifier_service.routes.classify_ep._salida`, si
  `features.regimen_llm.estado == "ok"` y `features.regimen_llm.regimen ==
  "REFLEXIVA"`, la salida NO trae el subgrupo `dependiente_sobreuso`: o
  `subgrupo` es None, o es otro subgrupo cuyo `label` y `accion_docente` no
  dicen «sobreuso» ni «Intervenir». Es una decisión de LECTURA: la fila
  persistida (`Classification.features`) no se toca (append-only, ADR-010), y
  así también se corrigen las clasificaciones ya guardadas.
- Con cualquier otro veredicto (SUPERFICIAL, PASIVA), sin veredicto, o con un
  veredicto no `ok`, el subgrupo sale como hoy.
- `pasiva_por_sobreuso` y `sin_veredicto` siguen saliendo de `platform_ops`
  como hoy.

Criterios (ver HISTORIAS.md, HU-095):
C04  Con veredicto del juez Reflexiva, `_salida` no devuelve el subgrupo
     «Dependiente (sobreuso)» ni la acción «Intervenir», y no modifica la fila.
N01  Con veredicto Superficial o Delegación pasiva (PASIVA), o sin veredicto
     `ok`, el subgrupo de sobreuso sigue apareciendo igual que hoy; y un
     Reflexiva sobre otro subgrupo no cambia nada.
"""

from __future__ import annotations

import copy
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from classifier_service.models import Classification
from classifier_service.routes.classify_ep import _salida
from classifier_service.services.subgrupo import DEPENDIENTE_SOBREUSO

SUBGRUPO_SOBREUSO = {
    "key": DEPENDIENTE_SOBREUSO.key,
    "label": DEPENDIENTE_SOBREUSO.label,
    "accion_docente": DEPENDIENTE_SOBREUSO.accion_docente,
    "eje": DEPENDIENTE_SOBREUSO.eje,
    "dimensiones": {"autonomia": 0.3, "experimentacion": 0.6, "persistencia": 1.0, "foco": 1.0},
}

SUBGRUPO_REFLEXIVO = {
    "key": "colaborador_reflexivo",
    "label": "Colaborador reflexivo",
    "accion_docente": "Va bien",
    "eje": "reflexiva",
    "dimensiones": {"autonomia": 0.6, "experimentacion": 0.8, "persistencia": 1.0, "foco": 1.0},
}

_APROPIACION = {
    "REFLEXIVA": "apropiacion_reflexiva",
    "SUPERFICIAL": "apropiacion_superficial",
    "PASIVA": "delegacion_pasiva",
}


def _regimen(regimen: str | None, estado: str = "ok") -> dict:
    return {"estado": estado, "regimen": regimen, "juez_version": "v3", "razon": "x"}


def _clasificacion(features: dict, appropriation: str) -> Classification:
    return Classification(
        id=1,
        episode_id=uuid4(),
        tenant_id=uuid4(),
        comision_id=uuid4(),
        classifier_config_hash="c" * 64,
        appropriation=appropriation,
        appropriation_reason="Juez v3 (MTAC) gobierna",
        classified_at=datetime(2026, 12, 3, 12, 0, tzinfo=UTC),
        is_current=True,
        features=features,
    )


def _dice_sobreuso_o_intervenir(subgrupo: dict | None) -> bool:
    if subgrupo is None:
        return False
    texto = f"{subgrupo.get('label', '')} {subgrupo.get('accion_docente', '')}".lower()
    return (
        subgrupo.get("key") == DEPENDIENTE_SOBREUSO.key
        or "sobreuso" in texto
        or "overuse" in texto
        or "intervenir" in texto
    )


# ── C04: Reflexiva del juez no convive con «Dependiente (sobreuso) · Intervenir» ──


def test_c04_reflexiva_no_sale_como_dependiente_sobreuso() -> None:
    c = _clasificacion(
        {"subgrupo": copy.deepcopy(SUBGRUPO_SOBREUSO), "regimen_llm": _regimen("REFLEXIVA")},
        "apropiacion_reflexiva",
    )
    out = _salida(c).model_dump()
    assert out["appropriation"] == "apropiacion_reflexiva"
    assert not _dice_sobreuso_o_intervenir(out["subgrupo"]), out["subgrupo"]


def test_c04_la_fila_persistida_no_se_toca() -> None:
    """Es una decisión de lectura: el subgrupo guardado sigue siendo el que armó
    el árbol (append-only, ADR-010)."""
    features = {"subgrupo": copy.deepcopy(SUBGRUPO_SOBREUSO), "regimen_llm": _regimen("REFLEXIVA")}
    original = copy.deepcopy(features)
    c = _clasificacion(features, "apropiacion_reflexiva")
    _salida(c)
    assert c.features == original


def test_c04_el_resto_de_la_salida_no_cambia() -> None:
    c = _clasificacion(
        {"subgrupo": copy.deepcopy(SUBGRUPO_SOBREUSO), "regimen_llm": _regimen("REFLEXIVA")},
        "apropiacion_reflexiva",
    )
    out = _salida(c).model_dump()
    assert out["pasiva_por_sobreuso"] is False
    assert out["sin_veredicto"] is False
    assert out["regimen_llm"]["regimen"] == "REFLEXIVA"


# ── N01: con otro veredicto la señal sigue ──────────────────────────────


@pytest.mark.parametrize("regimen", ["SUPERFICIAL", "PASIVA"])
def test_n01_superficial_o_pasiva_conservan_la_senal(regimen: str) -> None:
    c = _clasificacion(
        {"subgrupo": copy.deepcopy(SUBGRUPO_SOBREUSO), "regimen_llm": _regimen(regimen)},
        _APROPIACION[regimen],
    )
    out = _salida(c).model_dump()
    assert out["subgrupo"] == SUBGRUPO_SOBREUSO


@pytest.mark.parametrize("estado", ["inconsistente", "abstencion_traza_insuficiente"])
def test_n01_sin_veredicto_ok_la_senal_sigue(estado: str) -> None:
    """Un REFLEXIVA que el juez no sostuvo (estado no `ok`) no es veredicto."""
    c = _clasificacion(
        {
            "subgrupo": copy.deepcopy(SUBGRUPO_SOBREUSO),
            "regimen_llm": _regimen("REFLEXIVA", estado=estado),
            "needs_review": True,
            "needs_review_reason": f"juez_v3_{estado}: x",
        },
        "sin_clasificar",
    )
    out = _salida(c).model_dump()
    assert out["subgrupo"] == SUBGRUPO_SOBREUSO


def test_n01_sin_juez_la_senal_sigue() -> None:
    c = _clasificacion({"subgrupo": copy.deepcopy(SUBGRUPO_SOBREUSO)}, "delegacion_pasiva")
    out = _salida(c).model_dump()
    assert out["subgrupo"] == SUBGRUPO_SOBREUSO
    assert out["pasiva_por_sobreuso"] is True


def test_n01_reflexiva_sobre_otro_subgrupo_no_cambia() -> None:
    c = _clasificacion(
        {"subgrupo": copy.deepcopy(SUBGRUPO_REFLEXIVO), "regimen_llm": _regimen("REFLEXIVA")},
        "apropiacion_reflexiva",
    )
    out = _salida(c).model_dump()
    assert out["subgrupo"] == SUBGRUPO_REFLEXIVO
