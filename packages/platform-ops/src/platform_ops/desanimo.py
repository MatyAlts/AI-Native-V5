"""Señales de desánimo en los mensajes del alumno (HU-072).

Hallazgo A3 del panel docente: una alumna escribió «mejor dejo la carrera» y
el panel solo mostraba su etiqueta. Esto le devuelve al docente las frases
del alumno que expresan desánimo o ganas de abandonar, **tal cual las
escribió**, como señal para acompañar.

No es un diagnóstico ni parte del veredicto: no devuelve puntajes ni
etiquetas, no toca el CTR ni el classifier ni el corpus de guardrails. Se
calcula en lectura sobre el `content` de los `prompt_enviado`.

Mismo patrón que `pasiva_por_sobreuso` y `sin_veredicto`: la regla vive solo
acá; los servicios devuelven las citas ya calculadas y los frontends no la
recalculan.

La lista de frases es deliberadamente corta y precisa: prefiere perder una
señal a marcar «no puedo creer que ande» o «lo dejo así o le agrego el
Definir?».
"""

from __future__ import annotations

import re
import unicodedata

MAX_CITAS = 3
LARGO_MAX_CITA = 160

# Se matchea sobre el texto en minúsculas y sin tildes (ver `_normalizar`).
_PATRONES: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p)
    for p in (
        # Abandonar la carrera, la materia o todo.
        r"\b(?:dejo|dejar|abandono|abandonar|largo|largar)\s+(?:la\s+carrera|la\s+materia|la\s+facu|todo)\b",
        r"\bmejor\s+(?:dejo|abandono|me\s+voy)\b",
        r"\b(?:quiero|voy\s+a)\s+(?:dejar|abandonar)\b",
        # «lo dejo» solo cuando cierra la frase: «lo dejo así o…» no cuenta.
        r"\blo\s+dejo\s*(?:$|[.!…])",
        r"\bme\s+quiero\s+ir\b",
        # Rendirse.
        r"\bme\s+rindo\b",
        r"\bme\s+doy\s+por\s+vencid[oa]\b",
        r"\bno\s+(?:puedo|doy)\s+mas\b",
        # Descalificarse.
        r"\bsoy\s+(?:un|una)\s+(?:desastre|fracaso|inutil)\b",
        r"\bsoy\s+(?:muy\s+|re\s+)?(?:inutil|burr[oa])\b",
        r"\bno\s+sirvo\s+para\b",
        r"\b(?:no|nunca)\s+me\s+sale\s+nada\b",
        r"\bestoy\s+(?:re\s+|muy\s+)?(?:harto|harta|podrid[oa])\b",
    )
)


def _normalizar(texto: str) -> str:
    """Minúsculas y sin tildes (la ñ pasa a n, irrelevante para estas frases)."""
    descompuesto = unicodedata.normalize("NFKD", texto.casefold())
    return "".join(c for c in descompuesto if not unicodedata.combining(c))


def _recortar(texto: str) -> str:
    if len(texto) <= LARGO_MAX_CITA:
        return texto
    return texto[: LARGO_MAX_CITA - 1] + "…"


def senales_de_desanimo(mensajes: list[str]) -> list[str]:
    """Citas de los mensajes del alumno que expresan desánimo o ganas de abandonar.

    Devuelve los mensajes tal cual llegaron (recortados a
    `LARGO_MAX_CITA` caracteres), en el mismo orden y como mucho
    `MAX_CITAS`. Lista vacía si no hay ninguno. Ignora mayúsculas y tildes.
    """
    citas: list[str] = []
    for mensaje in mensajes:
        if not isinstance(mensaje, str) or not mensaje.strip():
            continue
        normal = _normalizar(mensaje)
        if any(p.search(normal) for p in _PATRONES):
            citas.append(_recortar(mensaje))
            if len(citas) >= MAX_CITAS:
                break
    return citas
