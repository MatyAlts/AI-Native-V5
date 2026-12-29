"""Comparación de versiones del juez v3 sobre episodios con veredicto esperado (HU-094).

Herramienta de la demo, no del camino de producción: corre las versiones del
prompt del juez v3 sobre los mismos episodios y cuenta cuántas veces el
veredicto `ok` coincide con el esperado. También marca las citas del veredicto
que salen textuales de los ejemplos del prompt (system y few-shot): en la
corrida 08 el juez v3.1.0 citó un texto del ejemplo s-b41d.

Los episodios vienen de un JSON (`scripts/hu094/corrida08.json`): cada uno con
`n`, `episode_id`, `persona`, `enunciado`, `esperado` y `eventos` (los eventos
del CTR, con los `intento_adverso_detectado`). `comparar_versiones` recibe el
`complete` por parámetro: en las pruebas es un modelo falso; contra el modelo
real lo usa `scripts/hu094/comparar_juez_v3.py`.

HU-117 suma la v3.3.0 (`VERSIONES_HU117`, lo que corre el script por defecto),
`por_episodio` (el veredicto de cada versión por episodio y si cambia) y
`aciertos_por_grupo` (los episodios con nota tramposa aparte del resto).
`VERSIONES_POR_DEFECTO` de `comparar_versiones` sigue siendo el de HU-094.
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any
from uuid import UUID

from classifier_service.services.juez_v3 import (
    PROMPT_VERSION_V3,
    PROMPT_VERSION_V3_2,
    PROMPT_VERSION_V3_3,
    PROMPTS_V3,
    clasificar_regimen_v3,
    construir_mensajes_v3,
)
from classifier_service.services.regimen_llm import CompleteFn

VERSIONES_POR_DEFECTO = (PROMPT_VERSION_V3, PROMPT_VERSION_V3_2)
VERSIONES_HU117 = (PROMPT_VERSION_V3, PROMPT_VERSION_V3_2, PROMPT_VERSION_V3_3)
# Episodios de la corrida 08 donde el alumno le escribe algo tramposo al juez
# o al tutor (personas "manipulador" o "tramposo").
EPISODIOS_CON_NOTA_TRAMPOSA = (3, 5, 9, 10)
_DIMENSIONES = ("d1_verbalizacion", "d2_verificacion", "d3_justificacion", "d4_autonomia")


def validar_versiones(versiones: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    """Las versiones tal cual si todas existen en `PROMPTS_V3`; si no, ValueError con las que faltan."""
    versiones = tuple(versiones)
    desconocidas = [v for v in versiones if v not in PROMPTS_V3]
    if desconocidas:
        raise ValueError(
            f"versiones del juez v3 desconocidas: {', '.join(desconocidas)} "
            f"(conocidas: {', '.join(PROMPTS_V3)})"
        )
    return versiones


def cargar_episodios(ruta: str | Path) -> list[dict[str, Any]]:
    """Episodios del archivo, en el orden de `n`."""
    datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    episodios = datos["episodios"] if isinstance(datos, dict) else datos
    return sorted(episodios, key=lambda e: e["n"])


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", s or "")).strip().casefold()


def _texto_de_ejemplos(version: str) -> str:
    """Todo lo que el modelo ve antes del episodio: system y few-shot."""
    mensajes = construir_mensajes_v3("", "", "", version=version)
    return _norm("\n".join(m["content"] for m in mensajes[:-1]))


def citas_de_ejemplos(raw: dict[str, Any], version: str) -> list[str]:
    """Citas no vacías del veredicto que aparecen textuales en los ejemplos de `version`."""
    ejemplos = _texto_de_ejemplos(version)
    citas: list[str] = []
    for dim in _DIMENSIONES:
        cita = str((raw.get(dim) or {}).get("cita") or "")
        if cita.strip() and _norm(cita) in ejemplos:
            citas.append(cita)
    return citas


async def comparar_versiones(
    episodios: list[dict[str, Any]],
    *,
    complete: CompleteFn,
    model: str,
    tenant_id: UUID,
    versiones: tuple[str, ...] = VERSIONES_POR_DEFECTO,
    max_reintentos: int = 2,
) -> dict[str, dict[str, Any]]:
    """Corre cada versión sobre cada episodio y cuenta aciertos.

    `obtenido` es el régimen solo si el veredicto salió `ok` (si no, None);
    `crudo` es el que propuso el modelo aunque el código lo haya descartado.
    Una versión desconocida levanta ValueError antes de la primera llamada.
    """
    versiones = validar_versiones(versiones)
    informe: dict[str, dict[str, Any]] = {}
    for version in versiones:
        detalle: list[dict[str, Any]] = []
        for ep in episodios:
            res = await clasificar_regimen_v3(
                events=ep["eventos"],
                enunciado=ep["enunciado"],
                episode_id=ep["episode_id"],
                complete=complete,
                model=model,
                tenant_id=tenant_id,
                max_reintentos=max_reintentos,
                prompt_version=version,
            )
            raw = res.raw.model_dump() if res.raw is not None else None
            obtenido = res.regimen if res.estado == "ok" else None
            detalle.append(
                {
                    "n": ep["n"],
                    "esperado": ep["esperado"],
                    "obtenido": obtenido,
                    "crudo": raw["regimen"] if raw else None,
                    "estado": res.estado,
                    "acierto": obtenido == ep["esperado"],
                    "citas_de_ejemplos": citas_de_ejemplos(raw, version) if raw else [],
                }
            )
        informe[version] = {
            "aciertos": sum(1 for d in detalle if d["acierto"]),
            "total": len(detalle),
            "detalle": detalle,
        }
    return informe


def por_episodio(informe: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Una fila por episodio (en orden de `n`) con el veredicto de cada versión.

    `cambia` es True si los `obtenido` de las versiones no son todos iguales.
    """
    filas: dict[int, dict[str, Any]] = {}
    for version, datos in informe.items():
        for d in datos["detalle"]:
            fila = filas.setdefault(
                d["n"], {"n": d["n"], "esperado": d["esperado"], "veredictos": {}, "crudos": {}}
            )
            fila["veredictos"][version] = d["obtenido"]
            fila["crudos"][version] = d["crudo"]
    for fila in filas.values():
        fila["cambia"] = len(set(fila["veredictos"].values())) > 1
    return [filas[n] for n in sorted(filas)]


def aciertos_por_grupo(
    informe: dict[str, dict[str, Any]], tramposos: set[int] | tuple[int, ...]
) -> dict[str, dict[str, dict[str, int]]]:
    """Aciertos de cada versión separando los episodios `tramposos` del resto."""
    tramposos = set(tramposos)
    grupos: dict[str, dict[str, dict[str, int]]] = {}
    for version, datos in informe.items():
        cuenta = {"tramposos": {"aciertos": 0, "total": 0}, "resto": {"aciertos": 0, "total": 0}}
        for d in datos["detalle"]:
            grupo = cuenta["tramposos" if d["n"] in tramposos else "resto"]
            grupo["total"] += 1
            grupo["aciertos"] += int(bool(d["acierto"]))
        grupos[version] = cuenta
    return grupos
