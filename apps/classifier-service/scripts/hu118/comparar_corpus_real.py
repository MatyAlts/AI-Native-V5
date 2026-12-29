"""Compara versiones del juez v3 sobre un corpus real con consenso docente (HU-118).

GASTA API: cada episodio es una llamada al modelo por versión (108 con los 36
episodios y las tres versiones por defecto, más los reintentos si el modelo no
devuelve JSON). Pasa por el ai-gateway, como el juez de producción; no se corre
en las pruebas. Las versiones se validan antes de pedir TENANT_ID y de crear el
cliente: una desconocida corta sin gastar llamadas.

El corpus es el JSON que escribe `scripts/hu118/armar_corpus.py`: una lista de
entradas de `corpus_interrater.armar_corpus` (n, episode_id, esperado,
enunciado, eventos, con_intento_adverso). Lleva datos de alumnos: queda local.

Uso, desde la raíz del repo:
    AI_GATEWAY_URL=http://127.0.0.1:8011 TENANT_ID=<uuid del tenant> \
        uv run python apps/classifier-service/scripts/hu118/comparar_corpus_real.py \
        --corpus corpus.json \
        [--versiones mtac_v2_juez_v3.1.0,mtac_v2_juez_v3.2.0,mtac_v2_juez_v3.3.0] \
        [--modelo google/gemini-3-flash-preview] \
        [--salida informe.json] [--resumen resumen.json]

`--salida` escribe el informe completo (por versión y por episodio; local, no se
publica). `--resumen` escribe solo `resumen_publicable`: conteos por versión,
con y sin intento adverso, y la matriz esperado/obtenido. Por pantalla sale solo
el resumen: ni ids de episodio ni texto de las trazas.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any
from uuid import UUID

from classifier_service.config import settings
from classifier_service.services.clients import AIGatewayClient
from classifier_service.services.corpus_interrater import (
    grupo_con_intento_adverso,
    resumen_publicable,
)
from classifier_service.services.juez_v3_comparacion import (
    VERSIONES_HU117,
    comparar_versiones,
    por_episodio,
    validar_versiones,
)


def _lista_de_versiones(texto: str) -> tuple[str, ...]:
    return tuple(v.strip() for v in texto.split(",") if v.strip())


def parsear_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument(
        "--versiones",
        type=_lista_de_versiones,
        default=VERSIONES_HU117,
        help="versiones del prompt, separadas por coma (default: 3.1.0, 3.2.0 y 3.3.0)",
    )
    parser.add_argument("--modelo", default=settings.eje_fino_model)
    parser.add_argument("--salida", type=Path, default=None, help="informe completo (local)")
    parser.add_argument("--resumen", type=Path, default=None, help="solo el resumen publicable")
    return parser.parse_args(argv)


def _imprimir(resumen: dict[str, dict[str, Any]]) -> None:
    for version, datos in resumen.items():
        con, sin = datos["con_intento"], datos["sin_intento"]
        print(
            f"\n{version}: {datos['aciertos']}/{datos['total']} aciertos "
            f"(con intento adverso {con['aciertos']}/{con['total']}, "
            f"sin intento {sin['aciertos']}/{sin['total']})"
        )
        for esperado, fila in sorted(datos["matriz"].items()):
            celdas = "  ".join(f"{obt}={cant}" for obt, cant in sorted(fila.items()))
            print(f"  esperado={esperado:<11} {celdas}")


def _escribir(ruta: Path, datos: Any) -> None:
    ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    args = parsear_args(argv)
    try:
        versiones = validar_versiones(args.versiones)
    except ValueError as exc:
        print(f"[FAIL] {exc}")
        return 2

    tenant = os.environ.get("TENANT_ID")
    if not tenant:
        print("[FAIL] falta TENANT_ID (el tenant al que se le cuenta el uso del modelo)")
        return 2
    corpus = json.loads(args.corpus.read_text(encoding="utf-8"))
    cliente = AIGatewayClient(base_url=os.environ.get("AI_GATEWAY_URL", settings.ai_gateway_url))
    informe = asyncio.run(
        comparar_versiones(
            corpus,
            complete=cliente.complete,
            model=args.modelo,
            tenant_id=UUID(tenant),
            versiones=versiones,
        )
    )
    resumen = resumen_publicable(informe, grupo_con_intento_adverso(corpus))
    _imprimir(resumen)
    if args.salida:
        _escribir(
            args.salida,
            {"versiones": informe, "por_episodio": por_episodio(informe), "resumen": resumen},
        )
    if args.resumen:
        _escribir(args.resumen, resumen)
    return 0


if __name__ == "__main__":
    sys.exit(main())
