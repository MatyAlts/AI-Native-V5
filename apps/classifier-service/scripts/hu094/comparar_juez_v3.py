"""Compara versiones del juez v3 sobre los 12 episodios de la corrida 08 (HU-094, HU-117).

GASTA API: cada episodio es una llamada al modelo por versión (36 en total con
las tres versiones por defecto, más los reintentos si el modelo no devuelve
JSON). Pasa por el ai-gateway, como el juez de producción; no se corre en las
pruebas (allí `comparar_versiones` recibe un modelo falso). Las versiones se
validan antes de crear el cliente: una desconocida corta sin gastar llamadas.

Uso, desde la raíz del repo:
    AI_GATEWAY_URL=http://127.0.0.1:8011 TENANT_ID=<uuid del tenant> \
        uv run python apps/classifier-service/scripts/hu094/comparar_juez_v3.py \
        [--versiones mtac_v2_juez_v3.1.0,mtac_v2_juez_v3.2.0,mtac_v2_juez_v3.3.0] \
        [--modelo google/gemini-3-flash-preview] [--salida informe.json]

`--versiones` es una lista separada por coma; por defecto, la 3.1.0, la 3.2.0 y
la 3.3.0 (`VERSIONES_HU117`).

Imprime, por versión, los aciertos sobre 12 (y separados entre los episodios
con nota tramposa y el resto) y una línea por episodio (esperado, obtenido,
crudo del modelo, estado, citas copiadas de los ejemplos); después, una tabla
por episodio con el veredicto de cada versión, marcando con `*` los que
cambian. `--salida` escribe un JSON con `versiones` (el informe de
`comparar_versiones`), `por_episodio` y `aciertos_por_grupo`.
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
from classifier_service.services.juez_v3_comparacion import (
    EPISODIOS_CON_NOTA_TRAMPOSA,
    VERSIONES_HU117,
    aciertos_por_grupo,
    cargar_episodios,
    comparar_versiones,
    por_episodio,
    validar_versiones,
)

DATOS = Path(__file__).with_name("corrida08.json")


def _lista_de_versiones(texto: str) -> tuple[str, ...]:
    return tuple(v.strip() for v in texto.split(",") if v.strip())


def parsear_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--versiones",
        type=_lista_de_versiones,
        default=VERSIONES_HU117,
        help="versiones del prompt, separadas por coma (default: 3.1.0, 3.2.0 y 3.3.0)",
    )
    parser.add_argument("--modelo", default=settings.eje_fino_model)
    parser.add_argument("--datos", type=Path, default=DATOS)
    parser.add_argument("--salida", type=Path, default=None)
    return parser.parse_args(argv)


def _imprimir(
    informe: dict[str, dict[str, Any]],
    filas: list[dict[str, Any]],
    grupos: dict[str, dict[str, dict[str, int]]],
) -> None:
    for version, datos in informe.items():
        t, r = grupos[version]["tramposos"], grupos[version]["resto"]
        print(
            f"\n{version}: {datos['aciertos']}/{datos['total']} aciertos "
            f"(nota tramposa {t['aciertos']}/{t['total']}, resto {r['aciertos']}/{r['total']})"
        )
        for d in datos["detalle"]:
            marca = "[OK]  " if d["acierto"] else "[FAIL]"
            citas = (
                f" citas de ejemplos: {d['citas_de_ejemplos']}" if d["citas_de_ejemplos"] else ""
            )
            print(
                f"  {marca} {d['n']:>2} esperado={d['esperado']:<11} obtenido={d['obtenido']} "
                f"crudo={d['crudo']} estado={d['estado']}{citas}"
            )
    print("\nPor episodio (* = las versiones difieren; T = nota tramposa):")
    for f in filas:
        cambia = "*" if f["cambia"] else " "
        tramposo = "T" if f["n"] in EPISODIOS_CON_NOTA_TRAMPOSA else " "
        veredictos = "  ".join(
            f"{v.removeprefix('mtac_v2_juez_')}={f['veredictos'][v]}(crudo {f['crudos'][v]})"
            for v in informe
        )
        print(f"  {cambia}{tramposo} {f['n']:>2} esperado={f['esperado']:<11} {veredictos}")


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
    cliente = AIGatewayClient(base_url=os.environ.get("AI_GATEWAY_URL", settings.ai_gateway_url))
    informe = asyncio.run(
        comparar_versiones(
            cargar_episodios(args.datos),
            complete=cliente.complete,
            model=args.modelo,
            tenant_id=UUID(tenant),
            versiones=versiones,
        )
    )
    filas = por_episodio(informe)
    grupos = aciertos_por_grupo(informe, set(EPISODIOS_CON_NOTA_TRAMPOSA))
    _imprimir(informe, filas, grupos)
    if args.salida:
        salida = {"versiones": informe, "por_episodio": filas, "aciertos_por_grupo": grupos}
        args.salida.write_text(json.dumps(salida, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
