"""Verifica que los roles de base por servicio tengan lo minimo (ANV5-DB-001).

Lee el catalogo de Postgres como administrador y comprueba, para cada rol que
crea `infrastructure/postgres/roles-de-servicio.sql`:

  - que no sea superusuario ni tenga BYPASSRLS, CREATEDB, CREATEROLE o REPLICATION;
  - que no sea dueno de ninguna base ni de ninguna tabla;
  - que solo pueda conectarse a las bases que le tocan;
  - que no tenga CREATE en el esquema `public` de ninguna base;
  - que sus permisos sobre las tablas sean exactamente los declarados aca.

Es de solo lectura: no cambia nada. Sirve como chequeo de despliegue y corre en
el CI despues de crear los roles.

Uso:
    uv run python scripts/check-roles-de-servicio.py \\
        --dsn postgresql://postgres:<clave>@127.0.0.1:5432

Sale con 0 si todo coincide, con 1 si hay diferencias y con 2 si falta un rol o
no se pudo conectar.
"""

from __future__ import annotations

import argparse
import sys

import psycopg2

BASES = ("academic_main", "ctr_store", "classifier_db", "content_db")
PRIVILEGIOS = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")

LEE = frozenset({"SELECT"})
LEE_Y_ESCRIBE = frozenset({"SELECT", "INSERT", "UPDATE", "DELETE"})
LEE_E_INSERTA = frozenset({"SELECT", "INSERT"})
NADA: frozenset[str] = frozenset()

# rol -> base -> (permisos por defecto sobre toda tabla, excepciones por tabla).
# Una base que no figura es una base a la que el rol no entra.
ESPERADO: dict[str, dict[str, tuple[frozenset[str], dict[str, frozenset[str]]]]] = {
    "svc_academic": {"academic_main": (LEE_Y_ESCRIBE, {})},
    "svc_evaluation": {"academic_main": (LEE_Y_ESCRIBE, {})},
    "svc_ctr": {
        "ctr_store": (LEE_Y_ESCRIBE, {"events": LEE_E_INSERTA}),
        "academic_main": (NADA, {"usuarios_comision": LEE}),
    },
    "svc_classifier": {
        "classifier_db": (LEE_Y_ESCRIBE, {}),
        "academic_main": (NADA, {"usuarios_comision": LEE}),
    },
    "svc_content": {"content_db": (LEE_Y_ESCRIBE, {})},
    "svc_analytics": {
        "academic_main": (LEE, {}),
        "ctr_store": (LEE, {}),
        "classifier_db": (LEE, {}),
    },
    "svc_aigateway": {
        "academic_main": (NADA, {"byok_keys": LEE_Y_ESCRIBE, "byok_keys_usage": LEE_Y_ESCRIBE}),
    },
}


def _conectar(dsn: str, base: str):
    conn = psycopg2.connect(f"{dsn.rstrip('/')}/{base}")
    conn.set_session(readonly=True, autocommit=True)
    return conn


def _atributos(cur, errores: list[str]) -> bool:
    cur.execute(
        "SELECT rolname, rolsuper, rolbypassrls, rolcreatedb, rolcreaterole, rolreplication "
        "FROM pg_roles WHERE rolname = ANY(%s)",
        (list(ESPERADO),),
    )
    filas = {f[0]: f[1:] for f in cur.fetchall()}
    faltan = sorted(set(ESPERADO) - set(filas))
    if faltan:
        print(f"[FAIL] no existen los roles: {', '.join(faltan)}")
        return False
    nombres = ("SUPERUSER", "BYPASSRLS", "CREATEDB", "CREATEROLE", "REPLICATION")
    for rol, valores in sorted(filas.items()):
        for nombre, valor in zip(nombres, valores, strict=True):
            if valor:
                errores.append(f"{rol}: tiene {nombre}")
    # Un rol de servicio no hereda de nadie: ser miembro de otro rol es una
    # forma de recibir permisos que este chequeo no veria tabla por tabla.
    cur.execute(
        "SELECT m.rolname, r.rolname FROM pg_auth_members am "
        "JOIN pg_roles m ON m.oid = am.member JOIN pg_roles r ON r.oid = am.roleid "
        "WHERE m.rolname = ANY(%s)",
        (list(ESPERADO),),
    )
    for miembro, de in cur.fetchall():
        errores.append(f"{miembro}: es miembro del rol {de}")
    return True


