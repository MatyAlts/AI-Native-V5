"""La politica de contenido de los frontends se genera en el build, solo en modo reporte."""

from __future__ import annotations

import base64
import os
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
SH = shutil.which("sh")

pytestmark = pytest.mark.skipif(SH is None, reason="no hay sh")


def _generar(**variables: str) -> str:
    entorno = {k: v for k, v in os.environ.items() if not k.startswith("VITE_")}
    entorno.update(variables)
    return subprocess.run(  # noqa: S603
        [str(SH), "scripts/generar-csp.sh"],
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
    assert "report-uri https://o1.ingest.example.io/api/42/security/?sentry_key=abc123" in salida


def test_un_dsn_con_otro_formato_no_se_copia_a_la_politica() -> None:
    salida = _generar(VITE_SENTRY_DSN='https://x@h/1"; add_header X "y')
    assert "report-uri" not in salida
    assert "add_header X " not in salida


def test_nginx_incluye_la_politica_y_la_imagen_la_genera() -> None:
    conf = (RAIZ / "infrastructure/nginx-frontends.conf").read_text(encoding="utf-8")
    docker = (RAIZ / "infrastructure/frontends.Dockerfile").read_text(encoding="utf-8")
    assert "include /etc/nginx/csp/*.conf;" in conf
    assert "scripts/generar-csp.sh" in docker
    assert "/etc/nginx/csp/" in docker
