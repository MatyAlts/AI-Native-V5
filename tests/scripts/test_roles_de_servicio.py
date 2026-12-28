"""Los roles de base por servicio se declaran igual en todos lados (ANV5-DB-001).

`infrastructure/postgres/roles-de-servicio.sql` los crea,
`scripts/check-roles-de-servicio.py` verifica sus permisos,
`scripts/dev-start-all.sh` arma con ellos las URLs de cada servicio y
`infrastructure/docker-compose.prod.yml` hace lo mismo para produccion. Si uno se
suma en un lado y no en los otros, el chequeo deja de mirar un rol o un servicio
arranca con el usuario de siempre. No necesita base.
"""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
SQL = (RAIZ / "infrastructure" / "postgres" / "roles-de-servicio.sql").read_text(encoding="utf-8")
ARRANQUE = (RAIZ / "scripts" / "dev-start-all.sh").read_text(encoding="utf-8")
SMOKE = (RAIZ / ".github" / "workflows" / "e2e-smoke.yml").read_text(encoding="utf-8")
COMPOSE = (RAIZ / "infrastructure" / "docker-compose.prod.yml").read_text(encoding="utf-8")
ENV_PROD = (RAIZ / "infrastructure" / "env.prod.example").read_text(encoding="utf-8")

_spec = importlib.util.spec_from_file_location(
    "check_roles", RAIZ / "scripts" / "check-roles-de-servicio.py"
)
assert _spec is not None and _spec.loader is not None
check_roles = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_roles)

ROLES = set(check_roles.ESPERADO)


def _sin_comentarios(sql: str) -> str:
    return "\n".join(linea.split("--", 1)[0] for linea in sql.splitlines())


def test_el_sql_crea_los_mismos_roles_que_el_chequeo_verifica() -> None:
    en_sql = set(re.findall(r"\bsvc_[a-z]+\b", _sin_comentarios(SQL)))

    assert en_sql == ROLES


def test_cada_rol_tiene_su_contrasena_y_sus_atributos_fijados() -> None:
    for rol in ROLES:
        nombre = rol.removeprefix("svc_")
        assert f"SVC_{nombre.upper()}_DB_PASSWORD" in SQL
        assert re.search(
            rf"ALTER ROLE {rol}\s+LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOREPLICATION",
            SQL,
        ), rol


def test_el_sql_no_da_permisos_de_dueno_ni_cierra_public() -> None:
    cuerpo = _sin_comentarios(SQL).upper()

    for prohibido in ("SUPERUSER ", " BYPASSRLS", "OWNER TO", "ALL PRIVILEGES", "GRANT ALL"):
        # NOSUPERUSER y NOBYPASSRLS contienen la palabra: se descuentan.
        limpio = cuerpo.replace("NOSUPERUSER", "").replace("NOBYPASSRLS", "")
        assert prohibido not in limpio, prohibido
    assert "FROM PUBLIC" not in cuerpo


def test_events_no_recibe_update_ni_delete() -> None:
    assert re.search(r"REVOKE UPDATE, DELETE, TRUNCATE ON events FROM svc_ctr", SQL)
    assert check_roles.ESPERADO["svc_ctr"]["ctr_store"][1]["events"] == frozenset(
        {"SELECT", "INSERT"}
    )


def test_analytics_solo_lee() -> None:
    for defecto, excepciones in check_roles.ESPERADO["svc_analytics"].values():
        assert defecto == frozenset({"SELECT"})
        assert excepciones == {}


def test_el_arranque_arma_una_url_por_cada_rol() -> None:
    usados = {f"svc_{nombre}" for nombre in re.findall(r"url_de_rol (\w+) \w+", ARRANQUE)}

    assert usados == ROLES


def test_el_smoke_del_ci_arranca_con_los_roles() -> None:
    assert 'ROLES_DE_SERVICIO: "1"' in SMOKE
    assert "roles-de-servicio.sql" in SMOKE
    assert "check-roles-de-servicio.py" in SMOKE


