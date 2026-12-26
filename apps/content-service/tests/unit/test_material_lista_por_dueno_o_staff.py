"""Listar, leer y buscar material es de quien lo subió o del equipo docente de la materia.

`GET /api/v1/materiales` y `GET /api/v1/materiales/{id}` autorizaban por rol, y
con Clerk toda cuenta trae `docente`: cualquiera listaba el material de todo el
tenant. `POST /api/v1/retrieve` aceptaba además roles de persona.

Quién es docente de una materia lo dice el academic-service, con la identidad
de quien llama (misma compuerta que subir material).
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from content_service.auth import dependencies, get_current_user, get_db
from content_service.auth.dependencies import (
    RETRIEVAL_ROLES,
    User,
    assert_lee_material,
    materias_como_staff,
)
from content_service.main import app
from content_service.routes import materiales
from content_service.schemas import RetrievalResponse
from content_service.services.academic_client import AcademicNoDisponibleError
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

TENANT = uuid4()
MATERIA = uuid4()
OTRA_MATERIA = uuid4()
CUENTA = uuid4()
OTRA_CUENTA = uuid4()

# Los roles con los que llega cualquier cuenta en producción.
ROLES_DE_PRODUCCION = frozenset({"estudiante", "docente"})


def _cuenta(roles: frozenset[str] = ROLES_DE_PRODUCCION) -> User:
    return User(id=CUENTA, tenant_id=TENANT, email="c@utn.edu.ar", roles=roles, realm="utn")


def _material(*, materia: UUID = MATERIA, subido_por: UUID = OTRA_CUENTA) -> Any:
    material = MagicMock()
    material.id = uuid4()
    material.materia_id = materia
    material.uploaded_by = subido_por
    return material


def _docente_de(monkeypatch: pytest.MonkeyPatch, materias: list[UUID] | Exception) -> AsyncMock:
    """Reemplaza la consulta al academic-service: es docente de estas materias."""
    doble = AsyncMock()
    if isinstance(materias, Exception):
        doble.side_effect = materias
    else:
        doble.return_value = [(uuid4(), m) for m in materias]
    monkeypatch.setattr(dependencies, "comisiones_como_staff", doble)
    return doble


# ── Leer un material ───────────────────────────────────────────────────


async def test_cuenta_ajena_no_lee_un_material(monkeypatch: pytest.MonkeyPatch) -> None:
    _docente_de(monkeypatch, [OTRA_MATERIA])

    with pytest.raises(HTTPException) as exc:
        await assert_lee_material(_cuenta(), _material())

    # 404 y no 403: no se confirma que el material existe.
    assert exc.value.status_code == 404


async def test_el_dueno_lee_sin_consultar_al_academic(monkeypatch: pytest.MonkeyPatch) -> None:
    doble = _docente_de(monkeypatch, AcademicNoDisponibleError("caido"))

    await assert_lee_material(_cuenta(), _material(subido_por=CUENTA))

    doble.assert_not_awaited()


async def test_un_docente_de_la_materia_lee_lo_que_subio_otro(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _docente_de(monkeypatch, [MATERIA])

    await assert_lee_material(_cuenta(), _material())


async def test_la_supervision_lee_sin_consultar(monkeypatch: pytest.MonkeyPatch) -> None:
    doble = _docente_de(monkeypatch, [])

    await assert_lee_material(_cuenta(frozenset({"superadmin"})), _material())

    doble.assert_not_awaited()


async def test_si_el_academic_no_responde_no_se_lee_lo_ajeno(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _docente_de(monkeypatch, AcademicNoDisponibleError("caido"))

    with pytest.raises(HTTPException) as exc:
        await assert_lee_material(_cuenta(), _material())

    assert exc.value.status_code == 503


async def test_materias_como_staff_junta_las_materias(monkeypatch: pytest.MonkeyPatch) -> None:
    _docente_de(monkeypatch, [MATERIA, MATERIA, OTRA_MATERIA])

    assert await materias_como_staff(_cuenta()) == {MATERIA, OTRA_MATERIA}


# ── Listar ─────────────────────────────────────────────────────────────


class _Base:
    """Guarda la consulta que arma el listado y devuelve una lista vacía."""

    def __init__(self) -> None:
        self.stmt: Any = None

    async def execute(self, stmt: Any) -> Any:
        self.stmt = stmt
        resultado = MagicMock()
        resultado.scalars.return_value.all.return_value = []
        return resultado

    def sql(self) -> str:
        compilada = self.stmt.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
        return str(compilada)


async def _listar(user: User, **filtros: Any) -> _Base:
    db = _Base()
    await materiales.list_materiales(
        materia_id=filtros.get("materia_id"),
        comision_id=filtros.get("comision_id"),
        limit=50,
        cursor=None,
        user=user,
        db=db,
    )
    return db


async def test_el_listado_se_limita_a_lo_propio_y_a_sus_materias(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _docente_de(monkeypatch, [MATERIA])

    sql = (await _listar(_cuenta())).sql()

    assert f"uploaded_by = '{CUENTA}'" in sql
    assert f"materia_id IN ('{MATERIA}')" in sql
    assert " OR " in sql


async def test_sin_materias_el_listado_es_solo_lo_propio(monkeypatch: pytest.MonkeyPatch) -> None:
    _docente_de(monkeypatch, [])

    sql = (await _listar(_cuenta())).sql()

    assert f"uploaded_by = '{CUENTA}'" in sql
    assert "materia_id IN" not in sql


async def test_pedir_una_materia_ajena_no_abre_el_filtro(monkeypatch: pytest.MonkeyPatch) -> None:
    """El filtro pedido se suma al de pertenencia: no lo reemplaza."""
    _docente_de(monkeypatch, [MATERIA])

    sql = (await _listar(_cuenta(), materia_id=OTRA_MATERIA)).sql()

    assert f"materia_id = '{OTRA_MATERIA}'" in sql
    assert f"uploaded_by = '{CUENTA}'" in sql
    assert f"materia_id IN ('{MATERIA}')" in sql


async def test_la_supervision_lista_todo(monkeypatch: pytest.MonkeyPatch) -> None:
    doble = _docente_de(monkeypatch, [])

    sql = (await _listar(_cuenta(frozenset({"docente_admin"})))).sql()

    assert "uploaded_by" not in sql.split("WHERE", 1)[1]
    doble.assert_not_awaited()


async def test_si_el_academic_no_responde_no_se_lista(monkeypatch: pytest.MonkeyPatch) -> None:
    _docente_de(monkeypatch, AcademicNoDisponibleError("caido"))

    with pytest.raises(HTTPException) as exc:
        await _listar(_cuenta())

    assert exc.value.status_code == 503


# ── Las rutas ──────────────────────────────────────────────────────────


@pytest.fixture
def cliente():
    estado: dict[str, Any] = {"user": _cuenta(), "material": None}

    async def _user() -> User:
        return estado["user"]

    async def _db():
        sesion = MagicMock()
        resultado = MagicMock()
        resultado.scalar_one_or_none = MagicMock(side_effect=lambda: estado["material"])
        sesion.execute = AsyncMock(return_value=resultado)
        yield sesion

    app.dependency_overrides[get_current_user] = _user
    app.dependency_overrides[get_db] = _db
    try:
        yield TestClient(app), estado
    finally:
        app.dependency_overrides.clear()


def test_el_detalle_de_un_material_ajeno_es_404(cliente, monkeypatch: pytest.MonkeyPatch) -> None:
    client, estado = cliente
    _docente_de(monkeypatch, [OTRA_MATERIA])
    estado["material"] = _material()

    respuesta = client.get(f"/api/v1/materiales/{uuid4()}")

    assert respuesta.status_code == 404


def test_probar_la_busqueda_exige_ser_docente_de_la_materia(
    cliente, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _ = cliente
    _docente_de(monkeypatch, [OTRA_MATERIA])
    corrio = AsyncMock()
    monkeypatch.setattr("content_service.routes.materiales.RetrievalService.retrieve", corrio)

    respuesta = client.post(
        "/api/v1/materiales/probar-retrieval",
        json={"query": "que es la recursion", "materia_id": str(MATERIA)},
    )

    assert respuesta.status_code == 403
    corrio.assert_not_awaited()


# ── La búsqueda entre servicios ────────────────────────────────────────


def test_la_busqueda_no_acepta_roles_de_persona() -> None:
    assert set(RETRIEVAL_ROLES) == {"tutor_service", "academic_service"}


@pytest.mark.parametrize("roles", [ROLES_DE_PRODUCCION, {"docente_admin"}, {"superadmin"}])
def test_una_persona_no_busca_por_la_ruta_de_servicios(
    cliente, monkeypatch: pytest.MonkeyPatch, roles: set[str]
) -> None:
    client, estado = cliente
    estado["user"] = _cuenta(frozenset(roles))
    corrio = AsyncMock()
    monkeypatch.setattr("content_service.routes.retrieve.RetrievalService.retrieve", corrio)

    respuesta = client.post("/api/v1/retrieve", json={"query": "x", "materia_id": str(MATERIA)})

    assert respuesta.status_code == 403
    corrio.assert_not_awaited()


@pytest.mark.parametrize("rol", ["tutor_service", "academic_service"])
def test_las_cuentas_de_servicio_siguen_buscando(
    cliente, monkeypatch: pytest.MonkeyPatch, rol: str
) -> None:
    client, estado = cliente
    estado["user"] = _cuenta(frozenset({rol}))
    vacia = RetrievalResponse(chunks=[], chunks_used_hash="x", latency_ms=1.0, rerank_applied=False)
    monkeypatch.setattr(
        "content_service.routes.retrieve.RetrievalService.retrieve", AsyncMock(return_value=vacia)
    )

    respuesta = client.post("/api/v1/retrieve", json={"query": "x", "materia_id": str(MATERIA)})

    assert respuesta.status_code == 200
