"""La politica de contenido de los frontends: se genera en el build y CSP_MODO elige el modo."""

from __future__ import annotations

import base64
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
SH = shutil.which("sh")
_CSP = "Content-Security-Policy"

pytestmark = pytest.mark.skipif(SH is None, reason="no hay sh")


def _generar(modo: str | None = None, **variables: str) -> str:
    entorno = {k: v for k, v in os.environ.items() if not k.startswith("VITE_")}
    entorno.update(variables)
    return subprocess.run(  # noqa: S603
        [str(SH), "scripts/generar-csp.sh", *([modo] if modo else [])],
        cwd=RAIZ,
        env=entorno,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def test_sin_variables_no_hay_origenes_de_terceros_ni_reporte() -> None:
    salida = _generar()
    assert salida.startswith('add_header Content-Security-Policy-Report-Only "')
    assert "connect-src 'self' https://clerk-telemetry.com;" in salida
    assert "report-uri" not in salida
    assert "'unsafe-eval'" not in salida


def test_clerk_y_sentry_salen_de_las_variables_del_build() -> None:
    clave = "pk_test_" + base64.b64encode(b"ejemplo.clerk.accounts.dev$").decode().rstrip("=")
    salida = _generar(
        VITE_CLERK_PUBLISHABLE_KEY=clave,
        VITE_SENTRY_DSN="https://abc123@o1.ingest.example.io/42",
    )
    assert "script-src 'self' 'wasm-unsafe-eval' https://ejemplo.clerk.accounts.dev " in salida
    assert "connect-src 'self' https://ejemplo.clerk.accounts.dev https://o1.ingest" in salida


def test_los_avisos_van_al_propio_sitio_y_no_a_sentry() -> None:
    # El navegador los manda con la direccion completa de la pagina (studentId).
    salida = _generar(VITE_SENTRY_DSN="https://abc123@o1.ingest.example.io/42")
    assert salida.count("report-uri") == 1
    assert salida.endswith('; report-uri /api/v1/avisos-csp" always;\n')
    assert "abc123" not in salida


def test_un_dsn_con_otro_formato_no_se_copia_a_la_politica() -> None:
    salida = _generar(VITE_SENTRY_DSN='https://x@h/1"; add_header X "y')
    assert "report-uri" not in salida
    assert "add_header X " not in salida


def test_los_dos_modos_tienen_las_mismas_reglas() -> None:
    dsn = "https://abc123@o1.ingest.example.io/42"
    reporte = _generar("reporte", VITE_SENTRY_DSN=dsn)
    bloqueo = _generar("bloqueo", VITE_SENTRY_DSN=dsn)
    assert reporte == _generar(VITE_SENTRY_DSN=dsn)
    assert bloqueo.startswith('add_header Content-Security-Policy "')
    assert bloqueo == reporte.replace("Content-Security-Policy-Report-Only", _CSP)


def test_la_api_en_otro_dominio_entra_en_la_politica() -> None:
    for url in ("https://api.example.com", "https://api.example.com/base/"):
        assert "connect-src 'self' https://api.example.com https://clerk" in _generar(
            VITE_API_URL=url
        )
    assert " http://localhost:8000 " in _generar(VITE_API_URL="http://localhost:8000")
    for url in ("", "/api", 'https://h/"; add_header X "y', "https://h.example;x"):
        assert _generar(VITE_API_URL=url) == _generar()


def _arrancar(tmp_path: Path, modo: str | None) -> tuple[str, str]:
    """Corre el script de arranque; devuelve la politica activa y el log."""
    (tmp_path / "modos").mkdir()
    (tmp_path / "modos/reporte.conf").write_text("R", encoding="utf-8")
    (tmp_path / "modos/bloqueo.conf").write_text("B", encoding="utf-8")
    (tmp_path / "activa.conf").write_text("anterior", encoding="utf-8")
    entorno = {k: v for k, v in os.environ.items() if k != "CSP_MODO"}
    entorno["CSP_DIR"] = tmp_path.as_posix()
    if modo is not None:
        entorno["CSP_MODO"] = modo
    corrida = subprocess.run(  # noqa: S603
        [str(SH), "infrastructure/csp-modo.sh"],
        cwd=RAIZ,
        env=entorno,
        capture_output=True,
        text=True,
        check=True,
    )
    return (tmp_path / "activa.conf").read_text(encoding="utf-8"), corrida.stderr


@pytest.mark.parametrize(
    ("modo", "activa"), [(None, "R"), ("", "R"), ("reporte", "R"), ("bloqueo", "B")]
)
def test_csp_modo_elige_la_politica_al_arrancar(
    tmp_path: Path, modo: str | None, activa: str
) -> None:
    politica, log = _arrancar(tmp_path, modo)
    assert politica == activa
    assert "[ERROR]" not in log


@pytest.mark.parametrize("modo", ["bloquear", "BLOQUEO", "../otra"])
def test_un_modo_desconocido_queda_en_reporte_y_lo_dice(tmp_path: Path, modo: str) -> None:
    politica, log = _arrancar(tmp_path, modo)
    assert politica == "R"
    assert "[ERROR]" in log
    assert "reporte" in log
    assert "bloqueo" in log


def test_la_imagen_trae_los_dos_modos_con_reporte_activo() -> None:
    conf = (RAIZ / "infrastructure/nginx-frontends.conf").read_text(encoding="utf-8")
    docker = (RAIZ / "infrastructure/frontends.Dockerfile").read_text(encoding="utf-8")
    assert "include /etc/nginx/csp/activa.conf;" in conf
    assert "generar-csp.sh reporte > /csp/modos/reporte.conf" in docker
    assert "generar-csp.sh bloqueo > /csp/modos/bloqueo.conf" in docker
    assert "cp /csp/modos/reporte.conf /csp/activa.conf" in docker
    # Sin permiso de ejecucion, nginx saltea el script y solo lo anota en el log.
    assert re.search(
        r"COPY --chmod=755 infrastructure/csp-modo\.sh /docker-entrypoint\.d/\S+\.sh\n", docker
    )


def test_el_marco_tiene_su_propia_politica() -> None:
    conf = (RAIZ / "infrastructure/nginx-frontends.conf").read_text(encoding="utf-8")
    docker = (RAIZ / "infrastructure/frontends.Dockerfile").read_text(encoding="utf-8")
    marco = conf.split("location /aislado/ {", 1)[1].split("\n    }", 1)[0]
    assert "try_files $uri =404;" in marco
    assert (
        "add_header Content-Security-Policy \"sandbox allow-scripts; frame-ancestors 'self'\" always;"
        in marco
    )
    assert "X-Frame-Options" not in marco
    assert 'X-Content-Type-Options "nosniff"' in marco
    assert 'Cache-Control "no-cache"' in marco
    assert re.search(r"COPY packages/ui/aislado/ +/usr/share/nginx/html/aislado/", docker)


def test_hsts_en_todas_las_respuestas_y_sin_subdominios() -> None:
    conf = (RAIZ / "infrastructure/nginx-frontends.conf").read_text(encoding="utf-8")
    linea = 'add_header Strict-Transport-Security "max-age=2592000" always;'
    # nginx no hereda los add_header del server si la location define alguno.
    servidor, *locations = re.split(r"\n    location ", conf)
    assert servidor.count(linea) == 1
    for bloque in locations:
        cuerpo = bloque.split("\n    }", 1)[0]
        assert cuerpo.count(linea) == (1 if "add_header" in cuerpo else 0), cuerpo[:40]


def test_nginx_deja_pasar_los_avisos_sin_basic_auth_ni_datos_del_pedido() -> None:
    conf = (RAIZ / "infrastructure/nginx-frontends.conf").read_text(encoding="utf-8")
    api = conf.split("location /api/ {", 1)[1].split("\n    }", 1)[0]
    avisos = conf.split("location = /api/v1/avisos-csp {", 1)[1].split("\n    }", 1)[0]

    assert "auth_basic " in api
    assert "auth_basic" not in avisos
    assert "access_log off;" in avisos
    assert "error_log /dev/null" in avisos
    assert "client_max_body_size 16k;" in avisos
    for nombre in ("Cookie", "Referer", "Authorization"):
        assert re.search(rf'proxy_set_header {nombre} +"";', avisos), nombre
    # Todo encabezado que /api/ vacia, tambien se vacia aca.
    vacios = set(re.findall(r'proxy_set_header (\S+) +"";', api))
    assert vacios
    assert vacios <= set(re.findall(r'proxy_set_header (\S+) +"";', avisos))