# ── Compose de produccion ────────────────────────────────────────────

_URL_DE_BASE = re.compile(
    r"^\s+(?P<var>[A-Z_]+_URL): postgresql\+asyncpg://(?P<usuario>\w+):\$\{(?P<clave>[A-Z_]+)"
    r"[^}]*\}@postgres:5432/(?P<base>\w+)$"
)


def _urls_del_compose() -> dict[str, set[tuple[str, str, str, str]]]:
    """bloque del compose -> {(variable, usuario, variable de la clave, base)}."""
    por_bloque: dict[str, set[tuple[str, str, str, str]]] = {}
    seccion = bloque = ""
    for linea in COMPOSE.splitlines():
        if m := re.match(r"^([a-z-]+):", linea):
            # Un bloque `x-*` de primer nivel cuenta entero; de `services` cuenta cada servicio.
            seccion = bloque = m.group(1)
        elif seccion == "services" and (m := re.match(r"^  ([a-z0-9-]+):\s*$", linea)):
            bloque = m.group(1)
        elif m := _URL_DE_BASE.match(linea):
            por_bloque.setdefault(bloque, set()).add(
                (m["var"], m["usuario"], m["clave"], m["base"])
            )
    return por_bloque


def _urls_del_arranque() -> dict[str, set[tuple[str, str, str]]]:
    """servicio de dev-start-all.sh -> {(variable, rol, base)}."""
    por_servicio: dict[str, set[tuple[str, str, str]]] = {}
    servicios: list[str] = []
    for linea in ARRANQUE.splitlines():
        if m := re.match(r"^\s+([a-z|-]+)\)", linea):
            servicios = m.group(1).split("|")
        for var, rol, base in re.findall(r"echo \"(\w+)=\$\(url_de_rol (\w+) (\w+)\)\"", linea):
            for servicio in servicios:
                por_servicio.setdefault(servicio, set()).add((var, f"svc_{rol}", base))
    return por_servicio


def test_el_compose_de_produccion_entra_con_el_rol_de_cada_servicio() -> None:
    arranque = _urls_del_arranque()
    usados: set[str] = set()
    for bloque, urls in _urls_del_compose().items():
        servicio = "ctr-worker" if bloque == "x-ctr-worker-defaults" else bloque
        for var, usuario, clave, base in urls:
            if var.endswith("_MIGRATION_DB_URL"):
                continue
            # Mismo rol y misma base que el arranque con roles que prueba el CI.
            assert (var, usuario, base) in arranque[servicio], (bloque, var, usuario)
            assert clave == f"SVC_{usuario.removeprefix('svc_').upper()}_DB_PASSWORD", (bloque, var)
            usados.add(usuario)

    assert usados == ROLES


def test_el_compose_de_produccion_migra_con_otra_credencial() -> None:
    compose = _urls_del_compose()
    for env_py in sorted((RAIZ / "apps").glob("*/alembic/env.py")):
        servicio = env_py.parent.parent.name
        variables = set(re.findall(r"\b[A-Z]+_MIGRATION_DB_URL\b", env_py.read_text("utf-8")))
        assert len(variables) == 1, servicio
        bloques = [servicio, "x-ctr-worker-defaults"] if servicio == "ctr-service" else [servicio]
        for bloque in bloques:
            de_migracion = {u for u in compose[bloque] if u[0] in variables}
            assert len(de_migracion) == 1, bloque
            var, usuario, _clave, base = next(iter(de_migracion))
            assert not usuario.startswith("svc_"), bloque
            # Migra la misma base que el servicio escribe.
            escribe = {u[3] for u in compose[bloque] if u[0] == var.replace("_MIGRATION", "")}
            assert escribe == {base}, bloque


def test_la_plantilla_de_produccion_declara_las_siete_contrasenas() -> None:
    for rol in ROLES:
        variable = f"SVC_{rol.removeprefix('svc_').upper()}_DB_PASSWORD"
        assert re.search(rf"^{variable}=CAMBIAR$", ENV_PROD, re.MULTILINE), variable
