"""ANV5-AUTH-001: `GET /api/v1/interno/staff-vigente`, solo para servicios.

El api-gateway le pregunta al academic-service si un usuario tiene alguna
asignación vigente en `usuarios_comision`, para decidir si emite el rol
`docente` (flag `DOCENTE_POR_MEMBRESIA`).

  - Sin el token interno no se llega: ni sin headers, ni con un token
    equivocado, ni con una identidad de administrador, ni con el servicio sin
    token configurado.
  - Responde solo sí o no, con la regla de vigencia compartida.
  - `docente_admin` cubre todo lo que el seed le da a `docente`: por eso un
    admin del allowlist no necesita además el rol `docente`.
"""

from __future__ import annotations

import contextlib
from typing import Any
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest
from academic_service.config import settings
from academic_service.main import app
from academic_service.routes import interno
from academic_service.seeds.casbin_policies import POLICIES
from academic_service.services.comision_service import tiene_asignacion_vigente
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

TOKEN = "token-interno-para-tests"
TENANT = uuid4()
RUTA = "/api/v1/interno/staff-vigente"

VIGENCIA = (
    "usuarios_comision.deleted_at IS NULL AND "
    "(usuarios_comision.fecha_hasta IS NULL OR usuarios_comision.fecha_hasta >= CURRENT_DATE)"
)


@pytest.fixture
def consultas(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Token configurado y la consulta reemplazada: anota con qué se la llamó."""
    monkeypatch.setattr(settings, "internal_service_token", TOKEN)
    visto: dict[str, Any] = {"es_staff": True, "llamadas": []}

    @contextlib.asynccontextmanager
    async def _tenant_session(tenant_id: UUID):
        visto["tenant"] = tenant_id
        yield "sesion"

    async def _tiene(session: Any, user_id: UUID) -> bool:
        visto["llamadas"].append((session, user_id))
        return visto["es_staff"]

    monkeypatch.setattr(interno, "tenant_session", _tenant_session)
    monkeypatch.setattr(interno, "tiene_asignacion_vigente", _tiene)
    return visto


def _get(headers: dict[str, str], user_id: Any = None) -> Any:
    return TestClient(app).get(RUTA, params={"user_id": str(user_id or uuid4())}, headers=headers)


def _de_servicio() -> dict[str, str]:
    return {"X-Internal-Service-Token": TOKEN, "X-Tenant-Id": str(TENANT)}


# ── No se llega sin el token interno ───────────────────────────────────


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"X-Tenant-Id": str(TENANT)},
        {"X-Internal-Service-Token": "otro", "X-Tenant-Id": str(TENANT)},
        {"X-Internal-Service-Token": "", "X-Tenant-Id": str(TENANT)},
        # Una identidad de administrador como la que arma el gateway no alcanza.
        {
            "X-User-Id": str(uuid4()),
            "X-Tenant-Id": str(TENANT),
            "X-User-Email": "admin@utn.test",
            "X-User-Roles": "superadmin,docente_admin,docente",
        },
    ],
)
def test_sin_token_interno_valido_responde_401(consultas, headers) -> None:
    respuesta = _get(headers)
    assert respuesta.status_code == 401
    assert "es_staff" not in respuesta.text
    assert consultas["llamadas"] == []


def test_con_el_servicio_sin_token_configurado_no_entra_nadie(consultas, monkeypatch) -> None:
    """Un `INTERNAL_SERVICE_TOKEN` vacío no abre la ruta, ni con token vacío."""
    monkeypatch.setattr(settings, "internal_service_token", "")
    assert _get(_de_servicio()).status_code == 401
    assert _get({"X-Tenant-Id": str(TENANT)}).status_code == 401
    assert consultas["llamadas"] == []


# ── Responde sí o no ───────────────────────────────────────────────────


@pytest.mark.parametrize("es_staff", [True, False])
def test_responde_si_o_no_para_el_usuario_y_el_tenant_pedidos(consultas, es_staff) -> None:
    consultas["es_staff"] = es_staff
    usuario = uuid4()
    respuesta = _get(_de_servicio(), usuario)
    assert respuesta.status_code == 200
    assert respuesta.json() == {"es_staff": es_staff}
    # La consulta corre con el RLS del tenant pedido y para ese usuario.
    assert consultas["tenant"] == TENANT
    assert consultas["llamadas"] == [("sesion", usuario)]


def test_tenant_invalido_400_y_user_id_invalido_422(consultas) -> None:
    sin_tenant = {"X-Internal-Service-Token": TOKEN}
    assert _get(sin_tenant).status_code == 400
    assert _get({**sin_tenant, "X-Tenant-Id": "no-es-uuid"}).status_code == 400
    assert _get(_de_servicio(), "no-es-uuid").status_code == 422
    assert consultas["llamadas"] == []


# ── La consulta: regla de vigencia compartida ──────────────────────────


class _Sesion:
    def __init__(self, fila: Any) -> None:
        self.fila = fila
        self.sentencias: list[str] = []

    async def execute(self, stmt: Any, *a: Any, **k: Any) -> MagicMock:
        self.sentencias.append(" ".join(str(stmt.compile(dialect=postgresql.dialect())).split()))
        r = MagicMock()
        r.first.return_value = self.fila
        return r


async def test_la_consulta_mira_la_vigencia_y_no_el_rol_de_la_asignacion() -> None:
    """Una asignación vencida o borrada no cuenta; cualquier rol de staff sí."""
    ses = _Sesion(fila=None)
    assert await tiene_asignacion_vigente(ses, uuid4()) is False  # type: ignore[arg-type]
    sql = ses.sentencias[0]
    assert VIGENCIA in sql
    assert "usuarios_comision.user_id =" in sql
    assert "usuarios_comision.rol" not in sql.split("WHERE", 1)[1]
    assert "LIMIT" in sql


async def test_con_una_fila_vigente_es_staff() -> None:
    assert await tiene_asignacion_vigente(_Sesion(fila=(uuid4(),)), uuid4()) is True  # type: ignore[arg-type]


# ── Por qué un admin del allowlist no necesita el rol `docente` ────────


def test_docente_admin_cubre_todas_las_policies_de_docente() -> None:
    """Con `DOCENTE_POR_MEMBRESIA` un admin sin asignación no recibe `docente`.

    No pierde nada mientras `docente_admin` tenga cada permiso de `docente`
    (`superadmin` saltea el enforcer). Si alguien le da a `docente` un permiso
    que `docente_admin` no tiene, este test avisa: o se lo da también a
    `docente_admin`, o el gateway tiene que volver a dar `docente` a los admins.
    """

    def permisos(rol: str) -> set[tuple[str, str]]:
        return {(obj, act) for sub, _dom, obj, act in POLICIES if sub == f"role:{rol}"}

    assert permisos("docente") - permisos("docente_admin") == set()
    assert permisos("docente")
