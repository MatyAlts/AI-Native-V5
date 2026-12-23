#!/usr/bin/env python3
"""Verifica que cada tabla con tenant_id tenga RLS realmente activo y forzado.

Por cada tabla con columna tenant_id valida (ADR-001):
    1. Existe policy RLS               (pg_policies)
    2. RLS habilitado                  (pg_class.relrowsecurity = true)
    3. RLS forzado para el owner       (pg_class.relforcerowsecurity = true)
    4. La expresion de cada policy es una de las permitidas (ver
       EXPRESIONES_TENANT y POLITICAS_ADICIONALES): una policy que no
       compara tenant_id con el tenant de la sesion no aisla nada.

Verificar solo (1) da falsa confianza: una tabla puede tener policy con RLS
deshabilitado y la policy NUNCA se aplica.

Con ``--runtime`` verifica ademas que el rol con el que se conecta sea un rol
de aplicacion: ni superusuario ni BYPASSRLS (con esos atributos el RLS no
filtra nada y el resultado seria verde sin probar nada). Con ``--strict``
exige que esten definidas las URLs de las cuatro bases.

Usar:
    python scripts/check-rls.py [--runtime] [--strict]

Variables: ACADEMIC_DB_URL, CTR_DB_URL (o CTR_STORE_URL), CLASSIFIER_DB_URL,
CONTENT_DB_URL.

Exit code:
    0 = todo cumple
    1 = al menos una tabla (o el rol, con --runtime) no cumple
    2 = no se pudo conectar a la base, o falta una URL con --strict

El job ``rls-cuatro-bases`` de CI lo corre despues de migrar, conectado con
roles de aplicacion sin privilegios.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import sys

from sqlalchemy.ext.asyncio import create_async_engine

# Formas normalizadas (ver normalizar_expresion) de la expresion que aisla por
# tenant. Las dos primeras son la de apply_tenant_rls y la de migraciones que
# omitieron el segundo argumento de current_setting; la tercera, la de las
# tablas del CTR, que compara como texto.
EXPRESIONES_TENANT = frozenset(
    {
        "tenant_id=current_setting('app.current_tenant',true)::uuid",
        "tenant_id=current_setting('app.current_tenant')::uuid",
        "tenant_id::text=current_setting('app.current_tenant',true)",
    }
)

# Policies permisivas adicionales y declaradas, por (tabla, nombre de policy).
# Se suman con OR a la de tenant; cualquier otra no listada hace fallar el check.
POLITICAS_ADICIONALES = {
    ("universidades", "superadmin_view_all"): (
        "(current_setting('app.user_roles'::text, true) ~~ '%superadmin%'::text)"
    ),
    ("universidades", "user_can_view_own_unis"): (
        "((current_setting('app.current_user_id'::text, true) IS NOT NULL) AND "
        "(current_setting('app.current_user_id'::text, true) <> ''::text) AND "
        "(id IN ( SELECT universidades_for_user.universidad_id FROM "
        "universidades_for_user((current_setting('app.current_user_id'::text, true))"
        "::uuid) universidades_for_user(universidad_id))))"
    ),
    ("correcciones_ia", "correcciones_ia_reconciliador_lectura"): (
        "(current_setting('app.reconciliador'::text, true) = 'on'::text)"
    ),
}


def normalizar_expresion(expr: str | None) -> str:
    """Forma comparable de una expresion de ``pg_policies.qual``/``with_check``.

    Minusculas, sin espacios ni parentesis y sin el cast ``::text`` que
    Postgres agrega al volcar. Las constantes permitidas pasan por la misma
    funcion y se comparan por igualdad exacta, asi que un ``OR true`` o un
    ``IS NOT NULL`` no coinciden.
    """
    if not expr:
        return ""
    limpia = re.sub(r"\s+", "", expr.lower())
    limpia = limpia.replace("::text", "").replace("(", "").replace(")", "")
    return limpia


_TENANT_CANONICAS = frozenset(normalizar_expresion(e) for e in EXPRESIONES_TENANT)
_ADICIONALES_CANONICAS = {k: normalizar_expresion(v) for k, v in POLITICAS_ADICIONALES.items()}


def evaluar_policies(tabla: str, policies: list[tuple[str, str | None, str | None]]) -> list[str]:
    """Devuelve los problemas de las policies de una tabla con tenant_id.

    ``policies`` son tuplas ``(nombre, qual, with_check)``. Debe haber al menos
    una policy de tenant, y toda policy debe ser de tenant o estar declarada.
    """
    problemas: list[str] = []
    hay_tenant = False
    for nombre, qual, with_check in policies:
        q = normalizar_expresion(qual)
        wc = normalizar_expresion(with_check)
        if q in _TENANT_CANONICAS and wc in _TENANT_CANONICAS | {""}:
            hay_tenant = True
            continue
        if _ADICIONALES_CANONICAS.get((tabla, nombre)) == q and wc == "":
            continue
        problemas.append(f"policy '{nombre}' con expresion no permitida: {qual or '(vacia)'}")
    if policies and not hay_tenant:
        problemas.append("ninguna policy compara tenant_id con app.current_tenant")
    return problemas


async def check_database(name: str, dsn: str) -> list[str]:
    """Devuelve issues por cada tabla con tenant_id que no cumpla las 3 condiciones.

    Para cada tabla con columna ``tenant_id`` en el schema ``public`` verifica:
      1. Que exista al menos una policy RLS (``pg_policies``).
      2. Que RLS este HABILITADO (``pg_class.relrowsecurity = true``).
      3. Que RLS este FORZADO (``pg_class.relforcerowsecurity = true``),
         para que el owner de la tabla NO pueda bypassear la policy.

    Una policy sin ``relrowsecurity`` NO se aplica: la tabla queda abierta
    aunque el check viejo (que solo miraba ``pg_policies``) diera verde. Por
    eso las 3 condiciones se evaluan juntas en una sola query autoritativa
    sobre ``pg_class``.
    """
    engine = create_async_engine(dsn)
    try:
        async with engine.connect() as conn:
            result = await conn.exec_driver_sql("""
                WITH tenant_tables AS (
                    SELECT DISTINCT table_name
                    FROM information_schema.columns
                    WHERE column_name = 'tenant_id' AND table_schema = 'public'
                ),
                policy_counts AS (
                    SELECT tablename AS table_name, count(*) AS n_policies
                    FROM pg_policies
                    WHERE schemaname = 'public'
                    GROUP BY tablename
                )
                SELECT
                    t.table_name,
                    COALESCE(c.relrowsecurity, false)      AS rls_enabled,
                    COALESCE(c.relforcerowsecurity, false) AS rls_forced,
                    COALESCE(p.n_policies, 0)              AS n_policies
                FROM tenant_tables t
                LEFT JOIN pg_class c
                    ON c.relname = t.table_name
                    AND c.relkind = 'r'
                    AND c.relnamespace = 'public'::regnamespace
                LEFT JOIN policy_counts p
                    ON p.table_name = t.table_name
                ORDER BY t.table_name
            """)
            rows = list(result)
            pol = await conn.exec_driver_sql(
                "SELECT tablename, policyname, qual, with_check FROM pg_policies "
                "WHERE schemaname = 'public' ORDER BY tablename, policyname"
            )
            policies_por_tabla: dict[str, list[tuple[str, str | None, str | None]]] = {}
            for tabla, nombre, qual, wcheck in pol:
                policies_por_tabla.setdefault(tabla, []).append((nombre, qual, wcheck))
    finally:
        await engine.dispose()

    issues = []
    for table_name, rls_enabled, rls_forced, n_policies in rows:
        missing = []
        if n_policies == 0:
            missing.append("sin policy RLS (usar apply_tenant_rls)")
        if not rls_enabled:
            missing.append("RLS deshabilitado (falta ENABLE ROW LEVEL SECURITY)")
        if not rls_forced:
            missing.append("RLS sin forzar (falta FORCE ROW LEVEL SECURITY)")
        missing.extend(evaluar_policies(table_name, policies_por_tabla.get(table_name, [])))
        if missing:
            issues.append(f"  {name}.{table_name} -- " + "; ".join(missing))
    return issues


async def check_rol_runtime(name: str, dsn: str) -> tuple[list[str], list[str]]:
    """Verifica que el rol de la conexion sea un rol de aplicacion.

    Devuelve ``(problemas, avisos)``. Es problema ser superusuario o tener
    BYPASSRLS: el RLS no filtra nada para ese rol. Es solo aviso ser dueno de
    una tabla con tenant_id (con FORCE el dueno tambien queda sujeto a la policy).
    """
    engine = create_async_engine(dsn)
    try:
        async with engine.connect() as conn:
            rol = (
                await conn.exec_driver_sql(
                    "SELECT rolname, rolsuper, rolbypassrls FROM pg_roles "
                    "WHERE rolname = current_user"
                )
            ).one()
            duenas = [
                r[0]
                for r in await conn.exec_driver_sql(
                    "SELECT c.relname FROM pg_class c JOIN pg_namespace n "
                    "ON n.oid = c.relnamespace WHERE n.nspname = 'public' "
                    "AND c.relkind = 'r' AND c.relowner = "
                    "(SELECT oid FROM pg_roles WHERE rolname = current_user) "
                    "AND EXISTS (SELECT 1 FROM information_schema.columns k "
                    "WHERE k.table_schema = 'public' AND k.table_name = c.relname "
                    "AND k.column_name = 'tenant_id') ORDER BY 1"
                )
            ]
    finally:
        await engine.dispose()
    problemas: list[str] = []
    avisos: list[str] = []
    nombre_rol, es_super, es_bypass = rol
    if es_super:
        problemas.append(f"  {name}: el rol '{nombre_rol}' es superusuario")
    if es_bypass:
        problemas.append(f"  {name}: el rol '{nombre_rol}' tiene BYPASSRLS")
    if duenas:
        avisos.append(
            f"  {name}: el rol '{nombre_rol}' es dueno de {len(duenas)} tabla(s) con tenant_id"
        )
    return problemas, avisos


def _url(variables: tuple[str, ...], default: str, strict: bool) -> str | None:
    for var in variables:
        valor = os.environ.get(var)
        if valor:
            return valor
    return None if strict else default


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--runtime", action="store_true", help="exige un rol sin privilegios")
    parser.add_argument("--strict", action="store_true", help="exige las URLs de las 4 bases")
    args = parser.parse_args(argv)

    # Las 4 bases logicas separadas (ADR-003). Cada una tiene su helper
    # apply_tenant_rls definido por infrastructure/postgres/init-dbs.sql.
    definicion = {
        "academic_main": (
            ("ACADEMIC_DB_URL",),
            "postgresql+asyncpg://academic_user:academic_pass@localhost:5432/academic_main",
        ),
        "ctr_store": (
            ("CTR_DB_URL", "CTR_STORE_URL"),
            "postgresql+asyncpg://ctr_user:ctr_pass@localhost:5432/ctr_store",
        ),
        "classifier_db": (
            ("CLASSIFIER_DB_URL",),
            "postgresql+asyncpg://classifier_user:classifier_pass@localhost:5432/classifier_db",
        ),
        "content_db": (
            ("CONTENT_DB_URL",),
            "postgresql+asyncpg://content_user:content_pass@localhost:5432/content_db",
        ),
    }
    databases: dict[str, str] = {}
    faltan: list[str] = []
    for name, (variables, default) in definicion.items():
        url = _url(variables, default, args.strict)
        if url is None:
            faltan.append(f"{name} ({' o '.join(variables)})")
        else:
            databases[name] = url
    if faltan:
        print("ERROR: con --strict faltan las URLs de: " + ", ".join(faltan), file=sys.stderr)
        return 2

    all_issues: list[str] = []
    avisos: list[str] = []
    for name, dsn in databases.items():
        try:
            all_issues.extend(await check_database(name, dsn))
            if args.runtime:
                problemas, av = await check_rol_runtime(name, dsn)
                all_issues.extend(problemas)
                avisos.extend(av)
        except Exception as e:
            print(f"ERROR conectando a {name}: {e}", file=sys.stderr)
            return 2

    for aviso in avisos:
        print(f"[AVISO]{aviso}", file=sys.stderr)
    if all_issues:
        print("[FAIL] Problemas de aislamiento por tenant:")
        for issue in all_issues:
            print(issue)
        return 1

    print("[OK] Todas las tablas con tenant_id tienen policy + RLS habilitado + FORCE")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