def _bases(cur, errores: list[str]) -> None:
    for rol, por_base in sorted(ESPERADO.items()):
        for base in BASES:
            cur.execute(
                "SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = %s", (base,)
            )
            if cur.fetchone()[0] == rol:
                errores.append(f"{rol}: es dueno de la base {base}")
            # Se mira el permiso dado AL ROL, no el que le llega por PUBLIC:
            # PUBLIC se cierra recien al final del despliegue.
            cur.execute(
                "SELECT EXISTS (SELECT 1 FROM pg_database d, aclexplode(d.datacl) a "
                "JOIN pg_roles r ON r.oid = a.grantee "
                "WHERE d.datname = %s AND r.rolname = %s AND a.privilege_type = 'CONNECT')",
                (base, rol),
            )
            entra = cur.fetchone()[0]
            if entra and base not in por_base:
                errores.append(f"{rol}: tiene CONNECT en {base} y no deberia")
            if not entra and base in por_base:
                errores.append(f"{rol}: le falta CONNECT en {base}")


def _tablas(dsn: str, base: str, errores: list[str]) -> int:
    revisadas = 0
    with _conectar(dsn, base) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT c.relname, pg_get_userbyid(c.relowner) FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') ORDER BY 1"
        )
        tablas = cur.fetchall()
        for rol, por_base in sorted(ESPERADO.items()):
            cur.execute("SELECT has_schema_privilege(%s, 'public', 'CREATE')", (rol,))
            if cur.fetchone()[0]:
                errores.append(f"{rol}: puede crear objetos en {base}.public")
            defecto, excepciones = por_base.get(base, (NADA, {}))
            for tabla in sorted(set(excepciones) - {t for t, _ in tablas}):
                errores.append(f"{base}: no existe la tabla {tabla} que {rol} deberia poder usar")
            for tabla, dueno in tablas:
                if dueno == rol:
                    errores.append(f"{rol}: es dueno de {base}.{tabla}")
                esperados = excepciones.get(tabla, defecto)
                cur.execute(
                    "SELECT p FROM unnest(%s::text[]) p WHERE has_table_privilege(%s, %s, p)",
                    (list(PRIVILEGIOS), rol, f'public."{tabla}"'),
                )
                reales = frozenset(f[0] for f in cur.fetchall())
                revisadas += 1
                if reales != esperados:
                    de_mas = ", ".join(sorted(reales - esperados))
                    de_menos = ", ".join(sorted(esperados - reales))
                    detalle = "; ".join(
                        parte
                        for parte in (
                            f"de mas: {de_mas}" if de_mas else "",
                            f"le falta: {de_menos}" if de_menos else "",
                        )
                        if parte
                    )
                    errores.append(f"{rol} en {base}.{tabla}: {detalle}")
    return revisadas


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--dsn",
        required=True,
        help="DSN de administrador sin base, p. ej. postgresql://postgres:clave@127.0.0.1:5432",
    )
    args = parser.parse_args()

    errores: list[str] = []
    try:
        with _conectar(args.dsn, "postgres") as conn, conn.cursor() as cur:
            if not _atributos(cur, errores):
                return 2
            _bases(cur, errores)
        revisadas = sum(_tablas(args.dsn, base, errores) for base in BASES)
    except psycopg2.Error as exc:
        print(f"[FAIL] no se pudo consultar la base: {type(exc).__name__}")
        return 2

    if errores:
        print(f"[FAIL] {len(errores)} diferencias en los roles de servicio:")
        for linea in errores:
            print(f"  - {linea}")
        return 1
    print(f"[OK] {len(ESPERADO)} roles de servicio, {revisadas} pares rol-tabla revisados")
    return 0


if __name__ == "__main__":
    sys.exit(main())
