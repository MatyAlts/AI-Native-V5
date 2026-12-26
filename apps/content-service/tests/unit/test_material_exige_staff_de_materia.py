"""Subir material a una materia es de su equipo docente.

`POST /api/v1/materiales` autorizaba por rol, y con Clerk toda cuenta trae
`docente`: cualquiera podía subir material a cualquier materia. Ese material es
el que después lee el tutor de los alumnos de esa materia.

El content-service no tiene las tablas de pertenencia (viven en
`academic_main`), así que se lo pregunta al academic-service con la identidad
de la persona: en qué comisiones es docente.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import httpx
import pytest
from content_service.auth import dependencies
from content_service.auth.dependencies import User, assert_staff_de_materia
from content_service.routes import materiales
from content_service.services import academic_client
from content_service.services.academic_client import AcademicNoDisponibleError
from fastapi import HTTPException

TENANT = uuid4()
MATERIA = uuid4()
OTRA_MATERIA = uuid4()
COMISION = uuid4()
COMISION_DE_OTRA_MATERIA = uuid4()
CUENTA = uuid4()

# Los roles con los que llega cualquier cuenta en producción.
ROLES_DE_PRODUCCION = frozenset({"estudiante", "docente"})


def _cuenta(roles: frozenset[str] = ROLES_DE_PRODUCCION) -> User:
    return User(id=CUENTA, tenant_id=TENANT, email="c@utn.edu.ar", roles=roles, realm="utn")


def _con_comisiones(
    monkeypatch: pytest.MonkeyPatch, comisiones: list[tuple[UUID, UUID]] | Exception
) -> AsyncMock:
    """Reemplaza la consulta al academic-service. Pares `(comision_id, materia_id)`."""
    doble = AsyncMock()
    if isinstance(comisiones, Exception):
        doble.side_effect = comisiones
    else:
        doble.return_value = comisiones
    monkeypatch.setattr(dependencies, "comisiones_como_staff", doble)
    return doble


# ── El control ─────────────────────────────────────────────────────────


async def test_cuenta_sin_comisiones_recibe_403(monkeypatch: pytest.MonkeyPatch) -> None:
    _con_comisiones(monkeypatch, [])

    with pytest.raises(HTTPException) as exc:
        await assert_staff_de_materia(_cuenta(), MATERIA)

    assert exc.value.status_code == 403


async def test_el_rol_docente_del_token_no_alcanza(monkeypatch: pytest.MonkeyPatch) -> None:
    _con_comisiones(monkeypatch, [])

    with pytest.raises(HTTPException) as exc:
        await assert_staff_de_materia(_cuenta(frozenset({"docente"})), MATERIA)

    assert exc.value.status_code == 403


async def test_docente_de_otra_materia_recibe_403(monkeypatch: pytest.MonkeyPatch) -> None:
    _con_comisiones(monkeypatch, [(COMISION_DE_OTRA_MATERIA, OTRA_MATERIA)])

    with pytest.raises(HTTPException) as exc:
        await assert_staff_de_materia(_cuenta(), MATERIA)

    assert exc.value.status_code == 403


async def test_docente_de_una_comision_de_la_materia_pasa(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    doble = _con_comisiones(
        monkeypatch, [(COMISION_DE_OTRA_MATERIA, OTRA_MATERIA), (COMISION, MATERIA)]
    )

    await assert_staff_de_materia(_cuenta(), MATERIA)

    doble.assert_awaited_once_with(user_id=CUENTA, tenant_id=TENANT, email="c@utn.edu.ar")


async def test_la_comision_declarada_tiene_que_ser_suya_y_de_la_materia(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _con_comisiones(monkeypatch, [(COMISION, MATERIA), (COMISION_DE_OTRA_MATERIA, OTRA_MATERIA)])

    await assert_staff_de_materia(_cuenta(), MATERIA, COMISION)

    for ajena in (COMISION_DE_OTRA_MATERIA, uuid4()):
        with pytest.raises(HTTPException) as exc:
            await assert_staff_de_materia(_cuenta(), MATERIA, ajena)
        assert exc.value.status_code == 403


async def test_si_el_academic_no_responde_no_se_sube(monkeypatch: pytest.MonkeyPatch) -> None:
    _con_comisiones(monkeypatch, AcademicNoDisponibleError("caido"))

    with pytest.raises(HTTPException) as exc:
        await assert_staff_de_materia(_cuenta(), MATERIA)

    assert exc.value.status_code == 503


async def test_la_supervision_pasa_sin_consultar(monkeypatch: pytest.MonkeyPatch) -> None:
    doble = _con_comisiones(monkeypatch, [])

    await assert_staff_de_materia(_cuenta(frozenset({"docente_admin"})), MATERIA, uuid4())

    doble.assert_not_awaited()


# ── La ruta ────────────────────────────────────────────────────────────


async def test_subir_sin_membresia_da_403_antes_de_leer_el_archivo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _con_comisiones(monkeypatch, [])
    archivo = MagicMock()
    archivo.filename = "apunte.md"
    archivo.read = AsyncMock(return_value=b"# apunte")
    db = MagicMock()

    with pytest.raises(HTTPException) as exc:
        await materiales.upload_material(
            materia_id=MATERIA, file=archivo, comision_id=None, user=_cuenta(), db=db
        )

    assert exc.value.status_code == 403
    archivo.read.assert_not_awaited()
    db.add.assert_not_called()


# ── El cliente ─────────────────────────────────────────────────────────


def _transporte(paginas: list[tuple[int, dict]], pedidos: list[httpx.Request]):
    restantes = list(paginas)

    def _responder(request: httpx.Request) -> httpx.Response:
        pedidos.append(request)
        status, cuerpo = restantes.pop(0)
        return httpx.Response(status, json=cuerpo)

    return httpx.MockTransport(_responder)


def _pagina(comisiones: list[tuple[UUID, UUID]], cursor: str | None = None) -> dict:
    return {
        "data": [{"id": str(c), "materia_id": str(m)} for c, m in comisiones],
        "meta": {"cursor_next": cursor},
    }


@pytest.fixture
def con_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(academic_client.settings, "academic_service_url", "http://academic:8002/")
    monkeypatch.setattr(academic_client.settings, "internal_service_token", "t" * 64)


async def test_el_cliente_pregunta_con_la_identidad_de_la_persona(con_url: None) -> None:
    pedidos: list[httpx.Request] = []
    transporte = _transporte([(200, _pagina([(COMISION, MATERIA)]))], pedidos)

    resultado = await academic_client.comisiones_como_staff(
        user_id=CUENTA, tenant_id=TENANT, email="c@utn.edu.ar", transport=transporte
    )

    assert resultado == [(COMISION, MATERIA)]
    (pedido,) = pedidos
    assert pedido.url.path == "/api/v1/comisiones/mis"
    assert pedido.headers["X-User-Id"] == str(CUENTA)
    assert pedido.headers["X-Tenant-Id"] == str(TENANT)
    # El rol que viaja no habilita nada por sí solo: lo que decide el
    # academic-service es `usuarios_comision`.
    assert pedido.headers["X-User-Roles"] == "estudiante"
    assert pedido.headers["X-Internal-Service-Token"] == "t" * 64


async def test_el_cliente_sigue_el_cursor(con_url: None) -> None:
    pedidos: list[httpx.Request] = []
    siguiente = str(uuid4())
    transporte = _transporte(
        [
            (200, _pagina([(COMISION_DE_OTRA_MATERIA, OTRA_MATERIA)], cursor=siguiente)),
            (200, _pagina([(COMISION, MATERIA)])),
        ],
        pedidos,
    )

    resultado = await academic_client.comisiones_como_staff(
        user_id=CUENTA, tenant_id=TENANT, email="c@utn.edu.ar", transport=transporte
    )

    assert resultado == [(COMISION_DE_OTRA_MATERIA, OTRA_MATERIA), (COMISION, MATERIA)]
    assert pedidos[1].url.params["cursor"] == siguiente


@pytest.mark.parametrize("status", [401, 403, 500])
async def test_el_cliente_no_inventa_una_lista_vacia(con_url: None, status: int) -> None:
    """Un error no es «no tiene comisiones»: quien llama tiene que fallar cerrado."""
    transporte = _transporte([(status, {})], [])

    with pytest.raises(AcademicNoDisponibleError):
        await academic_client.comisiones_como_staff(
            user_id=CUENTA, tenant_id=TENANT, email="c@utn.edu.ar", transport=transporte
        )


async def test_sin_url_configurada_el_cliente_falla(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(academic_client.settings, "academic_service_url", "")

    with pytest.raises(AcademicNoDisponibleError):
        await academic_client.comisiones_como_staff(
            user_id=CUENTA, tenant_id=TENANT, email="c@utn.edu.ar"
        )
