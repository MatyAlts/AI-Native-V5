"""De dónde sale el conteo de pruebas de un ejercicio (ADR-066, ANV5-INTEG-001).

En `ejercicio_estados` conviven dos conteos y no valen lo mismo:

- `pruebas_pasadas` / `pruebas_total`: lo que el navegador dijo al cerrar el
  ejercicio (HU-063). Para Python y PSeInt las pruebas corren en el navegador,
  así que es un valor **declarado por el cliente**.
- `verificacion_servidor`: lo que dio correr el código entregado contra todos
  los casos del ejercicio en el sandbox. Lo escribe SOLO el servidor
  (`services/verificacion_servidor.py`).

Acá viven las funciones puras: armar el dict de la verificación y decorar los
estados al leerlos. No tocan la base ni la red, y por eso el schema las puede
importar.
"""

from __future__ import annotations

import copy
from datetime import UTC, datetime
from typing import Any

CLAVE_VERIFICACION = "verificacion_servidor"

ORIGEN_DECLARADO = "declarado_por_cliente"
ORIGEN_VERIFICADO = "verificado_por_servidor"

ESTADO_OK = "ok"
ESTADO_SIN_VERIFICAR = "sin_verificar"

# Motivos de `sin_verificar`. Ninguno dice nada sobre el código del alumno.
MOTIVO_CODIGO_NO_ENTREGADO = "codigo_no_entregado"
MOTIVO_PENDIENTE = "pendiente"
MOTIVO_SIN_EJERCICIO = "sin_ejercicio"
MOTIVO_SIN_CASOS = "sin_casos"
MOTIVO_CUPO_AGOTADO = "cupo_agotado"
MOTIVO_EJECUCION_NO_DISPONIBLE = "ejecucion_no_disponible"
# El sandbox no corrió ningún caso: el lenguaje no tiene runtime en el servidor
# o los casos son de un tipo que el servidor no ejecuta (por ejemplo
# `pytest_assert`). No dice cuál de las dos: el resultado es el mismo.
MOTIVO_CASOS_NO_EJECUTADOS = "casos_no_ejecutados"
MOTIVO_FALLA_DE_INFRAESTRUCTURA = "falla_de_infraestructura"


def _ahora() -> str:
    return datetime.now(UTC).isoformat()


def sin_verificar(motivo: str, *, sha256: str | None = None) -> dict[str, Any]:
    """La verificación que no se hizo. Nunca lleva conteos: no son cero, no hay."""
    return {
        "estado": ESTADO_SIN_VERIFICAR,
        "pasadas": None,
        "total": None,
        "compila": None,
        "motivo": motivo,
        "sha256": sha256,
        "verificado_en": _ahora(),
    }


def verificado(*, pasadas: int, total: int, compila: bool, sha256: str) -> dict[str, Any]:
    """El resultado de correr en el servidor el código con ese `sha256`."""
    return {
        "estado": ESTADO_OK,
        "pasadas": pasadas,
        "total": total,
        "compila": compila,
        "motivo": None,
        "sha256": sha256,
        "verificado_en": _ahora(),
    }


def _verificacion_ok(est: dict[str, Any]) -> dict[str, Any] | None:
    ver = est.get(CLAVE_VERIFICACION)
    if isinstance(ver, dict) and ver.get("estado") == ESTADO_OK:
        return ver
    return None


def con_origen(estados: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Los estados tal como los lee la API, con el origen de cada conteo.

    Agrega dos claves calculadas a cada estado (sobre una copia: lo guardado no
    se toca):

    - `pruebas_origen`: `declarado_por_cliente` si hay `pruebas_pasadas` o
      `pruebas_total`; `None` si el cliente no declaró nada.
    - `pruebas_vigentes`: `{pasadas, total, origen}` con el conteo que vale. Si
      el servidor verificó, gana el suyo (`verificado_por_servidor`); si no, el
      declarado (`declarado_por_cliente`); sin ninguno, todo en `None`.

    Una verificación `sin_verificar` no gana ni cuenta fallas: se cae al
    declarado, que sigue marcado como tal.
    """
    out: list[dict[str, Any]] = []
    for original in estados:
        if not isinstance(original, dict):
            out.append(original)
            continue
        est = copy.deepcopy(original)
        declarado = est.get("pruebas_pasadas") is not None or est.get("pruebas_total") is not None
        est["pruebas_origen"] = ORIGEN_DECLARADO if declarado else None
        ver = _verificacion_ok(est)
        if ver is not None:
            vigentes = {
                "pasadas": ver.get("pasadas"),
                "total": ver.get("total"),
                "origen": ORIGEN_VERIFICADO,
            }
        elif declarado:
            vigentes = {
                "pasadas": est.get("pruebas_pasadas"),
                "total": est.get("pruebas_total"),
                "origen": ORIGEN_DECLARADO,
            }
        else:
            vigentes = {"pasadas": None, "total": None, "origen": None}
        est["pruebas_vigentes"] = vigentes
        out.append(est)
    return out
