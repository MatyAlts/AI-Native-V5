"""Las dos activaciones de auth llegan a cada servicio con una variable.

`EMAIL_VERIFIED_REQUIRED` (api-gateway) y `GATEWAY_SIGNATURE_ACCEPT_LEGACY`
(todos los servicios internos) se prenden desde el entorno. Acá se fija que el
compose de producción las pasa a los contenedores, con el default del código, y
que con la firma vieja apagada cada servicio sigue aceptando la firma nueva.
No necesita base ni red.
"""

from __future__ import annotations

import importlib
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
import yaml
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from platform_observability import sign_headers, sign_headers_v2

RAIZ = Path(__file__).resolve().parents[2]
COMPOSE = yaml.safe_load(
    (RAIZ / "infrastructure" / "docker-compose.prod.yml").read_text(encoding="utf-8")
)
SECRETO = "secreto-compartido-para-tests"

# servicio -> (módulo de auth, dependencia de FastAPI)
SERVICIOS = {
    "academic-service": ("academic_service.auth.dependencies", "get_current_user"),
    "ai-gateway": ("ai_gateway.auth", "require_gateway_auth"),
    "analytics-service": ("analytics_service.auth", "require_gateway_auth"),
    "classifier-service": ("classifier_service.auth.gateway_auth", "require_gateway_auth"),
    "content-service": ("content_service.auth.dependencies", "get_current_user"),
    "ctr-service": ("ctr_service.auth.dependencies", "get_current_user"),
    "evaluation-service": ("evaluation_service.auth.dependencies", "get_current_user"),
    "execution-service": ("execution_service.auth", "get_current_user"),
    "governance-service": ("governance_service.auth", "require_gateway_auth"),
    "integrity-attestation-service": (
        "integrity_attestation_service.auth",
        "require_gateway_auth",
    ),
    "tutor-service": ("tutor_service.auth.dependencies", "get_current_user"),
}
# Estos dos no están en el compose: se despliegan aparte.
FUERA_DEL_COMPOSE = {"execution-service", "integrity-attestation-service"}
EN_COMPOSE = sorted(set(SERVICIOS) - FUERA_DEL_COMPOSE)


def test_la_lista_cubre_a_todos_los_servicios_que_verifican_la_firma() -> None:
    con_ajuste = {
        config.parents[2].name
        for config in (RAIZ / "apps").glob("*/src/*/config.py")
        if "gateway_signature_accept_legacy" in config.read_text(encoding="utf-8")
    }
    assert con_ajuste == set(SERVICIOS)


@pytest.mark.parametrize("servicio", EN_COMPOSE)
def test_el_compose_le_pasa_la_firma_al_servicio(servicio: str) -> None:
    entorno = COMPOSE["services"][servicio]["environment"]

    assert entorno["GATEWAY_SHARED_SECRET"] == "${GATEWAY_SHARED_SECRET:-}"
    assert entorno["GATEWAY_SIGNATURE_ACCEPT_LEGACY"] == "${GATEWAY_SIGNATURE_ACCEPT_LEGACY:-true}"
    # Con el secreto cargado el servicio exige procedencia: las llamadas
    # directas entre servicios necesitan el token, y tiene que haber vía de escape.
    assert entorno["INTERNAL_SERVICE_TOKEN"] == "${INTERNAL_SERVICE_TOKEN:-}"
    assert entorno["REQUIRE_GATEWAY_SIGNATURE"] == "${REQUIRE_GATEWAY_SIGNATURE:-}"


def test_el_compose_le_pasa_las_variables_al_api_gateway() -> None:
    entorno = COMPOSE["services"]["api-gateway"]["environment"]

    assert entorno["GATEWAY_SHARED_SECRET"] == "${GATEWAY_SHARED_SECRET:-}"
    assert entorno["GATEWAY_EMIT_LEGACY_SIGNATURE"] == "${GATEWAY_EMIT_LEGACY_SIGNATURE:-true}"
    assert entorno["EMAIL_VERIFIED_REQUIRED"] == "${EMAIL_VERIFIED_REQUIRED:-false}"
    assert entorno["JWT_EMAIL_VERIFIED_CLAIM"] == "${JWT_EMAIL_VERIFIED_CLAIM:-email_verified}"
    assert entorno["INTERNAL_SERVICE_TOKEN"] == "${INTERNAL_SERVICE_TOKEN:-}"


def _pedir(modulo: str, dependencia: str, headers: dict[str, str]) -> int:
    auth = importlib.import_module(modulo)
    app = FastAPI()

    @app.get("/quien", dependencies=[Depends(getattr(auth, dependencia))])
    def quien() -> dict[str, str]:
        return {}

    return TestClient(app).get("/quien", headers=headers).status_code


def _headers_del_gateway(*, con_v2: bool) -> dict[str, str]:
    user, tenant, roles, ts = str(uuid4()), str(uuid4()), "docente,superadmin", int(time.time())
    email = "docente@utn.edu.ar"
    headers = {
        "X-User-Id": user,
        "X-Tenant-Id": tenant,
        "X-User-Roles": roles,
        "X-User-Email": email,
        "X-User-Email-Verified": "true",
        "X-Gateway-Ts": str(ts),
        "X-Gateway-Signature": sign_headers(SECRETO, user, tenant, roles, ts),
    }
    if con_v2:
        headers["X-Gateway-Signature-V2"] = sign_headers_v2(
            SECRETO, user, tenant, roles, ts, email, True
        )
    return headers


@pytest.mark.parametrize("servicio", sorted(SERVICIOS))
def test_con_la_firma_vieja_apagada_por_variable_entra_la_nueva(
    servicio: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    modulo, dependencia = SERVICIOS[servicio]
    paquete = servicio.replace("-", "_")
    config = importlib.import_module(f"{paquete}.config")
    monkeypatch.setenv("GATEWAY_SIGNATURE_ACCEPT_LEGACY", "false")
    monkeypatch.setenv("GATEWAY_SHARED_SECRET", SECRETO)
    monkeypatch.setenv("REQUIRE_GATEWAY_SIGNATURE", "true")
    ajustes: Any = config.Settings()
    assert ajustes.gateway_signature_accept_legacy is False
    # analytics-service lee `config.settings` en cada pedido; el resto lo importa.
    auth = importlib.import_module(modulo)
    monkeypatch.setattr(auth if hasattr(auth, "settings") else config, "settings", ajustes)

    assert _pedir(modulo, dependencia, _headers_del_gateway(con_v2=True)) == 200
    assert _pedir(modulo, dependencia, _headers_del_gateway(con_v2=False)) == 401
