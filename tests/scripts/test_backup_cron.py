"""El contenedor de backup diario (`scripts/backup-cron/`) no arranca mal
configurado, no borra copias buenas y dice si la corrida sirvio (ANV5-INFRA-003).

Como `test_backup_restore.py`: sin Docker, red ni `age`. `backup.sh`, `age`,
`rclone`, `crond`, `flock`, `timeout` y `redis-cli` son dobles en el `PATH`.
"""

from __future__ import annotations

import stat
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
CARPETA = RAIZ / "scripts" / "backup-cron"
ENTRYPOINT = CARPETA / "entrypoint.sh"
CORRER = CARPETA / "correr-backup.sh"
PATH_SISTEMA = "/usr/bin:/bin:/usr/sbin:/sbin"

DOBLES = {
    "age": 'cat > /dev/null; case "$*" in *age1*) exit 0 ;; esac; exit 1\n',
    "crond": 'echo "crond $*"\n',
    "flock": 'exit "${FLOCK_CODIGO:-0}"\n',
    "getent": 'echo "10.0.0.7  $2"\n',
    # timeout -k 10 <segundos> <comando...>
    "timeout": 'shift 3; "$@"\n',
    "redis-cli": """
[ "${REDIS_FALLA:-}" = 1 ] && exit 1
while [ $# -gt 0 ]; do [ "$1" = --rdb ] && printf 'REDIS0011' > "$2"; shift; done
""",
    # El remoto es una carpeta: <remoto>:<ruta> -> $REMOTO_DIR/<ruta>.
    "rclone": """
echo "rclone $*" >> "$DOBLES_LOG"
for a in "$@"; do ultimo="$a"; done
ruta="$REMOTO_DIR/${ultimo#*:}"
case "$1 $2" in
  "listremotes "*) echo "r2:" ;;
  "lsf --dirs-only") [ "${RCLONE_FALLA:-}" = 1 ] && exit 1; cd "$ruta" && ls -1p | grep / ;;
  "lsf -R") cd "$ruta" && ls -1d */manifest-*.txt ;;
  "purge "*) rm -rf "$ruta" ;;
esac
""",
    # Hace de scripts/backup.sh: deja una copia completa y la "sube".
    "backup-doble": """
echo "backup $1 REDIS_DUMP_PATH=${REDIS_DUMP_PATH:-}" >> "$DOBLES_LOG"
echo "MINIO_HOST=${MINIO_HOST:-}" >> "$DOBLES_LOG"
mkdir -p "$1"
[ "${BACKUP_CODIGO:-0}" = 0 ] || exit "$BACKUP_CODIGO"
echo x > "$1/manifest-1.txt"
[ -z "${REMOTE_BACKUP_URL:-}" ] || cp -R "$1" "$REMOTO_DIR/bucket/copias/"
echo "${BACKUP_IMPRIME:-Backup completado.}"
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
    (tmp_path / "copias").mkdir()
    (tmp_path / "remoto" / "bucket" / "copias").mkdir(parents=True)
    return {
        "PATH": f"{dobles}:{PATH_SISTEMA}",
        "DOBLES_LOG": str(tmp_path / "dobles.log"),
        "REMOTO_DIR": str(tmp_path / "remoto"),
        "BACKUP_DIR": str(tmp_path / "copias"),
        "BACKUP_SH": str(dobles / "backup-doble"),
        "BACKUP_LOCK": str(tmp_path / "lock"),
        "CRONTAB": str(tmp_path / "crontab"),
        "PG_HOST": "db",
        "PG_BACKUP_PASSWORD": "clave-que-no-se-imprime",
        "BACKUP_AGE_RECIPIENT": "age1doble",
        "REMOTE_BACKUP_URL": "rclone:r2:bucket/copias",
    }


def _correr(script: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        ["/bin/bash", str(script)],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def _copia(carpeta: Path, dia: str, *, completa: bool = True) -> None:
    (carpeta / dia).mkdir()
    if completa:
        (carpeta / dia / "manifest-1.txt").write_text("x", encoding="utf-8")


def _dias(carpeta: Path) -> list[str]:
    return sorted(p.name for p in carpeta.iterdir() if p.is_dir())


# ── entrypoint.sh ────────────────────────────────────────────────────


def test_bien_configurado_programa_la_corrida_y_no_imprime_la_clave(
    entorno: dict[str, str],
) -> None:
    r = _correr(ENTRYPOINT, entorno | {"BACKUP_CRON": "30 4 * * *"})

    assert r.returncode == 0, r.stderr
    assert "crond -f" in r.stdout
    crontab = Path(entorno["CRONTAB"]).read_text(encoding="utf-8")
    assert crontab.startswith("30 4 * * * /usr/local/bin/correr-backup ")
    assert entorno["PG_BACKUP_PASSWORD"] not in r.stdout + r.stderr + crontab


@pytest.mark.parametrize(
    ("cambio", "aviso"),
    [
        ({"PG_HOST": ""}, "PG_HOST"),
        ({"PG_BACKUP_PASSWORD": ""}, "PG_BACKUP_PASSWORD"),
        ({"BACKUP_AGE_RECIPIENT": ""}, "BACKUP_AGE_RECIPIENT"),
        ({"BACKUP_AGE_RECIPIENT": "cualquier-cosa"}, "no es una clave publica"),
        ({"BACKUP_AGE_RECIPIENT": "AGE-SECRET-KEY-1X"}, "PRIVADA"),
        ({"REMOTE_BACKUP_URL": ""}, "BACKUP_SOLO_LOCAL=si"),
        ({"REMOTE_BACKUP_URL": "s3://bucket/copias"}, "rclone:<remoto>"),
        ({"REMOTE_BACKUP_URL": "rclone:otro:bucket"}, "RCLONE_CONFIG_"),
        ({"BACKUP_CRON": "0 3 * *"}, "5 campos"),
        ({"BACKUP_RETENCION": "0"}, "BACKUP_RETENCION"),
    ],
)
def test_mal_configurado_no_arranca(
    entorno: dict[str, str], cambio: dict[str, str], aviso: str
) -> None:
    r = _correr(ENTRYPOINT, entorno | cambio)

    assert r.returncode == 2
    assert aviso in r.stderr
    assert "crond" not in r.stdout
    assert "AGE-SECRET-KEY-1X" not in r.stdout + r.stderr


def test_solo_local_hay_que_pedirlo(entorno: dict[str, str]) -> None:
    r = _correr(ENTRYPOINT, entorno | {"REMOTE_BACKUP_URL": "", "BACKUP_SOLO_LOCAL": "si"})

    assert r.returncode == 0, r.stderr
    assert "solo este servidor" in r.stdout


def test_al_arrancar_borra_los_volcados_en_claro_de_una_corrida_interrumpida(
    entorno: dict[str, str],
) -> None:
    dia = Path(entorno["BACKUP_DIR"]) / "2026-01-01"
    _copia(dia.parent, dia.name)
    (dia / ".trabajo.abc").mkdir()
    (dia / ".trabajo.abc" / "ctr_store.sql.gz").write_text("en claro", encoding="utf-8")

    r = _correr(ENTRYPOINT, entorno)

    assert r.returncode == 0, r.stderr
    assert [p.name for p in dia.iterdir()] == ["manifest-1.txt"]


# ── correr-backup.sh ─────────────────────────────────────────────────


def test_una_corrida_buena_termina_en_ok_y_queda_registrada(entorno: dict[str, str]) -> None:
    r = _correr(CORRER, entorno | {"REDIS_HOST": "redis", "REDIS_PASSWORD": "x"})

    assert r.returncode == 0, r.stdout + r.stderr
    ultima = r.stdout.splitlines()[-1]
    assert "RESULTADO OK codigo=0" in ultima
    assert "incluye=bases+redis locales=1 remotas=1 borradas=0" in ultima
    registro = Path(entorno["BACKUP_DIR"]) / ".ultimo-resultado"
    assert registro.read_text(encoding="utf-8").strip() == ultima
    # El snapshot de Redis viaja a backup.sh y no queda en el disco.
    rdb = Path(entorno["DOBLES_LOG"]).read_text().split("REDIS_DUMP_PATH=")[1].splitlines()[0]
    assert rdb
    assert not Path(rdb).exists()


@pytest.mark.parametrize(
    ("host", "esperado"),
    [
        ("proyecto_minio:9100", "10.0.0.7:9100"),
        ("proyecto_minio", "10.0.0.7:9000"),
        ("minio:9000", "minio:9000"),
    ],
)
def test_a_un_minio_con_guion_bajo_se_le_habla_por_ip(
    entorno: dict[str, str], host: str, esperado: str
) -> None:
    """MinIO rechaza un `Host` con guion bajo, y los de EasyPanel lo llevan."""
    r = _correr(CORRER, entorno | {"MINIO_HOST": host, "MINIO_ACCESS_KEY": "x"})

    assert r.returncode == 0, r.stdout + r.stderr
    log = Path(entorno["DOBLES_LOG"]).read_text(encoding="utf-8")
    assert f"MINIO_HOST={esperado}\n" in log


def test_la_retencion_guarda_las_n_copias_mas_nuevas_en_los_dos_lados(
    entorno: dict[str, str], tmp_path: Path
) -> None:
    locales, remotas = tmp_path / "copias", tmp_path / "remoto" / "bucket" / "copias"
    for carpeta in (locales, remotas):
        for n in range(1, 6):
            _copia(carpeta, f"2020-01-0{n}")
        (carpeta / "otra-cosa").mkdir()

    r = _correr(CORRER, entorno | {"BACKUP_RETENCION": "3"})

    assert r.returncode == 0, r.stdout + r.stderr
    for carpeta in (locales, remotas):
        dias = _dias(carpeta)
        assert dias[:2] == ["2020-01-04", "2020-01-05"]
        assert len(dias) == 4  # las dos de arriba, la de hoy y lo que no es una copia
        assert "otra-cosa" in dias
    assert "locales=3 remotas=3 borradas=6" in r.stdout


def test_los_dias_fallidos_no_empujan_afuera_a_las_copias_buenas(
    entorno: dict[str, str], tmp_path: Path
) -> None:
    locales = tmp_path / "copias"
    for n in (1, 2, 3):
        _copia(locales, f"2020-01-0{n}")
    for n in range(4, 9):
        _copia(locales, f"2020-01-0{n}", completa=False)

    r = _correr(CORRER, entorno | {"BACKUP_RETENCION": "3"})

    assert r.returncode == 0, r.stdout + r.stderr
    dias = _dias(locales)
    assert "2020-01-01" not in dias
    assert {"2020-01-02", "2020-01-03"} <= set(dias)


@pytest.mark.parametrize(
    ("cambio", "codigo"),
    [
        ({"BACKUP_CODIGO": "1"}, 1),
        ({"BACKUP_CODIGO": "124"}, 124),
        ({"BACKUP_IMPRIME": "    WARN: bucket x no existe", "MINIO_ACCESS_KEY": "x"}, 3),
        (
            {
                "REDIS_HOST": "redis",
                "REDIS_FALLA": "1",
                "BACKUP_IMPRIME": "  WARN: REDIS_DUMP_PATH no configurado",
            },
            3,
        ),
    ],
)
def test_una_corrida_incompleta_falla_y_no_borra_copias(
    entorno: dict[str, str], tmp_path: Path, cambio: dict[str, str], codigo: int
) -> None:
    locales = tmp_path / "copias"
    for n in range(1, 6):
        _copia(locales, f"2020-01-0{n}")

    r = _correr(CORRER, entorno | cambio | {"BACKUP_RETENCION": "1"})

    assert r.returncode == codigo
    assert f"RESULTADO FALLO codigo={codigo}" in r.stdout
    assert [f"2020-01-0{n}" for n in range(1, 6)] == _dias(locales)[:5]
    assert "purge" not in Path(entorno["DOBLES_LOG"]).read_text(encoding="utf-8")


def test_si_no_se_puede_listar_el_remoto_no_se_borra_nada_ahi(entorno: dict[str, str]) -> None:
    r = _correr(CORRER, entorno | {"RCLONE_FALLA": "1"})

    assert r.returncode == 4
    assert "purge" not in Path(entorno["DOBLES_LOG"]).read_text(encoding="utf-8")


def test_dos_corridas_a_la_vez_no(entorno: dict[str, str]) -> None:
    r = _correr(CORRER, entorno | {"FLOCK_CODIGO": "1"})

    assert r.returncode == 75
    assert "backup " not in Path(entorno["DOBLES_LOG"]).read_text(encoding="utf-8")


def test_los_scripts_no_imprimen_fuera_de_ascii() -> None:
    for script in (ENTRYPOINT, CORRER):
        for n, linea in enumerate(script.read_text(encoding="utf-8").splitlines(), start=1):
            if "echo" in linea.split("#", 1)[0]:
                assert linea.isascii(), f"{script.name}:{n}"
