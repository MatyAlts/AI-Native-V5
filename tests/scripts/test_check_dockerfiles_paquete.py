"""Pruebas de scripts/check-dockerfiles-paquete.py.

Cada imagen de servicio instala solo su paquete (`uv sync --package`) y la
etapa final copia solo lo que usa. Un Dockerfile que vuelve a `--all-packages`
o a copiar el repo entero tiene que fallar el chequeo.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
_RUTA = RAIZ / "scripts" / "check-dockerfiles-paquete.py"
_spec = importlib.util.spec_from_file_location("check_dockerfiles_paquete", _RUTA)
assert _spec is not None and _spec.loader is not None
chequeo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(chequeo)

PAQUETE = "platform-api-gateway"
NECESARIAS = ["apps/api-gateway", "packages/contracts", "packages/observability"]

BUENO = """\
FROM python:3.12-slim AS builder
COPY . /app
WORKDIR /app
RUN --mount=from=ghcr.io/astral-sh/uv:latest,source=/uv,target=/bin/uv \\
    --mount=type=cache,target=/root/.cache/uv \\
    uv sync --package platform-api-gateway --no-dev --frozen

FROM python:3.12-slim
COPY --from=builder /app/.venv /app/.venv
COPY --from=builder /app/packages/contracts /app/packages/contracts
COPY --from=builder /app/packages/observability /app/packages/observability
COPY --from=builder /app/apps/api-gateway /app/apps/api-gateway
USER app
"""


def _errores(texto: str) -> list[str]:
    return chequeo.errores_de(texto, PAQUETE, NECESARIAS)


def test_un_dockerfile_por_paquete_pasa() -> None:
    assert _errores(BUENO) == []


def test_all_packages_falla() -> None:
    malo = BUENO.replace("--package platform-api-gateway", "--all-packages")
    errores = _errores(malo)
    assert any("--all-packages" in e for e in errores)
    assert any("no lleva --package" in e for e in errores)


def test_sync_sin_nombrar_el_paquete_falla() -> None:
    malo = BUENO.replace("--package platform-api-gateway ", "")
    assert any("no lleva --package" in e for e in _errores(malo))


def test_sync_de_otro_paquete_falla() -> None:
    malo = BUENO.replace("platform-api-gateway", "platform-tutor-service")
    assert any("platform-tutor-service" in e for e in _errores(malo))


def test_un_segundo_sync_sin_paquete_falla() -> None:
    malo = BUENO.replace(
        "COPY . /app\n", "RUN uv sync --no-install-project --no-dev --frozen\nCOPY . /app\n"
    )
    assert any("no lleva --package" in e for e in _errores(malo))


def test_sin_frozen_o_sin_no_dev_falla() -> None:
    assert any("--frozen" in e for e in _errores(BUENO.replace(" --frozen", "")))
    assert any("--no-dev" in e for e in _errores(BUENO.replace(" --no-dev", "")))
    assert _errores(BUENO.replace("--frozen", "--locked")) == []


def test_sin_uv_sync_falla() -> None:
    malo = BUENO.replace("uv sync --package platform-api-gateway --no-dev --frozen", "true")
    assert any("ningun `uv sync`" in e for e in _errores(malo))


def test_copiar_el_repo_entero_a_la_imagen_final_falla() -> None:
    malo = BUENO.replace(
        "COPY --from=builder /app/.venv /app/.venv", "COPY --from=builder /app /app"
    )
    assert any("repo entero" in e for e in _errores(malo))
    malo = BUENO.replace("USER app", "COPY . /app\nUSER app")
    assert any("repo entero" in e for e in _errores(malo))


def test_copiar_el_repo_en_la_etapa_de_build_pasa() -> None:
    """uv necesita el workspace completo para resolver: el builder si lo copia."""
    assert "COPY . /app" in BUENO
    assert _errores(BUENO) == []


def test_falta_la_carpeta_de_una_dependencia_del_workspace() -> None:
    malo = BUENO.replace(
        "COPY --from=builder /app/packages/observability /app/packages/observability\n", ""
    )
    assert any("/app/packages/observability" in e for e in _errores(malo))


def test_copiar_solo_el_src_de_una_dependencia_alcanza() -> None:
    con_src = BUENO.replace(
        "COPY --from=builder /app/packages/contracts /app/packages/contracts",
        "COPY --from=builder /app/packages/contracts/src /app/packages/contracts/src",
    )
    assert _errores(con_src) == []


def test_las_dependencias_del_workspace_son_transitivas() -> None:
    paquetes = {
        "a": ("apps/a", ["fastapi", "b"]),
        "b": ("apps/b", ["c"]),
        "c": ("packages/c", ["pydantic"]),
        "d": ("apps/d", []),
    }
    assert chequeo.carpetas_necesarias("a", paquetes) == ["apps/a", "apps/b", "packages/c"]


def test_el_nombre_del_paquete_no_es_el_de_la_carpeta() -> None:
    paquetes = chequeo.paquetes_del_workspace(RAIZ)
    assert paquetes["platform-execution-service"][0] == "apps/execution-service"
    assert paquetes["platform-ops"][0] == "packages/platform-ops"


def test_el_analytics_declara_los_servicios_cuyos_modelos_lee() -> None:
    """Importa `ctr_service`, `classifier_service` y `academic_service`."""
    paquetes = chequeo.paquetes_del_workspace(RAIZ)
    necesarias = chequeo.carpetas_necesarias("platform-analytics-service", paquetes)
    for carpeta in ("apps/academic-service", "apps/classifier-service", "apps/ctr-service"):
        assert carpeta in necesarias


def test_los_dockerfiles_del_repo_pasan() -> None:
    assert chequeo.revisar(RAIZ) == []
    assert len(list(RAIZ.glob("apps/*/Dockerfile*"))) >= 12
