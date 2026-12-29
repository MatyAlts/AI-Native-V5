"""Cada imagen lleva la version del commit con el que se construyo.

EasyPanel pasa `GIT_SHA` como build arg. Un `ARG` solo existe en la etapa que lo
declara, asi que se mira la etapa final (la que corre). Va despues del ultimo
RUN/COPY: antes, cada commit invalidaria la cache de esas capas.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
SERVICIOS = sorted(RAIZ.glob("apps/*/Dockerfile*"))


def _instrucciones(etapa: str) -> list[str]:
    return [ln.strip() for ln in etapa.splitlines() if re.match(r"^[A-Z]+\s", ln)]


@pytest.mark.parametrize("dockerfile", SERVICIOS, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_la_etapa_final_define_service_version(dockerfile: Path) -> None:
    texto = dockerfile.read_text(encoding="utf-8")
    final = _instrucciones(re.split(r"(?m)^FROM\s", texto)[-1])
    assert "ARG GIT_SHA=" in final
    assert "ENV SERVICE_VERSION=$GIT_SHA" in final
    arg, env = final.index("ARG GIT_SHA="), final.index("ENV SERVICE_VERSION=$GIT_SHA")
    ultima_capa = max(i for i, ln in enumerate(final) if ln.startswith(("RUN ", "COPY ")))
    assert ultima_capa < arg < env


def test_hay_dockerfiles_que_revisar() -> None:
    assert len(SERVICIOS) >= 12


def test_los_frontends_usan_git_sha_si_no_hay_release_explicita() -> None:
    texto = (RAIZ / "infrastructure/frontends.Dockerfile").read_text(encoding="utf-8")
    builder = re.split(r"(?m)^FROM\s", texto)[1]
    assert "ENV VITE_SENTRY_RELEASE=${VITE_SENTRY_RELEASE:-$GIT_SHA}" in builder
    assert builder.index("pnpm install --frozen-lockfile") < builder.index("ARG GIT_SHA=")
