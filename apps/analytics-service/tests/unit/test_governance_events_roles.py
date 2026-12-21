"""`/governance/events` es una vista de todo el tenant: solo para administración.

Con Clerk toda cuenta trae `docente`, así que el rol `docente` (o `estudiante`)
no alcanza: hacen falta `superadmin` o `docente_admin`, que el gateway asigna
solo a los admins configurados.
"""

from __future__ import annotations

import pytest
from analytics_service.main import app
from fastapi.testclient import TestClient

_URL = "/api/v1/analytics/governance/events"
_BASE = {
    "X-Tenant-Id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
    "X-User-Id": "11111111-1111-1111-1111-111111111111",
}


@pytest.fixture
def client() -> TestClient:
    with TestClient(app) as c:
        yield c


@pytest.mark.parametrize(
    "roles",
    [None, "", "estudiante", "docente", "estudiante,docente", "docente_adminx"],
)
def test_sin_rol_de_administracion_da_403(client: TestClient, roles: str | None) -> None:
    headers = dict(_BASE)
    if roles is not None:
        headers["X-User-Roles"] = roles
    r = client.get(_URL, headers=headers)
    assert r.status_code == 403


@pytest.mark.parametrize("roles", ["superadmin", "docente_admin", "docente, docente_admin"])
def test_con_rol_de_administracion_responde(client: TestClient, roles: str) -> None:
    r = client.get(_URL, headers={**_BASE, "X-User-Roles": roles})
    assert r.status_code == 200
    assert r.json()["events"] == []


def test_sin_identidad_sigue_dando_401(client: TestClient) -> None:
    r = client.get(_URL, headers={"X-User-Roles": "superadmin"})
    assert r.status_code == 401


def test_pedagogia_y_governance_usan_el_mismo_chequeo() -> None:
    """Un solo `require_admin`: si alguien cambia los roles, cambian para las dos."""
    from analytics_service import auth
    from analytics_service.routes import analytics, pedagogia

    assert pedagogia.require_admin is auth.require_admin
    assert analytics.require_admin is auth.require_admin
