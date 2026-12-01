"""Aceptación HU-070 (orquestador, antes de construir; el constructor no la modifica).
Juani pidió las historias de la corrida 03 el 30/11/2026 («hacelas mientras no
estoy»).

HU-070: la guía de PSeInt que lee el tutor dice las tres reglas que el tutor
inventó o enseñó mal en la corrida 03 (30/11, tutor v1.12.1).

DE DÓNDE SALE
-------------
- Crítico (TP3 ej 4, Entrada al cine): el tutor enseñó
  «Definir edad, precio Como Entero, Real» y no reconoció el error cuando el
  alumno se lo trajo.
- Alto (TP1 ej 6, Semáforo): «los nombres de variable no pueden tener espacios
  ni tildes», y que van dos puntos después de `Si`, `Mientras` y `Para`.

HECHOS VERIFICADOS con el intérprete de la plataforma (`packages/pseint`,
`correrCli` con `PERFIL_PLATAFORMA`, 30/11):
- `Definir edad, precio Como Entero, Real` → «Línea 2: Sobra algo al final de
  la instrucción: ","» (no compila).
- `Definir edad, precio Como Entero` → anda.
- `Definir cólor Como Caracter` y `Definir año Como Entero` → andan.
- `Si x > 1 Entonces:` → «Sobra algo al final de la instrucción: ":"».

CÓMO SE PRUEBA
--------------
Frases ancla en el texto que devuelve `contexto_pseint("pseint")`, comparadas
sin mayúsculas, tildes, comillas, backticks ni saltos de línea (`_plano`).
LÍMITE: prueba que la regla está escrita, no que el modelo la cumpla.
"""

from __future__ import annotations

import re
import unicodedata

from tutor_service.services import contexto_pseint as modulo


def _plano(texto: str) -> str:
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    )
    sin_signos = re.sub(r"[\"'`«»“”‘’¿?¡!*]", "", sin_tildes)
    return re.sub(r"\s+", " ", sin_signos).lower()


def _guia() -> str:
    return _plano(modulo.contexto_pseint("pseint"))


def _falta(frases: list[str]) -> list[str]:
    guia = _guia()
    return [f for f in frases if _plano(f) not in guia]


# ── C01: versión nueva de la guía ─────────────────────────────────────


def test_c01_la_guia_sube_de_version() -> None:
    # HU-074 (01/12/2026) subió la guía a 1.6.0 sin sacar estas reglas: lo
    # que esta historia exige es 1.5.0 o posterior. La exacta la fija
    # test_hu074_tutor_v1_13_0.py.
    version = tuple(int(n) for n in modulo.CONTEXTO_PSEINT_VERSION.split("."))
    assert version >= (1, 5, 0), modulo.CONTEXTO_PSEINT_VERSION


# ── C02: un solo tipo por Definir ─────────────────────────────────────


def test_c02_cada_definir_lleva_un_solo_tipo() -> None:
    falta = _falta(
        [
            "cada Definir lleva un solo tipo",
            "Definir edad, precio Como Entero, Real",
            "es un error",
            "Definir edad Como Entero",
            "Definir precio Como Real",
            "Definir a, b Como Entero",
        ]
    )
    assert not falta, f"faltan en la guía: {falta}"


# ── C03: tildes y ñ en los nombres ────────────────────────────────────


def test_c03_los_nombres_pueden_llevar_tildes_y_enie() -> None:
    falta = _falta(["los nombres de variable pueden llevar tildes y ñ"])
    assert not falta, f"faltan en la guía: {falta}"


# ── C04: sin dos puntos después de Entonces/Hacer ─────────────────────


def test_c04_no_van_dos_puntos() -> None:
    falta = _falta(
        [
            "no van dos puntos",
            "Si x > 1 Entonces: es un error",
        ]
    )
    assert not falta, f"faltan en la guía: {falta}"


# ── N01: nada que contradiga lo verificado ────────────────────────────


def test_n01_la_guia_no_dice_lo_contrario() -> None:
    guia = _guia()
    for mala in [
        "no pueden tener tildes",
        "no pueden llevar tildes",
        "van dos puntos despues",
        "Como Entero, Real es correcto",
    ]:
        assert _plano(mala) not in guia, f"la guía dice {mala!r}"


# ── N02: otros lenguajes no reciben la guía ───────────────────────────


def test_n02_otro_lenguaje_sigue_sin_guia() -> None:
    assert modulo.contexto_pseint("python") == ""
    assert modulo.contexto_pseint(None) == ""
