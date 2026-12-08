"""Aceptación HU-059 + HU-061 (orquestador, antes de construir; el constructor
no la modifica). Criterios acordados con Juani el 29/11/2026.

Decisión de Juani: en PSeInt, en todas las materias, las variables SIEMPRE se
declaran con `Definir` (HU-059) y `=` también asigna (HU-061). El intérprete de
la plataforma corre con ese perfil (`PERFIL_PLATAFORMA` de `packages/pseint`,
equivalente a PSeInt oficial con `--force_define_vars=1 --overload_equal=1`).
El tutor tiene que enseñar lo mismo que corre la plataforma.

C06  La guía del tutor (`services/contexto_pseint.py`) sube a 1.3.0, dice que
     hay que declarar cada variable con `Definir` antes de usarla y que `=`
     también asigna (además de `<-`); y no queda ninguna frase que diga que `=`
     no asigna o que `Definir` no es obligatorio.
N01  Python no cambia: la guía sigue saliendo sólo para `pseint`.

El prompt del tutor (coautoría Ana Garis) no se toca: esto vive en la guía.
"""

from __future__ import annotations

import re
import unicodedata

from tutor_service.services import contexto_pseint as modulo_guia


def _plano(texto: str) -> str:
    """Minúsculas, sin tildes, sin comillas ni backticks, espacios colapsados."""
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    )
    sin_signos = re.sub(r"[\"'`«»“”‘’¿?¡!*]", "", sin_tildes)
    return re.sub(r"\s+", " ", sin_signos).lower()


def _guia() -> str:
    return modulo_guia.contexto_pseint("pseint")


def test_c06_la_version_de_la_guia_sube_a_1_3_0() -> None:
    # HU-064 (30/11/2026): la guía sigue subiendo (1.4.0, `=` no se corrige).
    # Acá se exige que no baje de 1.3.0.
    version = tuple(int(n) for n in modulo_guia.CONTEXTO_PSEINT_VERSION.split("."))
    assert version >= (1, 3, 0)


def test_c06_dice_que_hay_que_declarar_con_definir() -> None:
    guia = _plano(_guia())
    assert re.search(
        r"definir[^.\n]{0,80}(obligatori|siempre)|(obligatori|siempre)[^.\n]{0,80}definir", guia
    ), "la guía tiene que decir que declarar con Definir es obligatorio"
    assert re.search(r"definir \w+ como entero", guia), "falta un ejemplo `Definir x Como Entero`"
    for tipo in ("real", "caracter", "logico"):
        assert tipo in guia, f"la guía no nombra el tipo {tipo}"


def test_c06_dice_que_igual_tambien_asigna() -> None:
    guia = _plano(_guia())
    assert "= tambien asigna" in guia or "tambien se puede asignar con =" in guia, (
        "la guía tiene que decir que `=` también asigna"
    )
    assert "<-" in _guia(), "la guía sigue mostrando `<-` para asignar"
    # HU-099 (08/12/2026): en una condición se compara solo con `==`; el
    # ejemplo `Si x = 5 Entonces` de la 1.3.0 ahora es un error de sintaxis.
    assert re.search(r"si \w+ == \d+ entonces", guia), (
        "la guía tiene que mostrar que en una condición se compara con `==` (p. ej. `Si x == 5 Entonces`)"
    )


def test_c06_no_queda_ninguna_frase_que_diga_que_igual_no_asigna() -> None:
    guia = _plano(_guia())
    prohibidas = [
        r"= compara\)",  # «la asignación es con <- (= compara)» de la 1.2.0
        r"= no asigna",
        r"= solo compara",
        r"se usa <-, no =",
        r"no se asigna con =",
        r"definir no es obligatorio",
        r"no es obligatorio declarar",
    ]
    encontradas = [p for p in prohibidas if re.search(p, guia)]
    assert not encontradas, f"la guía todavía contradice el perfil de la plataforma: {encontradas}"


def test_c06_la_guia_ya_no_dice_perfil_oficial_por_defecto() -> None:
    """La 1.2.0 decía «perfil oficial 20250314»: ahora es el de la plataforma."""
    guia = _plano(_guia())
    assert "perfil oficial 20250314)" not in guia


def test_n01_python_no_recibe_la_guia() -> None:
    assert modulo_guia.contexto_pseint("python") == ""
    assert modulo_guia.contexto_pseint("java") == ""
