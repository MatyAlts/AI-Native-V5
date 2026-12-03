"""Aceptación HU-074 (orquestador, antes de construir; el constructor no la modifica).
Juani pidió el PR el 01/12/2026 («armate el pr así neyen lo testea y sube a main
y redeploya»). La revisión coautoral de Ana Garis sigue pendiente, igual que
para v1.12.0 a v1.12.2.

HU-074: prompt tutor v1.13.0, el «compacto v2» del laboratorio
(`~/Proyectos/testing-tutor/laboratorio/compacto/prompt-compacto-v2.md`), y la
guía de PSeInt 1.6.0 con las reglas que salen del prompt.

DE DÓNDE SALE
-------------
- Corrida 04 (01/12, v1.12.2 en prod con gpt-4o-mini): cayeron C3, C5 y C8 por
  la muletilla «¿qué te hace pensar…?» y preguntas sin responder.
- Inventario de las 183 reglas de v1.12.3-juani (`compacto/inventario.md`):
  10 contradicciones y 12 duplicados («no dictar» estaba 7 veces); el
  comentario HTML final (1.464 palabras) lo lee el modelo en cada turno.
- Laboratorio con Haiku (Pizza, Semáforo, Sumar hasta el cero, Celsius):
  contesta primero, sin muletilla, sin dictar. LÍMITE: no se probó con
  gpt-4o-mini; se mide con una corrida corta después del deploy.
- Verificado con el intérprete de la plataforma (01/12): en `Segun`, cada
  opción y `De Otro Modo` llevan dos puntos (`De Otro Modo` sin `:` da
  «Falta : después de De Otro Modo»).

CÓMO SE PRUEBA
--------------
Estructura (versión nueva, firmada, activa; las anteriores sin tocar) y frases
ancla comparadas sin tildes, mayúsculas, signos ni saltos de línea. LÍMITE:
prueban que la regla está escrita, no que el modelo la cumpla.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from pathlib import Path

import pytest
from tutor_service.config import Settings
from tutor_service.services import contexto_pseint as guia

VERSION = "v1.13.0"
PADRE = "v1.12.2"
# sha256 de v1.12.2/system.md tal como quedó firmado en HU-069 (en prod desde el
# 01/12). Literal a propósito.
SHA_PADRE = "1894fa2644bb0212479d8098499fb8f5de9f0cbc97b67190fdf0a84f2f1b18b5"


def _raiz() -> Path:
    return Path(__file__).resolve().parents[4]


def _dir(version: str) -> Path:
    return _raiz() / "ai-native-prompts/prompts/tutor" / version


def _prompt() -> str:
    ruta = _dir(VERSION) / "system.md"
    if not ruta.exists():
        pytest.fail(f"el prompt {VERSION} no existe en {ruta}")
    return ruta.read_text(encoding="utf-8")


def _plano(texto: str) -> str:
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    )
    sin_signos = re.sub(r"[\"'`«»“”‘’¿?¡!*]", "", sin_tildes)
    return re.sub(r"\s+", " ", sin_signos).lower()


def _falta(texto: str, frases: list[str]) -> list[str]:
    plano = _plano(texto)
    return [f for f in frases if _plano(f) not in plano]


# ── C01: v1.13.0 existe, firmada y activa ──────────────────────────────


class TestC01VersionNuevaFirmadaYActiva:
    def test_se_autodeclara(self) -> None:
        assert f"({VERSION})" in _prompt().splitlines()[0]

    def test_manifest_version_padre_y_firma(self) -> None:
        ruta = _dir(VERSION) / "manifest.yaml"
        assert ruta.exists(), "falta manifest.yaml de la versión nueva"
        m = ruta.read_text(encoding="utf-8")
        assert re.search(rf"^version:\s*{re.escape(VERSION)}\s*$", m, re.M)
        assert re.search(rf"^parent_version:\s*{re.escape(PADRE)}\s*$", m, re.M)
        declarado = re.search(r"system\.md:\s*([0-9a-f]{64})", m)
        assert declarado is not None
        real = hashlib.sha256((_dir(VERSION) / "system.md").read_bytes()).hexdigest()
        assert real == declarado.group(1)

    def test_config_py_apunta_a_la_nueva(self) -> None:
        assert Settings().default_prompt_version == VERSION

    def test_manifest_raiz_activa_la_nueva(self) -> None:
        texto = (_raiz() / "ai-native-prompts/manifest.yaml").read_text(encoding="utf-8")
        bloque = re.search(r"^active:\s*\n\s+default:\s*\n((?:\s{4,}.*\n?)+)", texto, re.M)
        assert bloque is not None
        tutor = re.search(r"^\s+tutor:\s*(\S+)", bloque.group(1), re.M)
        assert tutor is not None and tutor.group(1) == VERSION


def test_c01_el_padre_no_cambio_ni_un_byte() -> None:
    real = hashlib.sha256((_dir(PADRE) / "system.md").read_bytes()).hexdigest()
    assert real == SHA_PADRE, "v1.12.2 se editó: se crea versión nueva"


# ── C02: corto y ordenado por prioridades ─────────────────────────────


def test_c02_entre_1500_y_3000_palabras() -> None:
    n = len(_prompt().split())
    assert 1500 <= n <= 3000, f"{n} palabras"


def test_c02_prioridades_numeradas_en_orden() -> None:
    texto = _prompt()
    assert "## Prioridades" in texto
    orden = [
        "Si quiere dejar o dice cómo se siente, eso va primero",
        "Si te preguntó algo, la primera oración se lo contesta",
        "No dictes la solución",
        "No afirmes lo que no verificaste",
        "Una sola pregunta por mensaje",
    ]
    plano = _plano(texto)
    pos = [plano.find(_plano(f)) for f in orden]
    assert -1 not in pos, (
        f"faltan prioridades: {[f for f, p in zip(orden, pos, strict=True) if p == -1]}"
    )
    assert pos == sorted(pos), "las prioridades no están en el orden acordado"


# ── C03: lo que la corrida 04 y el laboratorio pidieron ───────────────


def test_c03_reglas_ancla() -> None:
    falta = _falta(
        _prompt(),
        [
            "Una pregunta directa nunca se responde sólo con otra pregunta",
            "Seguir después",
            "Nombrar una herramienta y explicar qué hace no es una pista",
            "Cómo se hace en otro lenguaje",
            "lo básico (variables, asignar, leer, mostrar",
            "no una prueba sobre algo que ya le contestaste",
            "La pista apunta al primer paso que falta en su código",
            "No repitas en turnos seguidos la misma forma de pregunta ni de arranque",
        ],
    )
    assert not falta, f"faltan en el prompt: {falta}"


# ── N01: lo que sale del prompt ───────────────────────────────────────


def test_n01_sin_muletilla_boton_docente_ni_historial() -> None:
    plano = _plano(_prompt())
    for mala in ["que te hace pensar", "pedir ayuda a tu docente"]:
        assert mala not in plano, f"el prompt todavía dice {mala!r}"
    assert "<!--" not in _prompt(), "el prompt trae un comentario HTML (el modelo lo lee)"


def test_n01_sin_reglas_de_pseint() -> None:
    texto = _prompt()
    for palabra in ["PSeInt", "Definir ", "Entonces", "FinAlgoritmo", "Segun"]:
        assert palabra not in texto, f"regla de PSeInt en el prompt: {palabra!r} (va a la guía)"


# ── C04: guía de PSeInt 1.6.0 con lo que sale del prompt ──────────────


def test_c04_guia_sube_a_1_6_0_con_las_reglas_movidas() -> None:
    # HU-086 (03/12) sube la guía a 1.7.0 por Cadena; las reglas de 1.6.0 siguen.
    assert tuple(int(n) for n in guia.CONTEXTO_PSEINT_VERSION.split(".")) >= (1, 6, 0)
    falta = _falta(
        guia.contexto_pseint("pseint"),
        [
            "De Otro Modo:",
            "Falta : después de De Otro Modo",
            "eso es de Python",
            "los dos andan",
        ],
    )
    assert not falta, f"faltan en la guía: {falta}"


def test_n02_otro_lenguaje_sigue_sin_guia() -> None:
    assert guia.contexto_pseint("python") == ""
    assert guia.contexto_pseint(None) == ""
