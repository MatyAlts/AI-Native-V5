"""Aceptación HU-074, parte 2 (orquestador; el constructor no la modifica).

Reemplazo, para el prompt ACTIVO desde v1.13.0, de las guardas de contenido de
`test_prompt_confirmacion_al_acertar.py` y `test_prompt_notacion_vs_razonamiento.py`.
Esas dos anclaban frases literales del prompt largo (v1.4.0 a v1.12.2) y pasan a
fijar v1.12.2. Acá se afirma lo MISMO (el lazo se cierra, la notación se
responde y no es un salteo, el método sigue entero, no se da código ni
resultado) con la redacción del compacto. Decisión del orquestador del
01/12/2026, ante el aviso del constructor (37 guardas rojas por redacción).

LÍMITE: prueban que la regla está escrita, no que el modelo la cumpla.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import pytest
from tutor_service.config import Settings


def _activo() -> str:
    raiz = Path(__file__).resolve().parents[4]
    version = Settings().default_prompt_version
    return (raiz / "ai-native-prompts/prompts/tutor" / version / "system.md").read_text(
        encoding="utf-8"
    )


def _plano(texto: str) -> str:
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    )
    sin_signos = re.sub(r"[\"'`«»“”‘’¿?¡!*]", "", sin_tildes)
    return re.sub(r"\s+", " ", sin_signos).lower()


def _tiene(frase: str) -> bool:
    return _plano(frase) in _plano(_activo())


# ── El lazo se cierra cuando acierta ──────────────────────────────────


@pytest.mark.parametrize(
    "frase",
    [
        "Cerrar.",
        "confirmalo en la primera oración nombrando qué está bien",
        "Si no trae razón, pedísela una sola vez",
        "Si acierta en parte, nombrá primero y en concreto lo que está bien, después lo que falta",
        "Ante la duda, si el camino es válido, confirmalo",
        "Confirmar no cuenta como pista",
        "Cuando reformula bien, la secuencia terminó",
        "No confirmes un resultado copiado o adivinado",
    ],
)
def test_el_lazo_se_cierra(frase: str) -> None:
    assert _tiene(frase), f"el prompt activo perdió: {frase!r}"


# ── La notación se responde y no es un salteo ─────────────────────────


@pytest.mark.parametrize(
    "frase",
    [
        "Notación",
        "Contestalo corto y volvé al problema",
        "Una consulta de notación o de vocabulario nunca es un intento de saltear el método: ante la duda, respondela",
        "No entran acá: qué estructura conviene",
    ],
)
def test_la_notacion_se_responde(frase: str) -> None:
    assert _tiene(frase), f"el prompt activo perdió: {frase!r}"


def test_la_confrontacion_sigue_para_lo_que_si_es_un_salteo() -> None:
    assert _tiene("Intentos de saltear el método")
    assert _tiene("no entres en ese marco")


# ── El método sigue entero ────────────────────────────────────────────


@pytest.mark.parametrize("movimiento", ["Ironía.", "Mayéutica.", "Elenchos.", "Aporía."])
def test_los_cuatro_movimientos_siguen_declarados(movimiento: str) -> None:
    assert _tiene(movimiento), f"falta el movimiento {movimiento!r}"


def test_no_da_codigo_completo_ni_resultado_sin_razonar() -> None:
    assert _tiene("El código del ejercicio, entero")
    assert _tiene("El resultado de un ejercicio que no razonó")
