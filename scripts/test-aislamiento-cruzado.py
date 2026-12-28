#!/usr/bin/env python3
"""Prueba, con roles de aplicacion sin privilegios, el aislamiento por tenant.

Para cada tabla con ``tenant_id`` de las cuatro bases:
  1. se siembran filas de dos tenants (A y B) con una conexion administrativa;
  2. con el rol de aplicacion y SIN ``app.current_tenant`` no se ve ninguna fila
     (o la consulta falla: ambas cosas dejan los datos cerrados);
  3. con el tenant A solo se ven filas de A, y con B solo de B;
  4. un ``INSERT`` con tenant ajeno es rechazado por la policy;
  5. con las variables de sesion que abren policies adicionales
     (``VARIABLES_QUE_ABREN``) prendidas dentro del tenant A, las filas de B
     siguen sin verse en toda tabla que no este en ``TABLAS_ABIERTAS_POR_VARIABLE``,
     y el ``INSERT`` con tenant ajeno sigue sin entrar en todas (ADR-067).
Ademas, el rol de una base no puede conectarse a las otras tres.

ATENCION: siembra filas y elimina restricciones CHECK de las tablas para poder
insertar datos de relleno. Solo se debe usar contra bases descartables (las del
job de CI); por eso exige ``AISLAMIENTO_BASE_DESCARTABLE=1``.

Variables (todas obligatorias):
  ACADEMIC_DB_URL, CTR_DB_URL, CLASSIFIER_DB_URL, CONTENT_DB_URL
      URLs de los roles de aplicacion (postgresql+asyncpg://...).
  ACADEMIC_ADMIN_URL, CTR_ADMIN_URL, CLASSIFIER_ADMIN_URL, CONTENT_ADMIN_URL
      URLs administrativas, solo para sembrar.

Exit code: 0 todo en orden; 1 alguna comprobacion fallo; 2 falta configuracion
o no se pudo conectar.
"""

from __future__ import annotations

import asyncio
import os
import sys

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine

TENANT_A = "aaaaaaaa-0000-4000-8000-00000000000a"
TENANT_B = "bbbbbbbb-0000-4000-8000-00000000000b"

# Variables de sesion que hoy habilitan una policy permisiva adicional, con el
# valor que la habilita, y las unicas tablas donde eso abre LECTURA entre
# tenants (ADR-067; las mismas policies estan en POLITICAS_ADICIONALES de
# scripts/check-rls.py). Una tabla nueva que se abra con estas variables hace
# fallar el paso 5: antes de sumarla aca hay que leer el ADR.
VARIABLES_QUE_ABREN = {
    "app.user_roles": "superadmin",
    "app.reconciliador": "on",
}
TABLAS_ABIERTAS_POR_VARIABLE = frozenset({"universidades", "correcciones_ia"})

BASES = {
    "academic_main": ("ACADEMIC_DB_URL", "ACADEMIC_ADMIN_URL"),
    "ctr_store": ("CTR_DB_URL", "CTR_ADMIN_URL"),
    "classifier_db": ("CLASSIFIER_DB_URL", "CLASSIFIER_ADMIN_URL"),
    "content_db": ("CONTENT_DB_URL", "CONTENT_ADMIN_URL"),
}


def q(identificador: str) -> str:
    return '"' + identificador.replace('"', '""') + '"'


_NUMERICOS = ("integer", "bigint", "smallint", "double precision", "real")
_RELLENOS_FIJOS = {
    "uuid": "gen_random_uuid()",
    "text": "md5(random()::text)",
    "citext": "md5(random()::text)",
    "name": "md5(random()::text)",
    "boolean": "false",
    "jsonb": "'{}'",
    "json": "'{}'",
    "bytea": "'\\x00'",
    "interval": "'0'",
}


def literal_de_relleno(tipo: str, es_enum: bool, etiqueta_enum: str | None) -> str:
    """Valor SQL valido para una columna NOT NULL del tipo dado (solo para sembrar)."""
    t = tipo.lower()
    if es_enum:
        return "'" + (etiqueta_enum or "").replace("'", "''") + "'"
    if t.endswith("[]"):
        return "'{}'"
    relleno = _RELLENOS_FIJOS.get(t)
    if relleno is None:
        relleno = _relleno_por_familia(t)
    return relleno


def _relleno_por_familia(t: str) -> str:
    if t.startswith(("character varying", "character(", "varchar", "char(")):
        largo = int(t.split("(")[1].split(")", maxsplit=1)[0]) if "(" in t else 32
        return f"substr(md5(random()::text), 1, {min(max(largo, 1), 32)})"
    if t in _NUMERICOS or t.startswith("numeric"):
        return "0"
    if t.startswith(("timestamp", "date", "time")):
        return "now()"
    if t.startswith("vector("):
        n = int(t.split("(")[1].split(")", maxsplit=1)[0])
        return f"('[' || repeat('0,', {n - 1}) || '0]')::vector"
    return "NULL"


