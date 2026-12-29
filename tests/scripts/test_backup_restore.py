"""`scripts/backup.sh` cifra antes de guardar o subir, y `scripts/restore.sh`
descifra, repone permisos y verifica (ANV5-INFRA-003).

No necesita Postgres, red ni `age`: `pg_dump`, `psql`, `pg_restore`, `age`,
`aws`, `redis-cli` y el interprete de los chequeos se reemplazan por dobles en
el `PATH`. El doble de `age` "cifra" con base64: alcanza para afirmar que el
texto en claro no esta en lo que se guarda ni en lo que se sube.
"""

from __future__ import annotations

import shutil
import stat
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
BACKUP = RAIZ / "scripts" / "backup.sh"
RESTORE = RAIZ / "scripts" / "restore.sh"

BASES = ("academic_main", "ctr_store", "classifier_db", "content_db")
SECRETO = b"contenido-secreto-del-volcado"
PATH_SISTEMA = "/usr/bin:/bin:/usr/sbin:/sbin"
CLAVES_SVC = (
    "SVC_ACADEMIC_DB_PASSWORD",
    "SVC_EVALUATION_DB_PASSWORD",
    "SVC_CTR_DB_PASSWORD",
    "SVC_CLASSIFIER_DB_PASSWORD",
    "SVC_CONTENT_DB_PASSWORD",
    "SVC_ANALYTICS_DB_PASSWORD",
    "SVC_AIGATEWAY_DB_PASSWORD",
)

DOBLES = {
    # Escribe un volcado con la cabecera del formato custom y un texto reconocible.
    "pg_dump": r"""
echo "pg_dump $*" >> "$DOBLES_LOG"
salida=""; base=""
for a in "$@"; do
  case "$a" in --file=*) salida="${a#--file=}" ;; --*) ;; *) base="$a" ;; esac
done
if [ "${PGDUMP_VACIO:-}" = "1" ]; then : > "$salida"; exit 0; fi
printf 'PGDMP contenido-secreto-del-volcado %s\n' "$base" > "$salida"
if [ "${PGDUMP_FALLA:-}" = "$base" ]; then echo "pg_dump: error: fallo simulado" >&2; exit 1; fi
""",
    "psql": r"""
echo "psql $*" >> "$DOBLES_LOG"
case "$*" in
  *rolbypassrls*) echo "${PSQL_SALTEA_RLS:-t}" ;;
  *pg_db_role_setting*) echo "ALTER DATABASE ctr_store SET app.current_tenant = '';" ;;
  *"FROM pg_database"*) echo "${PSQL_BASE_EXISTE:-0}" ;;
  *"FROM pg_tables"*) echo "${PSQL_TABLAS:-0}" ;;
  *"FROM pg_trigger"*) echo "${PSQL_TRIGGERS:-2}" ;;
esac
for a in "$@"; do
  case "$a" in --file=*) echo "psql-file $(basename "${a#--file=}"): $(cat "${a#--file=}")" >> "$DOBLES_LOG" ;; esac
done
exit 0
""",
    "pg_restore": r"""
ultimo=""
for a in "$@"; do ultimo="$a"; done
echo "pg_restore $* :: $(cat "$ultimo")" >> "$DOBLES_LOG"
""",
    # -r <dest> -o <salida> <entrada> cifra; -d -i <identidad> -o <salida> <entrada> descifra.
    "age": r"""
echo "age $*" >> "$DOBLES_LOG"
modo=cifrar; salida=""; entrada=""
while [ $# -gt 0 ]; do
  case "$1" in
    -d) modo=descifrar ;;
    -r|-i) shift ;;
    -o) shift; salida="$1" ;;
    *) entrada="$1" ;;
  esac
  shift
done
if [ "$modo" = cifrar ]; then
  { echo "AGE-DOBLE"; base64 < "$entrada"; } > "$salida"
else
  tail -n +2 "$entrada" | base64 -d > "$salida"
fi
""",
    # aws s3 sync <origen> <destino> [--exclude "*" --include <patron>...]
    "aws": r"""
echo "aws $*" >> "$DOBLES_LOG"
origen="$3"; shift 4
patrones=()
while [ $# -gt 0 ]; do
  case "$1" in --include) shift; patrones+=("$1") ;; esac
  shift
done
mkdir -p "$SUBIDA_DIR"
for f in "$origen"*; do
  [ -f "$f" ] || continue
  if [ "${#patrones[@]}" -eq 0 ]; then cp "$f" "$SUBIDA_DIR/"; continue; fi
  for p in "${patrones[@]}"; do
    # shellcheck disable=SC2254
    case "$(basename "$f")" in $p) cp "$f" "$SUBIDA_DIR/" ;; esac
  done
done
""",
    "redis-cli": "exit 1\n",
    # Como el `mc mirror` real: de un bucket vacio no crea la carpeta de destino.
    "mc": r"""
echo "mc $*" >> "$DOBLES_LOG"
[ "$1" = mirror ] || exit 0
origen="$4"; destino="$5"
case "$origen" in *vacio*) exit 0 ;; *ausente*) exit 1 ;; esac
mkdir -p "$destino" && echo contenido-secreto-del-volcado > "$destino/archivo.pdf"
""",
    # Interprete de los chequeos: el codificador de URL devuelve la entrada tal cual.
    "python-doble": r"""
echo "python $*" >> "$DOBLES_LOG"
case "$1" in
  -c) cat ;;
  *) case "$1" in *"${CHEQUEO_FALLA:-ninguno}"*) exit 1 ;; esac ;;
esac
""",
}


