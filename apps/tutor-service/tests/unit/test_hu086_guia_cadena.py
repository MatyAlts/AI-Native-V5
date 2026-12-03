"""Aceptación HU-086, guía PSeInt del tutor (orquestador, antes de construir;
el constructor no la modifica).

Reunión docente del 03/12/2026 (pedido de Neyén): para texto, la cátedra enseña
`Cadena`, no `Caracter`. La guía que lee el tutor enumera los tipos al explicar
`Definir` y hoy sugiere `Caracter`. Pasa a sugerir `Cadena`, aclarando que
`Caracter` también anda (no es un error que haya que corregir).

Es texto que lee el tutor: va como versión nueva de la guía
(`CONTEXTO_PSEINT_VERSION` > 1.6.0) y la tiene que revisar Ana Garis antes de
mergear. El prompt del tutor (`tutor/v1.13.0`) NO cambia.

C08  La guía sugiere `Cadena` para texto.
C09  La guía ya no enumera `Caracter` como el tipo a usar (la lista vieja
     «`Real`, `Caracter`, `Logico`» no está).
C10  La versión de la guía sube.
N02  La guía aclara que `Caracter` también anda, para que el tutor no lo
     marque como error.
"""

from __future__ import annotations

import re

from tutor_service.services import contexto_pseint as g


def _guia() -> str:
    return g.contexto_pseint("pseint")


def test_c08_sugiere_cadena() -> None:
    assert "`Cadena`" in _guia()


def test_c09_no_enumera_caracter_como_el_tipo() -> None:
    plano = re.sub(r"\s+", " ", _guia())
    assert "`Real`, `Caracter`, `Logico`" not in plano
    assert "`Caracter`, `Logico`" not in plano


def test_c10_sube_la_version() -> None:
    version = tuple(int(n) for n in g.CONTEXTO_PSEINT_VERSION.split("."))
    assert version > (1, 6, 0), g.CONTEXTO_PSEINT_VERSION


def test_n02_aclara_que_caracter_tambien_anda() -> None:
    plano = re.sub(r"\s+", " ", _guia())
    ok = r"(tambi[eé]n (anda|vale|funciona|se acepta|es v[aá]lid)|es lo mismo|sin[oó]nimo)"
    assert re.search(r"`Caracter`[^.]{0,80}" + ok, plano) or re.search(
        ok + r"[^.]{0,80}`Caracter`", plano
    ), "la guía tiene que aclarar que `Caracter` también anda"
