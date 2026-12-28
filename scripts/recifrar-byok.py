"""Pasa las keys BYOK guardadas al formato de cifrado con datos asociados.

Que es
------
Desde ANV5-CRYPTO-001 cada key de `byok_keys` se cifra atada a su fila
(datos asociados `tenant_id|key_id|provider`). Las keys guardadas antes siguen
leyendose, pero sin esa atadura, y el ai-gateway deja un aviso
`byok_formato_viejo` en el log cada vez que resuelve una. Este script las
vuelve a cifrar con la MISMA master key, en el formato nuevo. No cambia el
secreto del proveedor, ni el id, ni el `fingerprint_last4`.

No hace falta correrlo para desplegar. Rotar una key desde el panel hace lo
mismo para esa key.

Ejecucion (desde la raiz del repo, con el entorno del ai-gateway)
-----------------------------------------------------------------
Lee `ACADEMIC_DB_URL` y `BYOK_MASTER_KEY` igual que el servicio. La tabla tiene
RLS forzado, asi que hay que decirle sobre que tenants trabajar.

    # Solo cuenta, no escribe (es el default)
    uv run python scripts/recifrar-byok.py --tenant-id <uuid> [--tenant-id <uuid> ...]

    # Escribe
    uv run python scripts/recifrar-byok.py --tenant-id <uuid> --aplicar

Idempotente: una key que ya esta en el formato nuevo no se toca, asi que
correrlo dos veces no escribe la segunda vez. Sale con codigo 1 si alguna key
no descifro (esa hay que rotarla a mano). Nunca imprime valores.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from uuid import UUID


async def _correr(tenants: list[UUID], dry_run: bool) -> int:
    from ai_gateway.services.byok import recifrar_catalogo

    con_error = 0
    for tenant_id in tenants:
        cuenta = await recifrar_catalogo(tenant_id, dry_run=dry_run)
        verbo = "se recifrarian" if dry_run else "recifradas"
        print(
            f"tenant={tenant_id} ya_nuevas={cuenta['ya_nuevas']} "
            f"{verbo}={cuenta['recifradas']} sin_valor={cuenta['sin_valor']} "
            f"con_error={cuenta['con_error']}"
        )
        con_error += cuenta["con_error"]
    if dry_run:
        print("[OK] dry-run: no se escribio nada. Agregar --aplicar para escribir.")
    if con_error:
        print(f"[FAIL] {con_error} key(s) no descifraron: rotarlas a mano.")
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--tenant-id",
        action="append",
        required=True,
        type=UUID,
        help="Tenant a procesar. Se puede repetir.",
    )
    grupo = parser.add_mutually_exclusive_group()
    grupo.add_argument(
        "--dry-run",
        action="store_true",
        help="Solo cuenta, no escribe. Es el comportamiento por defecto.",
    )
    grupo.add_argument("--aplicar", action="store_true", help="Escribe los cambios.")
    args = parser.parse_args()
    try:
        return asyncio.run(_correr(args.tenant_id, dry_run=not args.aplicar))
    except ValueError as exc:
        print(f"[FAIL] {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