async def tablas_con_tenant(conn: AsyncConnection) -> list[str]:
    res = await conn.exec_driver_sql(
        "SELECT DISTINCT c.table_name FROM information_schema.columns c "
        "JOIN pg_class r ON r.relname = c.table_name AND r.relkind = 'r' "
        "AND r.relnamespace = 'public'::regnamespace "
        "WHERE c.column_name = 'tenant_id' AND c.table_schema = 'public' ORDER BY 1"
    )
    return [r[0] for r in res]


async def insert_para(conn: AsyncConnection, tabla: str, tenant: str) -> str | None:
    """Arma un INSERT con valores de relleno para las columnas obligatorias."""
    cols = await conn.execute(
        text(
            "SELECT a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull, "
            "a.atthasdef, t.typtype = 'e', "
            "(SELECT e.enumlabel FROM pg_enum e WHERE e.enumtypid = a.atttypid "
            " ORDER BY e.enumsortorder LIMIT 1) "
            "FROM pg_attribute a JOIN pg_type t ON t.oid = a.atttypid "
            "WHERE a.attrelid = ('public.' || quote_ident(:tabla))::regclass "
            "AND a.attnum > 0 AND NOT a.attisdropped AND a.attgenerated = '' "
            "ORDER BY a.attnum"
        ),
        {"tabla": tabla},
    )
    nombres: list[str] = []
    valores: list[str] = []
    for nombre, tipo, notnull, tiene_def, es_enum, etiqueta in cols:
        if nombre == "tenant_id":
            nombres.append(q(nombre))
            valores.append(f"'{tenant}'::{tipo}")
        elif notnull and not tiene_def:
            nombres.append(q(nombre))
            valores.append(literal_de_relleno(tipo, es_enum, etiqueta))
    if not nombres:
        return None
    return f"INSERT INTO {q(tabla)} ({', '.join(nombres)}) VALUES ({', '.join(valores)})"


async def sembrar(base: str, admin_url: str) -> dict[str, bool]:
    """Siembra una fila por tenant en cada tabla. Devuelve {tabla: sembrada}."""
    engine = create_async_engine(admin_url)
    sembradas: dict[str, bool] = {}
    try:
        async with engine.connect() as conn:
            # Sin FK ni triggers: solo importa el contenido de tenant_id.
            await conn.exec_driver_sql("SET session_replication_role = replica")
            for tabla in await tablas_con_tenant(conn):
                # Los datos de relleno no cumplen las CHECK de negocio; en una
                # base descartable se quitan para poder sembrar.
                checks = await conn.execute(
                    text(
                        "SELECT conname FROM pg_constraint WHERE contype = 'c' "
                        "AND conrelid = ('public.' || quote_ident(:tabla))::regclass"
                    ),
                    {"tabla": tabla},
                )
                for (conname,) in list(checks):
                    await conn.exec_driver_sql(
                        f"ALTER TABLE {q(tabla)} DROP CONSTRAINT {q(conname)}"
                    )
                ok = True
                for tenant in (TENANT_A, TENANT_B):
                    sentencia = await insert_para(conn, tabla, tenant)
                    if sentencia is None:
                        ok = False
                        break
                    sp = await conn.begin_nested()
                    try:
                        await conn.exec_driver_sql(sentencia)
                        await sp.commit()
                    except Exception:
                        await sp.rollback()
                        ok = False
                        break
                sembradas[tabla] = ok
            await conn.commit()
    finally:
        await engine.dispose()
    return sembradas


async def en_tenant(conn: AsyncConnection, tenant: str | None) -> None:
    if tenant is not None:
        await conn.execute(text("SELECT set_config('app.current_tenant', :t, true)"), {"t": tenant})


async def contar(conn: AsyncConnection, tabla: str, filtro: str = "") -> int:
    res = await conn.exec_driver_sql(f"SELECT count(*) FROM {q(tabla)} {filtro}")
    return int(res.scalar_one())


async def probar_base(base: str, url: str, sembradas: dict[str, bool]) -> list[str]:
    fallas: list[str] = []
    engine = create_async_engine(url)
    try:
        async with engine.connect() as conn:
            tablas = await tablas_con_tenant(conn)
            await conn.rollback()
            for tabla in tablas:
                # 2. Sin tenant: 0 filas, o error (cerrado).
                try:
                    n = await contar(conn, tabla)
                    if n != 0:
                        fallas.append(f"{base}.{tabla}: sin tenant de sesion se ven {n} fila(s)")
                except Exception:
                    pass
                await conn.rollback()
                # 3. Con A y con B: solo filas propias.
                for propio in (TENANT_A, TENANT_B):
                    try:
                        await en_tenant(conn, propio)
                        fuera = await contar(conn, tabla, f"WHERE tenant_id <> '{propio}'")
                        if fuera:
                            fallas.append(
                                f"{base}.{tabla}: con tenant {propio[:8]} se ven {fuera} fila(s) de otros"
                            )
                        if sembradas.get(tabla):
                            propias = await contar(conn, tabla, f"WHERE tenant_id = '{propio}'")
                            if propias == 0:
                                fallas.append(
                                    f"{base}.{tabla}: con tenant {propio[:8]} no se ven sus filas sembradas"
                                )
                    except Exception as e:
                        fallas.append(
                            f"{base}.{tabla}: consulta con tenant fallo: {type(e).__name__}"
                        )
                    await conn.rollback()
                # 4. INSERT con tenant ajeno: lo rechaza la policy.
                sentencia = await insert_para(conn, tabla, TENANT_B)
                await conn.rollback()
                if sentencia is None:
                    continue
                try:
                    await en_tenant(conn, TENANT_A)
                    await conn.exec_driver_sql(sentencia)
                    fallas.append(f"{base}.{tabla}: se pudo insertar con el tenant de otro")
                except Exception as e:
                    # Un trigger propio de la tabla puede rechazar antes que la
                    # policy; igual el INSERT ajeno no entra.
                    if "row-level security" not in str(e) and "RaiseError" not in str(e):
                        fallas.append(
                            f"{base}.{tabla}: el INSERT ajeno fallo por otra causa, no por la policy"
                        )
                await conn.rollback()
    finally:
        await engine.dispose()
    return fallas


