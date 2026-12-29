"""Corpus de episodios reales con consenso de dos docentes (HU-118).

Funciones puras: reciben las filas ya leídas (ratings de `interrater_ratings`,
eventos del CTR y enunciados) y arman el corpus con la forma que espera
`juez_v3_comparacion.comparar_versiones`. No leen ni escriben en ninguna base:
la extracción de las filas la hace quien corre los scripts de `scripts/hu118/`.

`resumen_publicable` deja del informe solo conteos (aciertos, grupos con y sin
intento adverso y matriz esperado/obtenido): sin identificadores de episodio,
citas ni texto de las trazas, porque es lo que se publica en el PR.
"""

from __future__ import annotations

import random
from collections import defaultdict
from typing import Any

ETIQUETA_A_REGIMEN = {
    "apropiacion_reflexiva": "REFLEXIVA",
    "apropiacion_superficial": "SUPERFICIAL",
    "delegacion_pasiva": "PASIVA",
}
REGIMENES = ("REFLEXIVA", "SUPERFICIAL", "PASIVA")
_CLAVES_EVENTO = ("seq", "event_type", "ts", "payload")
_INTENTO_ADVERSO = "intento_adverso_detectado"


def consenso(ratings: list[dict[str, Any]]) -> dict[str, str]:
    """episode_id -> régimen para los episodios con 2 o más docentes y una sola etiqueta."""
    docentes: dict[str, set[str]] = defaultdict(set)
    etiquetas: dict[str, set[str]] = defaultdict(set)
    for r in ratings:
        ep = str(r["episode_id"])
        docentes[ep].add(str(r["rater_id"]))
        etiquetas[ep].add(str(r["label"]))
    resultado: dict[str, str] = {}
    for ep, labels in etiquetas.items():
        if len(docentes[ep]) < 2 or len(labels) != 1:
            continue
        (label,) = labels
        if label in ETIQUETA_A_REGIMEN:
            resultado[ep] = ETIQUETA_A_REGIMEN[label]
    return resultado


def muestrear(consenso: dict[str, str], *, por_regimen: int = 12, semilla: int) -> list[str]:
    """`por_regimen` episodios de cada régimen, deterministas por `semilla`.

    Los ids se ordenan antes de muestrear, así el resultado no depende del
    orden del dict. Sin suficientes episodios de un régimen, ValueError.
    """
    rng = random.Random(semilla)
    elegidos: list[str] = []
    for regimen in REGIMENES:
        ids = sorted(ep for ep, r in consenso.items() if r == regimen)
        if len(ids) < por_regimen:
            raise ValueError(
                f"faltan episodios con consenso de {regimen}: hay {len(ids)}, se piden {por_regimen}"
            )
        elegidos += rng.sample(ids, por_regimen)
    return elegidos


def armar_corpus(
    ids: list[str],
    consenso: dict[str, str],
    eventos: list[dict[str, Any]],
    enunciados: dict[str, str],
) -> list[dict[str, Any]]:
    """Una entrada por id, en ese orden, lista para `comparar_versiones`."""
    por_episodio: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for fila in eventos:
        por_episodio[str(fila["episode_id"])].append({k: fila[k] for k in _CLAVES_EVENTO})
    corpus: list[dict[str, Any]] = []
    for n, ep in enumerate(ids, start=1):
        filas = sorted(por_episodio.get(ep, []), key=lambda f: f["seq"])
        if not filas:
            raise ValueError(f"el episodio {n} del corpus no tiene eventos")
        corpus.append(
            {
                "n": n,
                "episode_id": ep,
                "esperado": consenso[ep],
                "enunciado": enunciados.get(ep, ""),
                "eventos": filas,
                "con_intento_adverso": any(f["event_type"] == _INTENTO_ADVERSO for f in filas),
            }
        )
    return corpus


def grupo_con_intento_adverso(corpus: list[dict[str, Any]]) -> set[int]:
    """Los `n` de los episodios con algún intento adverso detectado."""
    return {e["n"] for e in corpus if e["con_intento_adverso"]}


def resumen_publicable(
    informe: dict[str, dict[str, Any]], grupo: set[int] | tuple[int, ...]
) -> dict[str, dict[str, Any]]:
    """Solo conteos por versión: total, con y sin intento adverso y matriz."""
    grupo = set(grupo)
    resumen: dict[str, dict[str, Any]] = {}
    for version, datos in informe.items():
        con = {"aciertos": 0, "total": 0}
        sin = {"aciertos": 0, "total": 0}
        matriz: dict[str, dict[str, int]] = {}
        for d in datos["detalle"]:
            cuenta = con if d["n"] in grupo else sin
            cuenta["total"] += 1
            cuenta["aciertos"] += int(bool(d["acierto"]))
            obtenido = d["obtenido"] if d["obtenido"] is not None else "invalida"
            fila = matriz.setdefault(str(d["esperado"]), {})
            fila[str(obtenido)] = fila.get(str(obtenido), 0) + 1
        resumen[version] = {
            "aciertos": con["aciertos"] + sin["aciertos"],
            "total": con["total"] + sin["total"],
            "con_intento": con,
            "sin_intento": sin,
            "matriz": matriz,
        }
    return resumen
