"""Limpia los eventos de Sentry del backend antes de enviarlos.

Los mensajes de excepcion pueden citar datos de la consulta o del pedido (el
texto de un error de SQLAlchemy trae el SQL y sus parametros; uno de
validacion, el valor recibido). Aca se corta esa parte, se tapan correos y
query strings, se acota el largo y no viajan breadcrumbs, `extra` ni datos del
pedido. Se conservan el tipo de excepcion, el stack y el tag del servicio.
"""

from __future__ import annotations

import re
from typing import Any

LARGO_MAXIMO = 300

# Desde cualquiera de estas marcas, lo que sigue son datos.
_CORTES = ("[SQL:", "[parameters:", "DETAIL:", "input_value=", "invalid input for query argument")
_CORREO = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_QUERY = re.compile(r"\?[^\s'\"]+=[^\s'\"]*")


def limpiar_texto(texto: str) -> str:
    cortes = [i for i in (texto.find(m) for m in _CORTES) if i >= 0]
    if cortes:
        texto = texto[: min(cortes)].rstrip() + " [datos omitidos]"
    texto = _QUERY.sub("?[omitido]", _CORREO.sub("[correo]", texto))
    if len(texto) > LARGO_MAXIMO:
        texto = texto[:LARGO_MAXIMO] + "..."
    return texto


def limpiar_evento(evento: Any, _hint: Any = None) -> Any:
    """`before_send` de Sentry. Modifica el evento y lo devuelve."""
    for excepcion in (evento.get("exception") or {}).get("values") or []:
        if isinstance(excepcion.get("value"), str):
            excepcion["value"] = limpiar_texto(excepcion["value"])
    registro = evento.get("logentry")
    if isinstance(registro, dict):
        for clave in ("message", "formatted"):
            if isinstance(registro.get(clave), str):
                registro[clave] = limpiar_texto(registro[clave])
        registro.pop("params", None)
    if isinstance(evento.get("message"), str):
        evento["message"] = limpiar_texto(evento["message"])
    pedido = evento.get("request")
    if isinstance(pedido, dict):
        for clave in ("data", "query_string", "cookies", "headers", "env"):
            pedido.pop(clave, None)
    for clave in ("breadcrumbs", "extra", "user"):
        evento.pop(clave, None)
    return evento