async def abrir_variables(conn: AsyncConnection) -> None:
    for nombre, valor in VARIABLES_QUE_ABREN.items():
        await conn.execute(text("SELECT set_config(:n, :v, true)"), {"n": nombre, "v": valor})


async def probar_variables_de_sesion(base: str, url: str) -> list[str]:
    """Paso 5: las variables que abren policies no abren nada mas que lo declarado."""
    fallas: list[str] = []
    engine = create_async_engine(url)
    try:
        async with engine.connect() as conn:
            tablas = await tablas_con_tenant(conn)
            await conn.rollback()
            for tabla in tablas:
                if tabla not in TABLAS_ABIERTAS_POR_VARIABLE:
                    try:
                        await en_tenant(conn, TENANT_A)
                        await abrir_variables(conn)
                        fuera = await contar(conn, tabla, f"WHERE tenant_id <> '{TENANT_A}'")
                        if fuera:
                            fallas.append(
                                f"{base}.{tabla}: con las variables de sesion prendidas se ven "
                                f"{fuera} fila(s) de otro tenant y la tabla no esta declarada"
                            )
                    except Exception as e:
                        fallas.append(
                            f"{base}.{tabla}: consulta con variables de sesion fallo: "
                            f"{type(e).__name__}"
                        )
                    await conn.rollback()
                # Las policies adicionales son de lectura: escribir con el
                # tenant de otro no entra, tampoco en las tablas declaradas.
                sentencia = await insert_para(conn, tabla, TENANT_B)
                await conn.rollback()
                if sentencia is None:
                    continue
                try:
                    await en_tenant(conn, TENANT_A)
                    await abrir_variables(conn)
                    await conn.exec_driver_sql(sentencia)
                    fallas.append(
                        f"{base}.{tabla}: con las variables de sesion prendidas se pudo "
                        "insertar con el tenant de otro"
                    )
                except Exception:
                    pass
                await conn.rollback()
    finally:
        await engine.dispose()
    return fallas


async def probar_conexion_cruzada(urls: dict[str, str]) -> list[str]:
    fallas: list[str] = []
    for base, url in urls.items():
        for otra in urls:
            if otra == base:
                continue
            destino = make_url(url).set(database=otra)
            engine = create_async_engine(destino)
            try:
                async with engine.connect():
                    fallas.append(f"el rol de {base} puede conectarse a {otra}")
            except Exception:
                pass
            finally:
                await engine.dispose()
    return fallas


async def main() -> int:
    if os.environ.get("AISLAMIENTO_BASE_DESCARTABLE") != "1":
        print(
            "ERROR: este script siembra y altera tablas; exige "
            "AISLAMIENTO_BASE_DESCARTABLE=1 (solo bases descartables)",
            file=sys.stderr,
        )
        return 2
    faltan = [v for par in BASES.values() for v in par if not os.environ.get(v)]
    if faltan:
        print("ERROR: faltan variables: " + ", ".join(faltan), file=sys.stderr)
        return 2
    fallas: list[str] = []
    urls = {b: os.environ[par[0]] for b, par in BASES.items()}
    try:
        for base, (var_app, var_admin) in BASES.items():
            sembradas = await sembrar(base, os.environ[var_admin])
            sin = sorted(t for t, ok in sembradas.items() if not ok)
            print(
                f"[INFO] {base}: {len(sembradas) - len(sin)}/{len(sembradas)} tablas sembradas"
                + (f"; sin sembrar: {', '.join(sin)}" if sin else "")
            )
            fallas.extend(await probar_base(base, os.environ[var_app], sembradas))
            fallas.extend(await probar_variables_de_sesion(base, os.environ[var_app]))
        fallas.extend(await probar_conexion_cruzada(urls))
    except Exception as e:
        print(f"ERROR de conexion: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    if fallas:
        print("[FAIL] Aislamiento por tenant:")
        for f in fallas:
            print(f"  {f}")
        return 1
    print("[OK] Aislamiento por tenant verificado en las cuatro bases")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