@pytest.fixture
def entorno(tmp_path: Path) -> dict[str, str]:
    dobles = tmp_path / "dobles"
    dobles.mkdir()
    for nombre, cuerpo in DOBLES.items():
        ruta = dobles / nombre
        ruta.write_text("#!/bin/bash\n" + cuerpo, encoding="utf-8")
        ruta.chmod(ruta.stat().st_mode | stat.S_IXUSR)
    (tmp_path / "dobles.log").touch()
    return {
        "PATH": f"{dobles}:{PATH_SISTEMA}",
        "HOME": str(tmp_path),
        "DOBLES_LOG": str(tmp_path / "dobles.log"),
        "SUBIDA_DIR": str(tmp_path / "subida"),
        "PG_BACKUP_PASSWORD": "x",
        "PG_ADMIN_PASSWORD": "x",
        "ATTESTATIONS_DIR": str(tmp_path / "no-existe"),
        "PYTHON_CMD": "python-doble",
    }


def _correr(script: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        ["/bin/bash", str(script), *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _log(env: dict[str, str]) -> str:
    return Path(env["DOBLES_LOG"]).read_text(encoding="utf-8")


def _subidos(env: dict[str, str]) -> list[Path]:
    carpeta = Path(env["SUBIDA_DIR"])
    return sorted(carpeta.iterdir()) if carpeta.exists() else []


def _archivos(carpeta: Path) -> list[Path]:
    return sorted(p for p in carpeta.rglob("*") if p.is_file())


def _en_claro(carpeta: Path) -> list[Path]:
    return [p for p in _archivos(carpeta) if SECRETO in p.read_bytes()]


# ── backup.sh ────────────────────────────────────────────────────────


def test_sin_destinatario_falla_y_no_vuelca_ni_sube(
    entorno: dict[str, str], tmp_path: Path
) -> None:
    destino = tmp_path / "backup"
    env = entorno | {"REMOTE_BACKUP_URL": "s3://bucket/prefijo"}

    r = _correr(BACKUP, env, str(destino))

    assert r.returncode != 0
    assert "BACKUP_AGE_RECIPIENT" in r.stderr
    assert "pg_dump" not in _log(env)
    assert _subidos(env) == []
    assert not destino.exists() or _archivos(destino) == []


def test_sin_el_binario_age_falla_y_no_vuelca(entorno: dict[str, str], tmp_path: Path) -> None:
    if shutil.which("age", path=PATH_SISTEMA):
        pytest.skip("hay un age real en el PATH del sistema")
    (Path(entorno["PATH"].split(":")[0]) / "age").unlink()
    env = entorno | {"BACKUP_AGE_RECIPIENT": "age1doble", "REMOTE_BACKUP_URL": "s3://bucket/p"}

    r = _correr(BACKUP, env, str(tmp_path / "backup"))

    assert r.returncode != 0
    assert "age" in r.stderr
    assert "pg_dump" not in _log(env)
    assert _subidos(env) == []


def test_con_destinatario_se_sube_lo_cifrado_y_no_queda_el_claro(
    entorno: dict[str, str], tmp_path: Path
) -> None:
    destino = tmp_path / "backup"
    destino.mkdir()
    # Un volcado en claro de una corrida vieja en la misma carpeta: no viaja.
    viejo = destino / "academic_main-20200101-000000.sql.gz"
    viejo.write_bytes(b"PGDMP " + SECRETO)
    env = entorno | {
        "BACKUP_AGE_RECIPIENT": "age1uno age1dos",
        "REMOTE_BACKUP_URL": "s3://bucket/p",
    }

    r = _correr(BACKUP, env, str(destino))

    assert r.returncode == 0, r.stderr
    assert r.stdout.isascii()
    subidos = _subidos(env)
    assert len([p for p in subidos if p.name.endswith(".sql.gz.age")]) == len(BASES)
    assert all(p.name.endswith(".age") or p.name.startswith("manifest-") for p in subidos)
    assert [p for p in subidos if SECRETO in p.read_bytes()] == []
    # En disco: el unico claro es el viejo, que este script no creo.
    assert _en_claro(destino) == [viejo]
    assert [p for p in destino.iterdir() if p.name.startswith(".trabajo")] == []
    # Cifra para todos los destinatarios y deja el checksum de cada cifrado.
    assert "-r age1uno -r age1dos" in _log(env)
    manifiesto = next(p for p in subidos if p.name.startswith("manifest-")).read_text()
    for base in BASES:
        assert f"{base}-" in manifiesto
    assert "config-bases-" in manifiesto
    assert "Cifrado: age" in manifiesto


@pytest.mark.parametrize("variable", [{"PGDUMP_FALLA": "ctr_store"}, {"PGDUMP_VACIO": "1"}])
def test_si_el_volcado_falla_o_sale_vacio_no_se_sube_nada(
    entorno: dict[str, str], tmp_path: Path, variable: dict[str, str]
) -> None:
    destino = tmp_path / "backup"
    env = (
        entorno | variable | {"BACKUP_AGE_RECIPIENT": "age1doble", "REMOTE_BACKUP_URL": "s3://b/p"}
    )

    r = _correr(BACKUP, env, str(destino))

    assert r.returncode != 0
    assert "No se sube nada" in r.stderr
    assert "aws" not in _log(env)
    assert _subidos(env) == []
    assert _en_claro(destino) == []
    assert not list(destino.glob("manifest-*"))


def test_un_bucket_de_minio_vacio_no_corta_el_backup(
    entorno: dict[str, str], tmp_path: Path
) -> None:
    env = entorno | {
        "BACKUP_AGE_RECIPIENT": "age1doble",
        "REMOTE_BACKUP_URL": "s3://b/p",
        "MINIO_ACCESS_KEY": "x",
        "MINIO_SECRET_KEY": "x",
        "MINIO_BUCKETS": "vacio,materials",
    }

    r = _correr(BACKUP, env, str(tmp_path / "backup"))

    assert r.returncode == 0, r.stderr
    nombres = [p.name for p in _subidos(env)]
    assert [n for n in nombres if n.startswith("minio-") and n.endswith(".tar.gz.age")]
    assert [n for n in nombres if n.startswith("manifest-")]


def test_un_rol_que_no_saltea_rls_corta_antes_de_volcar(
    entorno: dict[str, str], tmp_path: Path
) -> None:
    env = entorno | {"BACKUP_AGE_RECIPIENT": "age1doble", "PSQL_SALTEA_RLS": "f"}

    r = _correr(BACKUP, env, str(tmp_path / "backup"))

    assert r.returncode != 0
    assert "BYPASSRLS" in r.stderr
    assert "pg_dump" not in _log(env)


def test_sin_cifrar_solo_con_el_valor_de_desarrollo_y_nunca_sube(
    entorno: dict[str, str], tmp_path: Path
) -> None:
    destino = tmp_path / "backup"

    cualquiera = _correr(BACKUP, entorno | {"BACKUP_SIN_CIFRAR": "1"}, str(destino))
    con_remoto = _correr(
        BACKUP,
        entorno | {"BACKUP_SIN_CIFRAR": "solo-desarrollo-local", "REMOTE_BACKUP_URL": "s3://b/p"},
        str(destino),
    )
    assert cualquiera.returncode != 0
    assert con_remoto.returncode != 0
    assert "pg_dump" not in _log(entorno)
    assert _subidos(entorno) == []

    local = _correr(BACKUP, entorno | {"BACKUP_SIN_CIFRAR": "solo-desarrollo-local"}, str(destino))

    assert local.returncode == 0, local.stderr
    assert "BACKUP SIN CIFRAR" in local.stderr
    assert len(_en_claro(destino)) == len(BASES)
    assert _subidos(entorno) == []


# ── restore.sh ───────────────────────────────────────────────────────


@pytest.fixture
def backup_cifrado(entorno: dict[str, str], tmp_path: Path) -> Path:
    destino = tmp_path / "backup"
    r = _correr(BACKUP, entorno | {"BACKUP_AGE_RECIPIENT": "age1doble"}, str(destino))
    assert r.returncode == 0, r.stderr
    Path(entorno["DOBLES_LOG"]).write_text("", encoding="utf-8")
    return destino


@pytest.fixture
def entorno_restore(entorno: dict[str, str], tmp_path: Path) -> dict[str, str]:
    identidad = tmp_path / "identidad.txt"
    identidad.write_text("AGE-SECRET-KEY-DOBLE\n", encoding="utf-8")
    (tmp_path / "tmp").mkdir()
    return (
        entorno
        | dict.fromkeys(CLAVES_SVC, "clave")
        | {"BACKUP_AGE_IDENTITY_FILE": str(identidad), "TMPDIR": str(tmp_path / "tmp")}
    )


def _sin_tocar_la_base(env: dict[str, str]) -> bool:
    log = _log(env)
    return "DROP DATABASE" not in log and "pg_restore" not in log


def test_restore_descifra_repone_permisos_y_verifica(
    entorno_restore: dict[str, str], backup_cifrado: Path, tmp_path: Path
) -> None:
    r = _correr(RESTORE, entorno_restore, str(backup_cifrado))

    assert r.returncode == 0, r.stderr
    assert r.stdout.isascii()
    log = _log(entorno_restore)
    for base in BASES:
        # pg_restore recibio el volcado descifrado, sin duenos ni permisos del origen.
        assert "--no-owner --no-privileges" in log
        assert f":: PGDMP {SECRETO.decode()} {base}" in log
    assert "psql-file config-a-aplicar.sql: ALTER DATABASE ctr_store SET app.current_tenant" in log
    assert "--file=" + str(RAIZ / "infrastructure" / "postgres" / "roles-de-servicio.sql") in log
    assert "python scripts/check-roles-de-servicio.py" in log
    assert "python scripts/check-rls.py --runtime --strict" in log
    assert "FROM pg_trigger" in log
    # El orden importa: permisos despues de restaurar, chequeos despues de los permisos.
    assert log.rindex("pg_restore") < log.index("roles-de-servicio.sql") < log.index("check-rls.py")
    # No queda nada descifrado.
    assert _en_claro(tmp_path / "tmp") == []
    assert _en_claro(backup_cifrado) == []


@pytest.mark.parametrize(
    ("cambio", "codigo"),
    [
        ({"SVC_CTR_DB_PASSWORD": ""}, 2),
        ({"BACKUP_AGE_IDENTITY_FILE": ""}, 2),
        ({"PSQL_BASE_EXISTE": "1", "PSQL_TABLAS": "12"}, 4),
    ],
)
def test_restore_se_niega_antes_de_borrar_nada(
    entorno_restore: dict[str, str], backup_cifrado: Path, cambio: dict[str, str], codigo: int
) -> None:
    env = entorno_restore | cambio

    r = _correr(RESTORE, env, str(backup_cifrado))

    assert r.returncode == codigo, r.stderr
    assert _sin_tocar_la_base(env)


def test_restore_sobre_una_base_con_datos_exige_el_flag(
    entorno_restore: dict[str, str], backup_cifrado: Path
) -> None:
    env = entorno_restore | {"PSQL_BASE_EXISTE": "1", "PSQL_TABLAS": "12"}

    r = _correr(RESTORE, env, "--sobre-datos", str(backup_cifrado))

    assert r.returncode == 0, r.stderr
    assert "DROP DATABASE IF EXISTS ctr_store" in _log(env)


def test_restore_con_un_volcado_alterado_no_toca_la_base(
    entorno_restore: dict[str, str], backup_cifrado: Path
) -> None:
    volcado = next(backup_cifrado.glob("ctr_store-*.sql.gz.age"))
    volcado.write_bytes(volcado.read_bytes() + b"x")

    r = _correr(RESTORE, entorno_restore, str(backup_cifrado))

    assert r.returncode == 3
    assert _sin_tocar_la_base(entorno_restore)


@pytest.mark.parametrize(
    "cambio",
    [
        {"PSQL_TRIGGERS": "0"},
        {"CHEQUEO_FALLA": "check-rls.py"},
        {"CHEQUEO_FALLA": "check-roles-de-servicio.py"},
    ],
)
def test_restore_termina_con_error_si_un_chequeo_falla(
    entorno_restore: dict[str, str], backup_cifrado: Path, cambio: dict[str, str]
) -> None:
    r = _correr(RESTORE, entorno_restore | cambio, str(backup_cifrado))

    assert r.returncode == 5
    assert "fallaron chequeos" in r.stderr


def test_los_scripts_no_imprimen_fuera_de_ascii() -> None:
    """Regla del repo para scripts: stdout en ASCII (consolas cp1252)."""
    for script in (BACKUP, RESTORE, RAIZ / "scripts" / "ensayo-restauracion.sh"):
        for n, linea in enumerate(script.read_text(encoding="utf-8").splitlines(), start=1):
            if "echo" in linea.split("#", 1)[0]:
                assert linea.isascii(), f"{script.name}:{n}"


def test_el_ensayo_no_restaura_en_el_servidor_de_origen(entorno: dict[str, str]) -> None:
    env = entorno | {
        "PG_HOST": "db",
        "PG_PORT": "5432",
        "ENSAYO_PG_HOST": "db",
        "ENSAYO_PG_ADMIN_PASSWORD": "x",
        "BACKUP_AGE_RECIPIENT": "age1doble",
    }

    r = _correr(RAIZ / "scripts" / "ensayo-restauracion.sh", env)

    assert r.returncode == 2
    assert _log(env) == ""
