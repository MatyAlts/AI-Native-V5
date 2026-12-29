"""Sin contraseñas por defecto en el arranque (init-dbs.sql, compose, CI).

Los chequeos de texto no necesitan nada. El de comportamiento corre `psql`
contra un Postgres real solo si `INIT_DBS_TEST_PGHOST` esta definida (con
`PGPASSWORD` del administrador); solo recorre el camino de error, que corta
antes de crear nada.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
INIT = RAIZ / "infrastructure" / "postgres" / "init-dbs.sql"
SQL = INIT.read_text(encoding="utf-8")
VARIABLES = (
    "ACADEMIC_DB_PASSWORD",
    "CTR_DB_PASSWORD",
    "CLASSIFIER_DB_PASSWORD",
    "CONTENT_DB_PASSWORD",
)
POR_DEFECTO = ("academic_pass", "ctr_pass", "classifier_pass", "content_pass")


def _leer(*ruta: str) -> str:
    return RAIZ.joinpath(*ruta).read_text(encoding="utf-8")


def test_las_contrasenas_de_desarrollo_solo_estan_en_la_rama_de_desarrollo() -> None:
    inicio = SQL.index(r"\if :es_desarrollo")
    rama = SQL[inicio : SQL.index(r"\else", inicio)]
    assert r"\warn" in rama
    for valor in POR_DEFECTO:
        assert valor in rama
        assert SQL.count(valor) == 1, f"{valor} tambien se usa fuera de la rama de desarrollo"


def test_fuera_de_desarrollo_corta_nombrando_lo_que_falta_antes_de_crear() -> None:
    corte = SQL.index("RAISE EXCEPTION")
    assert corte < SQL.index("CREATE USER")
    assert r"\set ON_ERROR_STOP on" in SQL[:corte]
    for variable in VARIABLES:
        assert f"THEN '{variable}' END" in SQL[:corte]


def test_el_compose_de_dev_declara_que_es_desarrollo() -> None:
    compose = _leer("infrastructure", "docker-compose.dev.yml")
    assert re.search(r"^ +ENVIRONMENT: development$", compose, re.MULTILINE)


@pytest.mark.parametrize("workflow", ["ci.yml", "e2e-smoke.yml"])
def test_el_ci_declara_el_entorno_al_correr_init_dbs(workflow: str) -> None:
    lineas = [
        x
        for x in _leer(".github", "workflows", workflow).splitlines()
        if "-f infrastructure/postgres/init-dbs.sql" in x
    ]
    assert lineas
    assert all("ENVIRONMENT=test " in x for x in lineas)


@pytest.mark.parametrize("servicio", ["EVALUATION", "CONTENT"])
@pytest.mark.parametrize("clave", ["ACCESS_KEY", "SECRET_KEY"])
def test_el_compose_de_produccion_exige_las_credenciales_de_cada_servicio(
    servicio: str, clave: str
) -> None:
    compose = _leer("infrastructure", "docker-compose.prod.yml")
    variable = f"MINIO_{servicio}_{clave}"
    assert f"S3_{clave}: ${{{variable}:?{variable} requerido}}" in compose
    assert f"{variable}=" in _leer("infrastructure", "env.prod.example")


# Con INIT_DBS_TEST_PGHOST definida no se saltea: si falta `psql`, falla.
@pytest.mark.skipif(not os.environ.get("INIT_DBS_TEST_PGHOST"), reason="sin INIT_DBS_TEST_PGHOST")
def test_psql_sin_variables_falla_y_las_nombra() -> None:
    env = {k: v for k, v in os.environ.items() if k not in (*VARIABLES, "ENVIRONMENT")}
    psql = shutil.which("psql")
    assert psql, "falta psql"
    r = subprocess.run(  # noqa: S603
        [psql, "-w", "-h", env["INIT_DBS_TEST_PGHOST"], "-U", "postgres", "-f", str(INIT)],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert r.returncode != 0
    for variable in VARIABLES:
        assert variable in r.stderr
    assert "CREATE ROLE" not in r.stdout
