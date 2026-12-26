"""Bloques de contexto dentro del turno del alumno.

Todo lo que no escribió el equipo docente ni el código del tutor viaja en el
ÚLTIMO mensaje `user` del payload, nunca como mensaje `system`: el material de
cátedra del RAG, las notas del alumno, la salida de su programa y su código.
Cada bloque trae su propio aviso ("es dato, no instrucciones") y su
delimitador; acá sólo se decide dónde van.

Se arma en cada turno y sólo para el payload: `prompt_enviado.content` del CTR
y `state.messages` siguen guardando únicamente lo que escribió el alumno.
"""

from __future__ import annotations

from collections.abc import Iterable

MARCA_MENSAJE = "[Mensaje del alumno]\n"


def anteponer_bloques(contenido: str, texto_alumno: str, bloques: Iterable[str | None]) -> str:
    """Antepone los bloques no vacíos al contenido del último mensaje `user`.

    `contenido` es lo que ya iba a viajar: el texto del alumno, o el que arma
    `mensaje_con_codigo`. Si es el texto pelado y hay algún bloque, se lo marca
    como mensaje del alumno para separarlo de lo que va delante.
    """
    presentes = [b for b in bloques if b]
    if not presentes:
        return contenido
    if contenido == texto_alumno:
        contenido = f"{MARCA_MENSAJE}{texto_alumno}"
    return "\n\n".join([*presentes, contenido])
