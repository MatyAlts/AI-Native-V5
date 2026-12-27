"""Los roles de base por servicio se declaran igual en los tres lugares (ANV5-DB-001).

`infrastructure/postgres/roles-de-servicio.sql` los crea,
`scripts/check-roles-de-servicio.py` verifica sus permisos y
`scripts/dev-start-all.sh` arma con ellos las URLs de cada servicio. Si uno se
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
