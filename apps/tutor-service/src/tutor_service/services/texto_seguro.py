"""Caracteres que el CTR no puede guardar (ANV5-CTR-006).

Postgres rechaza el caracter NUL (U+0000) en `text` y en JSONB, y un
sustituto UTF-16 suelto (U+D800 a U+DFFF) no se puede codificar en UTF-8. Un
evento con cualquiera de los dos falla al persistirse, agota los reintentos del
worker del CTR y termina en la DLQ: se pierde y deja un hueco en la cadena.

Dos funciones y un solo criterio:

  - `rechazar_nul`: validador de los campos de texto libre del alumno
    (mensaje al tutor, nota, reflexion). Devuelve 422: el alumno se entera y
    puede corregirlo, y nada llega al modelo ni al CTR.
  - `limpiar_para_ctr`: se aplica a TODO evento justo antes de publicarlo
    (`CTRClient.publish_event`). Cubre lo que no conviene rechazar: el codigo
    del editor y la salida de un programa pueden traer un NUL legitimo
    (`print(chr(0))`), y rechazar esos pedidos haria que se pierda cada
    snapshot siguiente. Ahi el caracter se quita y el evento se guarda.
"""

from __future__ import annotations

import re
from typing import Annotated, Any

from pydantic import AfterValidator

NUL = "\x00"
_SUSTITUTO_SUELTO = re.compile("[\ud800-\udfff]")
_REEMPLAZO = "\ufffd"


def rechazar_nul(texto: str) -> str:
    """Validador pydantic: un texto con NUL no se acepta."""
    if NUL in texto:
        raise ValueError("el texto contiene el caracter nulo (U+0000), que no se puede guardar")
    return texto


# Texto libre del alumno: se rechaza con 422 si trae NUL.
TextoSinNul = Annotated[str, AfterValidator(rechazar_nul)]


def _limpiar_texto(texto: str) -> str:
    if NUL in texto:
        texto = texto.replace(NUL, "")
    return _SUSTITUTO_SUELTO.sub(_REEMPLAZO, texto)


def limpiar_para_ctr(valor: Any) -> Any:
    """Copia de `valor` sin NUL y con los sustitutos sueltos reemplazados.

    Recorre dicts (claves y valores), listas y tuplas. Lo que no es texto se
    devuelve igual. Si no hay nada que limpiar devuelve un valor igual al
    recibido (`==`), asi el caller puede saber si cambio algo.
    """
    if isinstance(valor, str):
        return _limpiar_texto(valor)
    if isinstance(valor, dict):
        return {
            (_limpiar_texto(k) if isinstance(k, str) else k): limpiar_para_ctr(v)
            for k, v in valor.items()
        }
    if isinstance(valor, list):
        return [limpiar_para_ctr(v) for v in valor]
    if isinstance(valor, tuple):
        return tuple(limpiar_para_ctr(v) for v in valor)
    return valor
