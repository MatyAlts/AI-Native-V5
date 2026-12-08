"""HU-099 — la guía de PSeInt del tutor dice que se compara solo con `==`.

Con el perfil de la plataforma (`packages/pseint` 1.4.0, PR #227) `=` y `<-`
asignan, y un `=` dentro de una expresión es error de sintaxis con el mensaje
«Para comparar se usa ==, no =». Si la guía dijera que `=` compara, el tutor le
enseñaría al alumno lo contrario de lo que marca el editor.

C01  La guía muestra la comparación con `==` y dice que `=` en una condición
     es error.
C02  No queda ninguna frase ni ejemplo que compare con `=`.
C03  Asignar con `=` sigue sin corregirse (HU-064).
C04  La versión de la guía sube a 1.8.0 o más.
"""

from __future__ import annotations

import re
import unicodedata

from tutor_service.services import contexto_pseint as guia_mod


def _guia() -> str:
    return guia_mod.contexto_pseint("pseint")


def _plano(texto: str) -> str:
    sin_tildes = unicodedata.normalize("NFKD", texto)
    plano = "".join(c for c in sin_tildes if not unicodedata.combining(c)).lower()
    return plano.replace("`", "")


def test_c01_compara_con_doble_igual_y_el_igual_es_error() -> None:
    guia = _plano(_guia())
    assert "si x == 5 entonces" in guia
    assert "comparar se usa solo ==" in guia
    assert re.search(r"error de sintaxis[^.]{0,120}para comparar se usa ==, no =", guia), (
        "la guía tiene que citar el mensaje del intérprete"
    )


def test_c02_ningun_ejemplo_compara_con_un_igual() -> None:
    guia = _guia()
    # Un `=` suelto (sin `<`, `>`, `!` ni otro `=` al lado) dentro de un Si,
    # Mientras o Hasta Que de la guía sería un ejemplo que hoy no anda. El
    # único permitido es el que la guía cita como lo que escribe el alumno.
    guia = guia.replace("Si escribe `Si x = 5 Entonces`", "")
    condiciones = re.findall(r"`(?:Si|Mientras|Hasta Que)\b[^`]*`", guia)
    malas = [c for c in condiciones if re.search(r"(?<![<>=!])=(?!=)", c)]
    assert not malas, f"la guía muestra comparaciones con `=`: {malas}"
    assert "condición `=` compara" not in guia


def test_c03_asignar_con_igual_sigue_sin_corregirse() -> None:
    guia = _plano(_guia())
    assert "= tambien asigna" in guia
    assert "nunca le digas que = esta mal para asignar" in guia


def test_c04_la_version_sube_a_1_8_0() -> None:
    version = tuple(int(n) for n in guia_mod.CONTEXTO_PSEINT_VERSION.split("."))
    assert version >= (1, 8, 0), guia_mod.CONTEXTO_PSEINT_VERSION
