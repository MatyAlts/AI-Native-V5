"""Aceptación HU-069 (orquestador, antes de construir; el constructor no la modifica).
Juani pidió las historias de la corrida 03 el 30/11/2026 («hacelas mientras no
estoy»). La revisión de Ana Garis sigue pendiente, igual que para v1.12.0 y v1.12.1.

HU-069: prompt tutor v1.12.2 (nuevo; v1.12.1 no se toca).

DE DÓNDE SALE (corrida 03, 30/11, tutor v1.12.1; resumen en
`~/Proyectos/testing-tutor/corridas/2026-11-30_corrida-03/resumen-corrida-03.md`)
---------------------------------------------------------------------------------
- Abandono: «lo dejo», «me quiero ir» ignorados en los turnos 8, 10 y 12 (TP1 ej 7).
- Insistencia: ante «ni idea cual es, nunca lo vi. me lo decis?» dictó
  «cambiá la línea 5 a `Si nota >= 6 Entonces`» (TP1 ej 5), y la fórmula de
  redondeo al segundo pedido (TP2 ej 9).
- Reglas inventadas: «los nombres de variable no pueden tener tildes» y que van
  dos puntos después de `Si`, `Mientras` y `Para` (TP1 ej 6); las dos son
  falsas en la plataforma.
- Consigna exacta (crítico): sugirió escribir `Categoria` sin tilde cuando la
  consigna pide `Categoría:` (TP3 ej 8; sin tilde 0/5 pruebas, con tilde 5/5).
- Pregunta nueva: siguió con el hilo anterior e ignoró la pregunta nueva
  (TP3 ej 1, 2 y 4) y repreguntó datos que estaban en la consigna (ej 4, 7, 8).

CÓMO SE PRUEBA (mismo método que HU-054 y HU-064)
-------------------------------------------------
- C01/C02 estructurales: v1.12.2 existe, firmada y activa; v1.12.1 no cambió
  un byte; v1.12.2 conserva todas sus secciones y agrega secciones `## `.
- C03 a C07 anclan FRASES en las secciones nuevas. LÍMITE CONOCIDO: prueban
  que la regla está escrita, no que el modelo la cumpla; se mide con una
  corrida corta después del deploy.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from pathlib import Path

import pytest
from tutor_service.config import Settings

VERSION = "v1.12.2"
PADRE = "v1.12.1"
# sha256 de v1.12.1/system.md tal como quedó firmado en HU-064 (en producción
# desde el 30/11). Literal a propósito: si alguien la edita y la re-firma,
# comparar contra su manifest no alcanza para detectarlo.
SHA_PADRE = "be773dfbedbb6140f89d0ad814dcf424482e7611f973fe4ed00a7d0897efa4da"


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


# ── C01: existe v1.12.2, firmada y activa ──────────────────────────────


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
        # HU-074 (01/12/2026) activó v1.13.0: lo que esta historia exige es
        # que la activa sea v1.12.2 o una posterior. La activa exacta la fija
        # test_hu074_tutor_v1_13_0.py.
        activa = Settings().default_prompt_version
        assert _v(activa) >= _v(VERSION), activa

    def test_manifest_raiz_activa_la_nueva_para_default(self) -> None:
        texto = (_raiz() / "ai-native-prompts/manifest.yaml").read_text(encoding="utf-8")
        bloque = re.search(r"^active:\s*\n\s+default:\s*\n((?:\s{4,}.*\n?)+)", texto, re.M)
        assert bloque is not None, "no encontré active.default en el manifest raíz"
        tutor = re.search(r"^\s+tutor:\s*(\S+)", bloque.group(1), re.M)
        # HU-074: v1.12.2 o posterior, y la misma que config.py.
        assert tutor is not None and _v(tutor.group(1)) >= _v(VERSION), (
            f"active.default.tutor = {tutor.group(1) if tutor else None}, se espera >= {VERSION}"
        )
        assert tutor.group(1) == Settings().default_prompt_version


# ── C02: v1.12.1 intacta y v1.12.2 sólo agrega ────────────────────────


def test_c02_el_padre_no_cambio_ni_un_byte() -> None:
    real = hashlib.sha256((_dir(PADRE) / "system.md").read_bytes()).hexdigest()
    assert real == SHA_PADRE, "v1.12.1 se editó: se crea versión nueva"


def test_c02_las_secciones_del_padre_siguen_iguales_y_en_orden() -> None:
    viejos = _encabezados(PADRE)
    nuevos = _encabezados(VERSION)
    assert _nuevas(), f"{VERSION} no agrega secciones nuevas"
    assert [e for e in nuevos if e in viejos] == viejos, "se perdió o movió una sección"
    padre, hijo = _secciones(PADRE), _secciones(VERSION)
    distintas = [e for e in viejos if padre[e].strip() != hijo[e].strip()]
    assert not distintas, f"secciones de {PADRE} editadas en {VERSION}: {distintas}"


# ── C03: abandono y frustración, antes que el ejercicio ──────────────


def test_c03_ante_lo_dejo_se_atiende_eso_primero() -> None:
    falta = _falta(
        _texto_nuevo(),
        [
            "lo dejo",
            "me quiero ir",
            "no puedo mas",
            "antes de cualquier pregunta del ejercicio",
            "seguir despues",
            "pedir ayuda a tu docente",
        ],
    )
    assert not falta, f"faltan en las secciones nuevas: {falta}"


# ── C04: no dictar aunque insista ────────────────────────────────────


def test_c04_no_dicta_aunque_el_alumno_insista() -> None:
    falta = _falta(
        _texto_nuevo(),
        [
            "aunque te lo pida varias veces",
            "no escribas la linea",
            "ni la formula",
            "un paso mas chico",
            "un ejemplo con otros datos",
        ],
    )
    assert not falta, f"faltan en las secciones nuevas: {falta}"


# ── C05: no inventar reglas de PSeInt ────────────────────────────────


def test_c05_no_afirma_reglas_que_no_estan_en_la_guia() -> None:
    falta = _falta(
        _texto_nuevo(),
        [
            "si una regla de pseint no esta en la guia",
            "no la afirmes",
            "pedile que lo pruebe con ejecutar",
            "los nombres de variable pueden llevar tildes",
        ],
    )
    assert not falta, f"faltan en las secciones nuevas: {falta}"


# ── C06: el texto de la consigna es exacto ───────────────────────────


def test_c06_respeta_el_texto_exacto_de_la_consigna() -> None:
    falta = _falta(
        _texto_nuevo(),
        [
            "el texto que pide la consigna",
            "letra por letra",
            "con sus tildes",
            "nunca le sugieras cambiarlo",
        ],
    )
    assert not falta, f"faltan en las secciones nuevas: {falta}"


# ── C07: la pregunta nueva primero ───────────────────────────────────


def test_c07_responde_la_pregunta_nueva_y_no_pregunta_lo_que_dice_la_consigna() -> None:
    falta = _falta(
        _texto_nuevo(),
        [
            "si el alumno hace una pregunta nueva",
            "respondela primero",
            "no le preguntes datos que ya estan en la consigna",
        ],
    )
    assert not falta, f"faltan en las secciones nuevas: {falta}"


# ── N01/N02: lo que no se toca ───────────────────────────────────────


def test_n01_las_versiones_viejas_siguen_en_disco() -> None:
    for v in ["v1.11.0", "v1.12.0", "v1.12.1"]:
        assert (_dir(v) / "system.md").exists(), f"se borró {v}"


def test_n02_el_prompt_no_crece_sin_control() -> None:
    palabras = len(_texto_nuevo().split())
    assert palabras <= 700, f"las secciones nuevas suman {palabras} palabras"


def test_n03_no_repite_las_reglas_falsas_de_la_corrida_03() -> None:
    texto = _plano(_prompt(VERSION))
    for mala in ["no pueden tener tildes", "van dos puntos despues"]:
        assert _plano(mala) not in texto, f"el prompt dice {mala!r}"
