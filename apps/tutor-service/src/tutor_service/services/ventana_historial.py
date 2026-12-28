"""Ventana del historial que se le manda al modelo en cada turno.

`state.messages` guarda la conversación entera del episodio y crece sin tope.
Mandarla completa en cada turno hace que los tokens de entrada crezcan con cada
mensaje: un episodio largo con mensajes largos cuesta cada vez más por turno.

Acá se recorta SOLO lo que viaja al modelo. La sesión, `state.messages` y el
CTR siguen guardando todo.

Reglas:

- Los mensajes `system` del comienzo (el prompt del tutor con el contexto del
  ejercicio) van siempre.
- Del resto van los más recientes, hasta `max_mensajes` y hasta `max_chars`
  de contenido.
- El corte cae siempre al comienzo de un turno: lo que queda empieza con un
  mensaje `user`, nunca con una respuesta del tutor sin su pregunta.
- El último turno va aunque solo él supere `max_chars` (su tamaño ya está
  acotado: el mensaje del alumno tiene tope y la respuesta, `max_tokens`).
"""

from __future__ import annotations


def ventana_de_historial(
    messages: list[dict[str, str]],
    *,
    max_mensajes: int,
    max_chars: int,
) -> list[dict[str, str]]:
    """Devuelve los `system` iniciales más la cola reciente del historial."""
    inicio = 0
    while inicio < len(messages) and messages[inicio].get("role") == "system":
        inicio += 1
    cabecera = messages[:inicio]
    resto = messages[inicio:]
    if not resto:
        return list(cabecera)

    # Turnos: cada uno empieza en un mensaje `user`. Lo que haya antes del
    # primer `user` (no debería haber nada) queda pegado al primer turno.
    comienzos = [i for i, m in enumerate(resto) if m.get("role") == "user"]
    if not comienzos or comienzos[0] != 0:
        comienzos.insert(0, 0)
    limites = [*comienzos, len(resto)]
    turnos = [resto[limites[i] : limites[i + 1]] for i in range(len(comienzos))]

    elegidos: list[list[dict[str, str]]] = []
    mensajes = 0
    chars = 0
    for turno in reversed(turnos):
        largo = sum(len(m.get("content") or "") for m in turno)
        if elegidos and (mensajes + len(turno) > max_mensajes or chars + largo > max_chars):
            break
        elegidos.append(turno)
        mensajes += len(turno)
        chars += largo

    cola = [m for turno in reversed(elegidos) for m in turno]
    return [*cabecera, *cola]
