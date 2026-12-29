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

    # Obligatorio: fuera de desarrollo el gateway no arranca sin secreto.
    assert entorno["GATEWAY_SHARED_SECRET"].startswith("${GATEWAY_SHARED_SECRET:?")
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


def _ajustar(servicio: str, monkeypatch: pytest.MonkeyPatch, *, exigida_a_mano: bool) -> Any:
    """Carga el `Settings` del servicio como en producción, con la firma vieja apagada."""
    modulo = SERVICIOS[servicio][0]
    paquete = servicio.replace("-", "_")
    config = importlib.import_module(f"{paquete}.config")
    monkeypatch.setenv("GATEWAY_SIGNATURE_ACCEPT_LEGACY", "false")
    monkeypatch.setenv("GATEWAY_SHARED_SECRET", SECRETO)
    if exigida_a_mano:
        monkeypatch.setenv("REQUIRE_GATEWAY_SIGNATURE", "true")
    else:
        monkeypatch.delenv("REQUIRE_GATEWAY_SIGNATURE", raising=False)
    # Explícito: no depende del default de ENVIRONMENT de cada servicio. Las
    # demás son las que algunos exigen para arrancar fuera de desarrollo.
    monkeypatch.setenv("ENVIRONMENT", "production")
    # El conftest de analytics la deja en "false" para todo el proceso de CI.
    monkeypatch.setenv("ENFORCE_COMISION_ACCESS", "true")
    monkeypatch.setenv("INTERNAL_SERVICE_TOKEN", "token-interno-para-tests")
    for base in ("ACADEMIC_DB_URL", "CTR_STORE_URL", "CTR_DB_URL", "CLASSIFIER_DB_URL"):
        monkeypatch.setenv(base, "postgresql+asyncpg://u:p@db:5432/x")
    monkeypatch.setenv("CONTENT_DB_URL", "postgresql+asyncpg://u:p@db:5432/x")
    monkeypatch.setenv("ACADEMIC_SERVICE_URL", "http://academic-service:8002")
    monkeypatch.setenv("S3_ACCESS_KEY", "clave-propia")
    monkeypatch.setenv("S3_SECRET_KEY", "secreto-propio-para-tests")
    monkeypatch.setenv("EXPORT_WORKER_SALT", "salt-propia-para-tests")
    ajustes: Any = config.Settings()
    assert ajustes.gateway_signature_accept_legacy is False
    # analytics-service lee `config.settings` en cada pedido; el resto lo importa.
    auth = importlib.import_module(modulo)
    monkeypatch.setattr(auth if hasattr(auth, "settings") else config, "settings", ajustes)
    return ajustes


@pytest.mark.parametrize("exigida_a_mano", [True, False])
@pytest.mark.parametrize("servicio", sorted(SERVICIOS))
def test_con_la_firma_vieja_apagada_por_variable_entra_la_nueva(
    servicio: str, exigida_a_mano: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    modulo, dependencia = SERVICIOS[servicio]
    _ajustar(servicio, monkeypatch, exigida_a_mano=exigida_a_mano)

    assert _pedir(modulo, dependencia, _headers_del_gateway(con_v2=True)) == 200
    assert _pedir(modulo, dependencia, _headers_del_gateway(con_v2=False)) == 401


# servicio -> pedido de la comprobación negativa del runbook (paso B.3)
RUTAS_DEL_RUNBOOK = {
    "academic-service": ("GET", 8002, "/api/v1/universidades/mine"),
    "ai-gateway": ("GET", 8011, "/api/v1/byok/keys"),
    "analytics-service": ("GET", 8005, "/api/v1/analytics/interrater/aggregate"),
    "classifier-service": ("GET", 8008, "/api/v1/classifications/aggregated"),
    "content-service": ("GET", 8009, "/api/v1/materiales"),
    "ctr-service": ("GET", 8007, "/api/v1/episodes/00000000-0000-0000-0000-000000000000"),
    "evaluation-service": ("GET", 8004, "/api/v1/entregas"),
    "execution-service": ("GET", 8013, "/api/v1/executions/00000000-0000-0000-0000-000000000000"),
    "governance-service": ("GET", 8010, "/api/v1/active_configs"),
    "integrity-attestation-service": ("POST", 8012, "/api/v1/attestations"),
    "tutor-service": ("GET", 8006, "/api/v1/episodes/orden-libre"),
}


@pytest.mark.parametrize("servicio", sorted(SERVICIOS))
def test_la_comprobacion_negativa_del_runbook_da_401(
    servicio: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    metodo, puerto, ruta = RUTAS_DEL_RUNBOOK[servicio]
    runbook = (RAIZ / "docs" / "runbooks" / "activar-email-verificado-y-firma-v2.md").read_text(
        encoding="utf-8"
    )
    assert f"{metodo} {servicio}:{puerto}{ruta}" in runbook
    app = importlib.import_module(f"{servicio.replace('-', '_')}.main").app
    _ajustar(servicio, monkeypatch, exigida_a_mano=False)
    sin_firma = {
        "X-User-Id": str(uuid4()),
        "X-Tenant-Id": str(uuid4()),
        "X-User-Email": "cualquiera@utn.edu.ar",
        "X-User-Roles": "superadmin",
    }

    respuesta = TestClient(app).request(metodo, ruta, headers=sin_firma)

    assert respuesta.status_code == 401, respuesta.text
