"""Topes de la ingesta de material.

Un archivo subido decide, si nadie lo acota, cuánta memoria usa el servicio y
cuántas llamadas de embeddings se le cobran a la clave institucional: va una
por chunk. Los números viven en `config.py`.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import PurePath

from content_service.config import settings


class MaterialDemasiadoGrandeError(Exception):
    """El material pasa un tope de la ingesta. El mensaje se le muestra a quien sube."""


def es_entrada_de_codigo(entrada: str) -> bool:
    """Las entradas del ZIP que el extractor de código lee. El resto se ignora."""
    from content_service.extractors.code import LANG_BY_EXT

    if entrada.endswith("/") or "__MACOSX" in entrada or entrada.startswith("."):
        return False
    return PurePath(entrada).suffix.lower() in LANG_BY_EXT


def revisar_zip(content: bytes) -> None:
    """Rechaza un ZIP por lo que dice su índice, sin descomprimir nada.

    Mira sólo las entradas de código, que son las que el extractor va a leer.
    El tamaño es el que DECLARA el ZIP: el extractor vuelve a acotar la lectura
    real de cada entrada, por si el índice miente.

    Un ZIP que no se puede abrir no se rechaza acá: lo informa la ingesta, como
    cualquier archivo ilegible.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            entradas = [i for i in zf.infolist() if es_entrada_de_codigo(i.filename)]
    except zipfile.BadZipFile:
        return
    if len(entradas) > settings.zip_max_archivos:
        raise MaterialDemasiadoGrandeError(
            f"El ZIP trae {len(entradas)} archivos de código; el máximo es "
            f"{settings.zip_max_archivos}."
        )
    for info in entradas:
        if info.file_size > settings.zip_max_bytes_por_archivo:
            raise MaterialDemasiadoGrandeError(
                f"«{info.filename}» ocupa más de "
                f"{settings.zip_max_bytes_por_archivo // 1024} KB descomprimido."
            )
    total = sum(i.file_size for i in entradas)
    if total > settings.zip_max_bytes_total:
        raise MaterialDemasiadoGrandeError(
            f"El código del ZIP ocupa {total // (1024 * 1024)} MB descomprimido; el máximo es "
            f"{settings.zip_max_bytes_total // (1024 * 1024)} MB."
        )
