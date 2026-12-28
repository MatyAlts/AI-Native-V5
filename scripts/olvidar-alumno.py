"""Ejecuta el derecho al olvido de un alumno del piloto (incidente I06).

Procedimiento completo, paso a paso: `docs/pilot/runbook.md`, seccion I06.

UNA CONEXION POR BASE
---------------------

Los datos de un alumno estan en bases distintas y entre bases no hay joins ni
transaccion comun. Cada paso corre contra la base donde vive su tabla:

  academic_main   borra el perfil (nombre y email), rota el pseudonimo en
                  inscripciones, declaraciones, instrumentos, pedidos de ayuda,
                  entregas y auditoria, borra el codigo entregado y vacia las
                  devoluciones (correcciones, calificaciones, PDF del storage).
  ctr_store       rota el pseudonimo en `episodes`. `events` NO se toca: es
                  append-only (ADR-010) y sus hashes quedan intactos.
  classifier_db   solo lectura: cuenta las clasificaciones que quedan disociadas.
  content_db      solo lectura: avisa si la cuenta subio materiales.

El inventario tabla por tabla y las sentencias viven en
`platform_ops.privacy` (`INVENTARIO_OLVIDO`, `PASOS_OLVIDO`).

CREDENCIALES (variables propias de este script, una por base)
-------------------------------------------------------------

  OLVIDO_ACADEMIC_DB_URL     obligatoria. Lee, actualiza y borra en academic_main.
  OLVIDO_CTR_DB_URL          obligatoria. Lee `episodes`, `events` y
                             `dead_letters`; actualiza `episodes`.
  OLVIDO_CLASSIFIER_DB_URL   opcional. Solo lee `classifications`.
  OLVIDO_CONTENT_DB_URL      opcional. Solo lee `materiales`.

Es una operacion administrativa: se corre con la credencial de quien opera la
base (la de migracion de cada una), no con la de un servicio. El script fija
`app.current_tenant` y ademas filtra por tenant en cada sentencia, asi que
funciona igual con un rol sujeto a RLS que con uno que lo saltea.

Para borrar los PDF de devolucion necesita ademas el entorno de storage del
evaluation-service (`STORAGE` y las variables del bucket `S3_BUCKET_CORRECCIONES`).

USO
---

    # En seco (default): cuenta que haria, no escribe nada.
    uv run python scripts/olvidar-alumno.py <student_pseudonym> <tenant_id>

    # De verdad:
    uv run python scripts/olvidar-alumno.py <student_pseudonym> <tenant_id> --confirmar

    # Retomar una corrida que fallo en una base, con el MISMO pseudonimo nuevo
    # que imprimio la corrida anterior:
    uv run python scripts/olvidar-alumno.py <student_pseudonym> <tenant_id> \\
        --confirmar --nuevo-seudonimo <uuid>

Codigos de salida: 0 completo (o corrida en seco sin errores), 1 incompleto
(una base fallo o queda algo por cerrar a mano), 2 uso incorrecto, 3 falta
configuracion o no se pudo conectar.

Verificar la identidad del solicitante ANTES de correrlo. El script no puede.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from collections.abc import Callable
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

_RAIZ = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(_RAIZ, "apps", "evaluation-service", "src"))
sys.path.insert(0, os.path.join(_RAIZ, "packages", "platform-ops", "src"))

from platform_ops.privacy import (
    BASE_ACADEMIC,
    BASE_CLASSIFIER,
    BASE_CONTENT,
    BASE_CTR,
    BASES_OBLIGATORIAS,
    FUERA_DE_LAS_BASES,
    ORDEN_BASES,
    FuenteDeBase,
    FuenteSQL,
    InformeOlvido,
    olvidar_alumno,
    olvidar_correccion_asistida,
)

VARIABLES = {
    BASE_ACADEMIC: "OLVIDO_ACADEMIC_DB_URL",
    BASE_CTR: "OLVIDO_CTR_DB_URL",
    BASE_CLASSIFIER: "OLVIDO_CLASSIFIER_DB_URL",
    BASE_CONTENT: "OLVIDO_CONTENT_DB_URL",
}


def paso_correccion(tenant_id: UUID) -> Callable[..., Any]:
    """El paso de `academic_main` que no es SQL puro: la correccion asistida.

    Delega en `OlvidoCorreccionAdapter` (evaluation-service), que ya sabe la
    asimetria: el codigo y el PDF se BORRAN, la fila de la correccion se vacia
    y la entrega se rota. En seco solo lista: no toca el storage.
    """

    async def paso(
        db: Any, original: UUID, nuevo: UUID, confirmar: bool
    ) -> tuple[dict[str, int], list[str]]:
        from evaluation_service.services.olvido import OlvidoCorreccionAdapter

        adaptador = OlvidoCorreccionAdapter(db, tenant_id)
        if not confirmar:
            correcciones = await adaptador.list_correcciones_by_student(original)
            externos = [
                str(c["external_entrega_id"]) for c in correcciones if c.get("external_entrega_id")
            ]
            con_pdf = sum(1 for c in correcciones if c.get("pdf_storage_key"))
            return {"pdfs_borrados": con_pdf}, _pendientes_externos(externos, None)

        out = await olvidar_correccion_asistida(original, nuevo, adaptador)
        conteos = {
            "artefactos_borrados": int(out["artefactos_borrados"]),
            "entregas_rotadas": int(out["correcciones_rotadas"]),
            "pdfs_borrados": int(out["pdfs_borrados"]),
        }
        pendientes = [f"PDF sin borrar del storage: {k}" for k in out["pdfs_con_error"]]
        pendientes += _pendientes_externos(out["ids_externos_a_borrar"], out["borrado_externo_ok"])
        return conteos, pendientes

    return paso


def _pendientes_externos(ids: list[str], borrado_ok: bool | None) -> list[str]:
    """La copia que quedo en Active-IA: no exponen borrado por alumno."""
    if not ids or borrado_ok is True:
        return []
    return [f"copia en Active-IA sin borrar, entrega {i}: borrarla desde su panel" for i in ids]


def armar_fuentes(
    tenant_id: UUID, urls: dict[str, str | None]
) -> tuple[dict[str, FuenteDeBase | None], list[AsyncEngine]]:
    """Una `FuenteSQL` por base con URL cargada. Las que faltan quedan en `None`."""
    fuentes: dict[str, FuenteDeBase | None] = {}
    engines: list[AsyncEngine] = []
    for base in ORDEN_BASES:
        url = urls.get(base)
        if not url:
            fuentes[base] = None
            continue
        engine = create_async_engine(url)
        engines.append(engine)
        fuentes[base] = FuenteSQL(
            base,
            async_sessionmaker(engine, expire_on_commit=False),
            tenant_id,
            extra=paso_correccion(tenant_id) if base == BASE_ACADEMIC else None,
        )
    return fuentes, engines


async def probar_conexiones(engines: list[AsyncEngine]) -> list[str]:
    """Bases a las que no se pudo entrar. Se prueba TODO antes de escribir algo."""
    caidas: list[str] = []
    for engine in engines:
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception as exc:
            caidas.append(f"{engine.url.database}: {type(exc).__name__}")
    return caidas


def imprimir(informe: InformeOlvido) -> None:
    """El informe, en ASCII (la consola de Windows no imprime otra cosa)."""
    raya = "=" * 72
    print(raya)
    print(f"OLVIDO DE {informe.original}")
    print(raya)
    print(
        f"  modo             : {'CONFIRMADO' if informe.confirmado else 'EN SECO (no se escribio nada)'}"
    )
    print(f"  pseudonimo nuevo : {informe.nuevo}")
    print(f"  ejecutado        : {informe.performed_at.isoformat()}")

    for base in informe.bases:
        print(f"\n  [{base.base}] {base.estado.upper()}")
        if base.estado == "sin_verificar":
            print(f"      no se cargo {VARIABLES[base.base]}: en esta base no se escribe nada,")
            print("      pero sus conteos no se verificaron.")
        if base.error:
            print(f"      ERROR: {base.error}")
            print("      Esta base quedo como estaba (su transaccion se descarto).")
        for clave, n in base.conteos.items():
            print(f"      {clave:<42}: {n}")
        for aviso in base.avisos:
            print(f"      [AVISO] {aviso}")
        for pendiente in base.pendientes:
            print(f"      [PENDIENTE] {pendiente}")

    print("\n  Lo que este procedimiento NO alcanza (cerrarlo por fuera):")
    for limite in FUERA_DE_LAS_BASES:
        print(f"    - {limite}")

    print()
    if informe.sin_datos:
        print("  [AVISO] No se encontro nada para ese pseudonimo en ese tenant.")
        print(
            "          Revisar que los dos esten bien escritos antes de dar el pedido por cumplido."
        )
    if informe.bases_con_fallo:
        print(f"  [FALLO] Bases que fallaron: {', '.join(informe.bases_con_fallo)}")
        print("          Para retomar, volver a correr con el MISMO pseudonimo nuevo:")
        print(f"            --nuevo-seudonimo {informe.nuevo}")
    if not informe.confirmado:
        print("  ESTADO: EN SECO. Para ejecutar, repetir con --confirmar")
    else:
        print("  ESTADO: " + ("completo" if informe.completo else "INCOMPLETO - leer arriba"))
        print(f"  Guardar el pseudonimo nuevo en el acta del pedido: {informe.nuevo}")
    print(raya)


def codigo_de_salida(informe: InformeOlvido) -> int:
    if informe.bases_con_fallo:
        return 1
    if informe.confirmado and not informe.completo:
        return 1
    return 0


def leer_argumentos(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="olvidar-alumno.py",
        description="Derecho al olvido de un alumno. Sin --confirmar no escribe nada.",
    )
    parser.add_argument("student_pseudonym", type=UUID)
    parser.add_argument("tenant_id", type=UUID)
    parser.add_argument("--confirmar", action="store_true", help="escribir de verdad")
    parser.add_argument("--dry-run", action="store_true", help="en seco (es el default)")
    parser.add_argument(
        "--nuevo-seudonimo",
        type=UUID,
        default=None,
        help="para retomar: el pseudonimo nuevo que imprimio la corrida anterior",
    )
    args = parser.parse_args(argv)
    if args.confirmar and args.dry_run:
        parser.error("--confirmar y --dry-run no van juntos")
    if args.nuevo_seudonimo is not None and args.nuevo_seudonimo.version != 4:
        # Los pseudonimos de alumnos reales son uuid5 (derivados de su cuenta);
        # el que genera este script es uuid4. Uno que no es v4 es un error de tipeo
        # o el pseudonimo de otra persona.
        parser.error("--nuevo-seudonimo tiene que ser el uuid que imprimio una corrida anterior")
    return args


async def main(argv: list[str]) -> int:
    try:
        args = leer_argumentos(argv)
    except SystemExit as salida:
        return 0 if salida.code == 0 else 2

    urls = {base: os.environ.get(var) for base, var in VARIABLES.items()}
    faltan = sorted(VARIABLES[b] for b in BASES_OBLIGATORIAS if not urls[b])
    if faltan:
        print(f"ERROR: faltan variables de entorno: {', '.join(faltan)}", file=sys.stderr)
        return 3

    fuentes, engines = armar_fuentes(args.tenant_id, urls)
    try:
        caidas = await probar_conexiones(engines)
        if caidas:
            print("ERROR: no se pudo entrar a una base. No se escribio nada.", file=sys.stderr)
            for caida in caidas:
                print(f"  - {caida}", file=sys.stderr)
            return 3
        informe = await olvidar_alumno(
            args.student_pseudonym,
            fuentes,
            nuevo=args.nuevo_seudonimo or uuid4(),
            confirmar=args.confirmar,
        )
    finally:
        for engine in engines:
            await engine.dispose()

    imprimir(informe)
    return codigo_de_salida(informe)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(sys.argv[1:])))
