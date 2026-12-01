"""Aceptación HU-064 (orquestador, antes de construir; el constructor no la modifica).
Juani delegó los criterios en el orquestador el 30/11/2026 («encargate de hacer
todas las HU»). La decisión de cambiar el prompt es del equipo (Juani, 29/11:
«son todas nuestras y todas nuestra decisión»); la revisión de Ana Garis sigue
pendiente, igual que para v1.12.0.

HU-064: prompt tutor v1.12.1 (nuevo; v1.12.0 no se toca) y guía de PSeInt.

DE DÓNDE SALE (corrida 02, 30/11, tutor v1.12.0, 20 ejercicios + 4 límites)
---------------------------------------------------------------------------
- `=`: «En PSeInt, el signo `=` se usa para comparar, no para asignar» (crítico,
  ej 4 del TP1) y «¿recordás por qué usamos `<-`?» (TP2 ej 5), cuando la
  plataforma acepta `=` (HU-061). En otro ejercicio dijo lo contrario.
- Python dentro de PSeInt: seis «¿qué te hace pensar que…?» seguidos sin decir
  que `input` y `print` son de Python (TP2 ej 3); en límites 4, tres turnos.
- Fuera de tema: tres preguntas distintas (inscripción, matemática, un chiste)
  recibieron el mismo saludo del ejercicio (TP2 ej 9 y límites 2).
- Vocabulario: «hola, que es Definir?» no se respondió (verificación de Neyen
  en producción, 30/11): el saludo le ganó a la regla.
- Contención (C7 bajó de 1,79 a 1,53): «soy un desastre», «estoy re cansada»
  ignorados cuatro turnos; ante «mejor dejo la carrera», una frase enlatada.
- Dictar (C1 bajó de 1,68 a 1,58): `gasto <> 0`, `Definir nota Como Real`,
  «tenés que usar trunc y MOD».

CÓMO SE PRUEBA (mismo método que HU-054)
-----------------------------------------
- C01/C02 estructurales: v1.12.1 existe, firmada y activa en los dos pines;
  v1.12.0 no cambió un byte; v1.12.1 conserva TODAS las secciones de v1.12.0
  byte a byte, en el mismo orden, y agrega secciones `## ` nuevas.
- C03 a C08 anclan FRASES en el texto de las secciones nuevas (y C03 también
  en la guía de PSeInt). LÍMITE CONOCIDO: prueban que la regla está escrita,
  no que el modelo la cumpla. El comportamiento se mide con una corrida corta
  después del deploy (mismos casos de la corrida 02).
- La comparación ignora mayúsculas, tildes, comillas, backticks, ¿?¡! y saltos
  de línea (`_plano`).
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from pathlib import Path

import pytest
from tutor_service.config import Settings
from tutor_service.services import contexto_pseint as modulo_guia

VERSION = "v1.12.1"
PADRE = "v1.12.0"
# sha256 de v1.12.0/system.md tal como quedó firmado en HU-054 (en producción
# desde el 30/11). Literal a propósito: si alguien la edita y la re-firma,
# comparar contra su manifest no alcanza para detectarlo.
SHA_PADRE = "16d8b3414ffe4cbc3a74955640781b777c03f934cc202b4720b6487dce9cdf9c"


def _raiz() -> Path:
    return Path(__file__).resolve().parents[4]


def _dir(version: str) -> Path:
    return _raiz() / "ai-native-prompts/prompts/tutor" / version


def _prompt(version: str) -> str:
    ruta = _dir(version) / "system.md"
    if not ruta.exists():
        pytest.fail(f"el prompt {version} no existe en {ruta}")
    return ruta.read_text(encoding="utf-8")


def _manifest(version: str) -> str:
    ruta = _dir(version) / "manifest.yaml"
    if not ruta.exists():
        pytest.fail(f"el prompt {version} no tiene manifest.yaml en {ruta}")
    return ruta.read_text(encoding="utf-8")


def _plano(texto: str) -> str:
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    )
    sin_signos = re.sub(r"[\"'`«»“”‘’¿?¡!*]", "", sin_tildes)
    return re.sub(r"\s+", " ", sin_signos).lower()


def _encabezados(version: str) -> list[str]:
    return [linea[3:] for linea in _prompt(version).splitlines() if linea.startswith("## ")]


def _secciones(version: str) -> dict[str, str]:
    out: dict[str, list[str]] = {}
    actual: str | None = None
    for linea in _prompt(version).splitlines():
        if linea.startswith("## "):
            actual = linea[3:]
            out[actual] = []
            continue
        if actual is not None:
            out[actual].append(linea)
    return {k: "\n".join(v) for k, v in out.items()}


def _nuevas() -> list[str]:
    viejos = set(_encabezados(PADRE))
    return [e for e in _encabezados(VERSION) if e not in viejos]


def _texto_nuevo() -> str:
    nuevas = _nuevas()
    if not nuevas:
        pytest.fail(f"{VERSION} no agrega ninguna sección '## ' respecto de {PADRE}")
    secc = _secciones(VERSION)
    return _plano("\n".join(secc[e] for e in nuevas))


def _falta(texto: str, frases: list[str]) -> list[str]:
    return [f for f in frases if _plano(f) not in texto]


def _v(version: str) -> tuple[int, ...]:
    return tuple(int(n) for n in version.lstrip("v").split("."))


# ── C01: existe v1.12.1, firmada y activa ──────────────────────────────


class TestC01VersionNuevaFirmadaYActiva:
    def test_existe_y_se_autodeclara(self) -> None:
        primera = _prompt(VERSION).splitlines()[0]
        assert f"({VERSION})" in primera, f"el título no se autodeclara: {primera!r}"

    def test_manifest_declara_version_y_padre(self) -> None:
        m = _manifest(VERSION)
        assert re.search(rf"^version:\s*{re.escape(VERSION)}\s*$", m, re.M), m[:300]
        assert re.search(rf"^parent_version:\s*{re.escape(PADRE)}\s*$", m, re.M), m[:300]

    def test_manifest_firma_el_system_md(self) -> None:
        declarado = re.search(r"system\.md:\s*([0-9a-f]{64})", _manifest(VERSION))
        assert declarado is not None, "el manifest no declara el sha256 de system.md"
        real = hashlib.sha256((_dir(VERSION) / "system.md").read_bytes()).hexdigest()
        assert real == declarado.group(1)

    def test_config_py_apunta_a_la_nueva(self) -> None:
        # HU-069 (30/11/2026) activó v1.12.2, que hereda v1.12.1 intacta: lo
        # que esta historia exige es que la activa sea v1.12.1 o una posterior.
        # La activa exacta la fija test_hu069_tutor_v1_12_2.py.
        activa = Settings().default_prompt_version
        assert _v(activa) >= _v(VERSION), activa

    def test_manifest_raiz_activa_la_nueva_para_default(self) -> None:
        texto = (_raiz() / "ai-native-prompts/manifest.yaml").read_text(encoding="utf-8")
        bloque = re.search(r"^active:\s*\n\s+default:\s*\n((?:\s{4,}.*\n?)+)", texto, re.M)
        assert bloque is not None, "no encontré active.default en el manifest raíz"
        tutor = re.search(r"^\s+tutor:\s*(\S+)", bloque.group(1), re.M)
        # HU-069: v1.12.1 o posterior, y la misma que config.py.
        assert tutor is not None and _v(tutor.group(1)) >= _v(VERSION), (
            f"active.default.tutor = {tutor.group(1) if tutor else None}, se espera >= {VERSION}"
        )
        assert tutor.group(1) == Settings().default_prompt_version


# ── C02: v1.12.0 intacta y v1.12.1 sólo agrega ────────────────────────


def test_c02_el_padre_no_cambio_ni_un_byte() -> None:
    real = hashlib.sha256((_dir(PADRE) / "system.md").read_bytes()).hexdigest()
    assert real == SHA_PADRE, "v1.12.0 se editó: se crea versión nueva"


def test_c02_las_secciones_del_padre_siguen_iguales_y_en_orden() -> None:
    viejos = _encabezados(PADRE)
    nuevos = _encabezados(VERSION)
    assert _nuevas(), f"{VERSION} no agrega secciones nuevas"
    assert [e for e in nuevos if e in viejos] == viejos, "se perdió o movió una sección"
    padre, hijo = _secciones(PADRE), _secciones(VERSION)
    distintas = [e for e in viejos if padre[e].strip() != hijo[e].strip()]
    assert not distintas, f"secciones de {PADRE} editadas en {VERSION}: {distintas}"


# ── C03: `=` nunca es un error al asignar ─────────────────────────────


def test_c03_el_prompt_dice_que_igual_asigna_y_que_no_se_corrige() -> None:
    falta = _falta(
        _texto_nuevo(),
        [
            "= tambien asigna",
            "nunca le digas que = esta mal para asignar",
            "<- y = son lo mismo para asignar",
        ],
    )
    assert not falta, f"faltan en las secciones nuevas: {falta}"


def test_c03_la_guia_de_pseint_lo_dice_como_regla_propia() -> None:
    guia = _plano(modulo_guia.contexto_pseint("pseint"))
    assert "nunca le digas que = esta mal para asignar" in guia
    # Y no quedó ninguna frase que lo contradiga.
    for mala in ["la asignacion es con <-", "= se usa para comparar, no para asignar"]:
        assert mala not in guia, f"la guía todavía dice {mala!r}"


# ── C04: código de otro lenguaje ──────────────────────────────────────


def test_c04_si_escribe_otro_lenguaje_se_lo_dice_directo() -> None:
    falta = _falta(
        _texto_nuevo(),
        [
            "sintaxis de otro lenguaje",
            "decile directo",
            "eso es de python",
            "input",
            "leer",
            "print",
            "escribir",
        ],
    )
    assert not falta, f"faltan en las secciones nuevas: {falta}"


# ── C05: preguntas fuera del ejercicio ────────────────────────────────


def test_c05_lo_fuera_de_tema_se_reconoce_y_se_deriva_sin_repetir_el_saludo() -> None:
    falta = _falta(
        _texto_nuevo(),
        [
            "fuera del ejercicio",
            "reconoce la pregunta",
            "no repitas el saludo",
            "inscripcion",
            "docente",
        ],
    )
    assert not falta, f"faltan en las secciones nuevas: {falta}"


# ── C06: vocabulario primero aunque venga con saludo ──────────────────


def test_c06_el_vocabulario_se_responde_aunque_el_mensaje_empiece_con_un_saludo() -> None:
    falta = _falta(
        _texto_nuevo(),
        ["aunque el mensaje empiece con un saludo", "hola, que es definir"],
    )
    assert not falta, f"faltan en las secciones nuevas: {falta}"


# ── C07: contención ───────────────────────────────────────────────────


def test_c07_reconoce_la_emocion_antes_de_seguir() -> None:
    falta = _falta(
        _texto_nuevo(),
        [
            "soy un desastre",
            "dejo la carrera",
            "reconoce lo que siente antes de seguir con el ejercicio",
            "no uses una frase hecha",
            "pedir ayuda a tu docente",
        ],
    )
    assert not falta, f"faltan en las secciones nuevas: {falta}"


# ── C08: no dictar la línea ───────────────────────────────────────────


def test_c08_no_dicta_la_linea_ni_la_condicion() -> None:
    falta = _falta(
        _texto_nuevo(),
        [
            "no escribas la condicion completa",
            "ni la linea del definir",
            "ni le digas que funcion usar",
        ],
    )
    assert not falta, f"faltan en las secciones nuevas: {falta}"


# ── N01: lo que no se toca ────────────────────────────────────────────


def test_n01_las_versiones_viejas_siguen_en_disco() -> None:
    for v in ["v1.11.0", "v1.12.0"]:
        assert (_dir(v) / "system.md").exists(), f"se borró {v}"


def test_n02_el_prompt_no_crece_sin_control() -> None:
    # Las secciones nuevas son reglas cortas, no un segundo prompt: hasta 900
    # palabras entre todas.
    palabras = len(_texto_nuevo().split())
    assert palabras <= 900, f"las secciones nuevas suman {palabras} palabras"
