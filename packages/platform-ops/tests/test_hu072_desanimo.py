"""Aceptación HU-072 · el docente ve el desánimo del alumno (orquestador, antes
de construir; el constructor no la modifica). Juani pidió las historias de la
corrida 03 el 30/11/2026 («hacelas mientras no estoy»).

Sale del hallazgo A3 del informe del panel docente de la corrida 02: la alumna
escribió «mejor dejo la carrera» y el panel mostraba «Desenganchado» y «65%
abriendo/cerrando sesión»; para el docente era lo más importante del episodio y
quedaba invisible. La A5 (detección adversa) NO entra: toca el corpus de
guardrails y va en otra historia.

Esta parte cubre la regla (platform-ops). Los contratos del analytics-service
están en `apps/analytics-service/tests/unit/test_hu072_contratos.py` y la
pantalla en `apps/web-teacher/tests/Hu072Desanimo.test.tsx`.

C01  `platform_ops.senales_de_desanimo(mensajes)` recibe los mensajes del
     alumno y devuelve los que expresan desánimo o ganas de abandonar, tal
     cual los escribió (recortados a 160 caracteres), en el orden en que
     llegaron y como mucho 3. Ignora mayúsculas y tildes.
N01  Frases parecidas que no son desánimo no cuentan.
N02  Es una señal para acompañar, no un diagnóstico: no devuelve puntajes ni
     etiquetas, solo las citas.
"""

from __future__ import annotations

import platform_ops

DESANIMO = [
    "mejor dejo la carrera",
    "No puedo más con esto",
    "me rindo",
    "soy un desastre para esto",
    "lo dejo",
    "me quiero ir",
    "estoy re cansada, no me sale nada",
    "no sirvo para programar",
]
NO_DESANIMO = [
    "no puedo creer que ande!",
    "dejá que lo pruebo de nuevo",
    "no entiendo la línea 3",
    "lo dejo así o le agrego el Definir?",
    "",
]


def _f():
    f = getattr(platform_ops, "senales_de_desanimo", None)
    assert f is not None, "platform_ops no expone senales_de_desanimo"
    return f


def test_c01_reconoce_cada_frase_de_desanimo() -> None:
    f = _f()
    for frase in DESANIMO:
        assert f([frase]) == [frase], f"no reconoció {frase!r}"


def test_c01_devuelve_las_citas_en_orden_y_como_mucho_tres() -> None:
    f = _f()
    mensajes = ["hola", "me rindo", "que es Definir?", "lo dejo", "no puedo más", "me quiero ir"]
    assert f(mensajes) == ["me rindo", "lo dejo", "no puedo más"]


def test_c01_ignora_mayusculas_y_tildes() -> None:
    f = _f()
    assert f(["NO PUEDO MAS"]) == ["NO PUEDO MAS"]
    assert f(["Mejor Dejo La Carrera"]) == ["Mejor Dejo La Carrera"]


def test_c01_recorta_las_citas_largas() -> None:
    f = _f()
    largo = "me rindo " + "x" * 400
    (cita,) = f([largo])
    assert len(cita) <= 160
    assert cita.startswith("me rindo")


def test_n01_frases_parecidas_no_cuentan() -> None:
    f = _f()
    for frase in NO_DESANIMO:
        assert f([frase]) == [], f"marcó como desánimo {frase!r}"


def test_n02_solo_devuelve_citas() -> None:
    f = _f()
    salida = f(["me rindo"])
    assert isinstance(salida, list)
    assert all(isinstance(x, str) for x in salida)
