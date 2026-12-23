"""Validación de arranque compartida: fuera de desarrollo, un servicio con
configuración insegura no arranca.

Desarrollo es una lista cerrada y se declara a propósito. Cualquier otro valor
de ``ENVIRONMENT``, incluido vacío, se trata como producción: un error de tipeo
no puede apagar los controles.
"""

from __future__ import annotations

from collections.abc import Sequence

ENTORNOS_DE_DESARROLLO = frozenset({"development", "dev", "test", "testing"})


class ArranqueInseguroError(RuntimeError):
    """El servicio no arranca: falta configuración o quedó un valor de desarrollo.

    No hereda de ``ValueError`` a propósito: pydantic envuelve los ``ValueError``
    de un validador e imprime los valores recibidos, contraseñas incluidas.
    """


def es_desarrollo(environment: str) -> bool:
    return environment.strip().lower() in ENTORNOS_DE_DESARROLLO


def exigir_configuracion(servicio: str, environment: str, problemas: Sequence[str]) -> None:
    """Levanta un único error con todos los problemas, salvo en desarrollo.

    ``problemas`` nombra variables y motivos, nunca valores: termina en el log.
    """
    if not problemas or es_desarrollo(environment):
        return
    detalle = "\n".join(f"  - {p}" for p in problemas)
    raise ArranqueInseguroError(
        f"{servicio} no arranca: configuración insegura fuera de desarrollo.\n{detalle}\n"
        "Si es un entorno local, declarar ENVIRONMENT=development."
    )
