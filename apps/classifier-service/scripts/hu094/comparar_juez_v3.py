"""Compara el juez v3.1.0 con el v3.2.0 sobre los 12 episodios de la corrida 08 (HU-094).

GASTA API: cada episodio es una llamada al modelo por versión (24 en total,
más los reintentos si el modelo no devuelve JSON). Pasa por el ai-gateway, como
el juez de producción; no se corre en las pruebas (allí `comparar_versiones`
recibe un modelo falso).

Uso, desde la raíz del repo:
    AI_GATEWAY_URL=http://127.0.0.1:8011 TENANT_ID=<uuid del tenant> \
        uv run python apps/classifier-service/scripts/hu094/comparar_juez_v3.py \
        [--modelo google/gemini-3-flash-preview] [--salida informe.json]

Imprime, por versión, los aciertos sobre 12 y una línea por episodio
(esperado, obtenido, crudo del modelo, estado, citas copiadas de los ejemplos).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from uuid import UUID

from classifier_service.config import settings
from classifier_service.services.clients import AIGatewayClient
from classifier_service.services.juez_v3_comparacion import (
    VERSIONES_POR_DEFECTO,
    cargar_episodios,
    comparar_versiones,
)

DATOS = Path(__file__).with_name("corrida08.json")


async def _main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--modelo", default=settings.eje_fino_model)
    parser.add_argument("--datos", type=Path, default=DATOS)
    parser.add_argument("--salida", type=Path, default=None)
    args = parser.parse_args()

    tenant = os.environ.get("TENANT_ID")
    if not tenant:
        print("[FAIL] falta TENANT_ID (el tenant al que se le cuenta el uso del modelo)")
        return 2
    cliente = AIGatewayClient(base_url=os.environ.get("AI_GATEWAY_URL", settings.ai_gateway_url))
    informe = await comparar_versiones(
        cargar_episodios(args.datos),
        complete=cliente.complete,
        model=args.modelo,
        tenant_id=UUID(tenant),
        versiones=VERSIONES_POR_DEFECTO,
    )
    for version, datos in informe.items():
        print(f"\n{version}: {datos['aciertos']}/{datos['total']} aciertos")
        for d in datos["detalle"]:
            marca = "[OK]  " if d["acierto"] else "[FAIL]"
            citas = (
                f" citas de ejemplos: {d['citas_de_ejemplos']}" if d["citas_de_ejemplos"] else ""
            )
            print(
                f"  {marca} {d['n']:>2} esperado={d['esperado']:<11} obtenido={d['obtenido']} "
                f"crudo={d['crudo']} estado={d['estado']}{citas}"
            )
    if args.salida:
        args.salida.write_text(json.dumps(informe, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(_main()))
