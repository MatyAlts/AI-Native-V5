"""Generar un ejercicio o una TP con IA exige ser staff de la materia.

EL BUG (auditoria de seguridad 2026-12-21, ANV5-AUTHZ-003)
----------------------------------------------------------
`POST /ejercicios/generate` y `POST /tareas-practicas/generate` solo pasaban
por Casbin, que le da `create` al rol `docente`, y con Clerk TODA cuenta trae
ese rol. No guardan nada, pero gastan LLM con la clave de la materia que se
pida y arman el prompt con material de catedra de esa materia. Ademas:

- el de ejercicios, sin `materia_id`, usaba la primera materia del tenant;
- los dos pasaban al RAG el `comision_id` del cuerpo sin comprobarlo;
- el de TPs cargaba la consigna de cualquier template del tenant.

EL ARREGLO
----------
- `assert_staff_de_materia` sobre la materia del pedido, antes de tocar
  governance, RAG o el LLM.
- Sin `materia_id`, se usa una materia donde el que llama es staff.
- `comision_id`, si viene, pide `assert_comision_member`.
- El template solo aporta su consigna si es de la materia del pedido.
- La supervision (`superadmin`, `docente_admin`) pasa siempre.

Los usuarios llevan los roles que emite el gateway en produccion
(`estudiante,docente`). La membresia se controla reemplazando las dos consultas
de `comision_service`; la sesion es un doble. Viven en `tests/unit/`, que es lo
que corre el CI.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import httpx
import pytest
from academic_service.auth.dependencies import User
from academic_service.routes.ejercicios import EjercicioGenerateRequest, generate_ejercicio
from academic_service.routes.tareas_practicas import TPGenerateRequest, generate_tarea_practica
from academic_service.services import comision_service
from fastapi import HTTPException

TENANT = uuid4()
MATERIA = uuid4()
OTRA_MATERIA = uuid4()
COMISION = uuid4()
OTRA_COMISION = uuid4()

# Lo que el gateway inyecta HOY para CUALQUIER usuario logueado con Clerk.
ROLES_DE_PRODUCCION = frozenset({"estudiante", "docente"})


def _user(roles: frozenset[str] = ROLES_DE_PRODUCCION) -> User:
    return User(
        id=uuid4(),
        tenant_id=TENANT,
        email="alguien@utn.edu.ar",
        roles=roles,
        realm=str(TENANT),
    )


class _Db:
    """Doble de la sesion: toda consulta encuentra una fila y queda anotada."""

    def __init__(self) -> None:
        self.sentencias: list[str] = []
        self.fila = MagicMock(id=MATERIA, consigna="CONSIGNA DE LA PLANTILLA")

    async def execute(self, stmt: Any, *_a: Any, **_k: Any) -> Any:
        self.sentencias.append(str(stmt))
        return MagicMock(scalar_one_or_none=MagicMock(return_value=self.fila))


@pytest.fixture
def db() -> Any:
    """Reemplaza `tenant_session` por una sesion doble."""
    sesion = _Db()

    @asynccontextmanager
    async def _tenant_session(_tenant_id: UUID) -> Any:
        yield sesion

    with patch("academic_service.db.tenant_session", _tenant_session):
        yield sesion


@pytest.fixture
def governance() -> Any:
    """Governance que falla: alcanza para saber si la ruta llego hasta ahi.

    Quien pasa la compuerta recibe el 502 de governance; quien no, el 403 y
    governance no se toca.
    """
    cliente = MagicMock()
    cliente.get_prompt = AsyncMock(side_effect=httpx.ConnectError("refused"))
    with patch("academic_service.services.ai_clients.GovernanceClient", return_value=cliente):
        yield cliente


def _staff_de(
    monkeypatch: pytest.MonkeyPatch,
    *,
    materias: set[UUID] | None = None,
    comisiones: set[UUID] | None = None,
) -> None:
    """Fija de que materias y comisiones es staff el usuario. `None` = de ninguna."""

    async def _materias(_session: Any, _user_id: UUID) -> set[UUID]:
        return set(materias or ())

    async def _comisiones(_session: Any, _user_id: UUID) -> set[UUID]:
        return set(comisiones or ())

    monkeypatch.setattr(comision_service, "materias_del_usuario", _materias)
    monkeypatch.setattr(comision_service, "comisiones_del_usuario", _comisiones)


def _pedido_de_ejercicio(**cambios: Any) -> EjercicioGenerateRequest:
    datos: dict[str, Any] = {
        "materia_id": MATERIA,
        "descripcion_nl": "Ejercicio de listas en Python para principiantes.",
        "unidad_tematica": "Estructuras de datos",
    }
    datos.update(cambios)
    return EjercicioGenerateRequest(**datos)


def _pedido_de_tp(**cambios: Any) -> TPGenerateRequest:
    datos: dict[str, Any] = {
        "materia_id": MATERIA,
        "descripcion_nl": "Crear un TP de listas en Python para principiantes.",
    }
    datos.update(cambios)
    return TPGenerateRequest(**datos)


# ── Sin membresia no se genera ────────────────────────────────────────


async def test_generar_un_ejercicio_sin_membresia_da_403_y_no_llega_a_governance(
    monkeypatch: pytest.MonkeyPatch, db: Any, governance: Any
) -> None:
    _staff_de(monkeypatch)

    with pytest.raises(HTTPException) as exc:
        await generate_ejercicio(req=_pedido_de_ejercicio(), user=_user())

    assert exc.value.status_code == 403
    governance.get_prompt.assert_not_awaited()


async def test_generar_una_tp_sin_membresia_da_403_y_no_llega_a_governance(
    monkeypatch: pytest.MonkeyPatch, db: Any, governance: Any
) -> None:
    _staff_de(monkeypatch)

    with pytest.raises(HTTPException) as exc:
        await generate_tarea_practica(req=_pedido_de_tp(), user=_user())

    assert exc.value.status_code == 403
    governance.get_prompt.assert_not_awaited()


async def test_ser_staff_de_otra_materia_no_alcanza(
    monkeypatch: pytest.MonkeyPatch, db: Any, governance: Any
) -> None:
    _staff_de(monkeypatch, materias={OTRA_MATERIA})

    with pytest.raises(HTTPException) as exc_ej:
        await generate_ejercicio(req=_pedido_de_ejercicio(), user=_user())
    with pytest.raises(HTTPException) as exc_tp:
        await generate_tarea_practica(req=_pedido_de_tp(), user=_user())

    assert exc_ej.value.status_code == 403
    assert exc_tp.value.status_code == 403
    governance.get_prompt.assert_not_awaited()


async def test_un_ejercicio_sin_materia_y_sin_membresia_da_403(
    monkeypatch: pytest.MonkeyPatch, db: Any, governance: Any
) -> None:
    """Antes caia a la primera materia del tenant."""
    _staff_de(monkeypatch)

    with pytest.raises(HTTPException) as exc:
        await generate_ejercicio(req=_pedido_de_ejercicio(materia_id=None), user=_user())

    assert exc.value.status_code == 403
    governance.get_prompt.assert_not_awaited()


# ── El staff y la supervision siguen generando ────────────────────────


async def test_el_staff_de_la_materia_pasa_la_compuerta(
    monkeypatch: pytest.MonkeyPatch, db: Any, governance: Any
) -> None:
    _staff_de(monkeypatch, materias={MATERIA})

    with pytest.raises(HTTPException) as exc_ej:
        await generate_ejercicio(req=_pedido_de_ejercicio(), user=_user())
    with pytest.raises(HTTPException) as exc_tp:
        await generate_tarea_practica(req=_pedido_de_tp(), user=_user())

    # 502 = llego a governance, que en este test esta caida.
    assert exc_ej.value.status_code == 502
    assert exc_tp.value.status_code == 502
    assert governance.get_prompt.await_count == 2


@pytest.mark.parametrize("rol", ["superadmin", "docente_admin"])
async def test_la_supervision_pasa_sin_ser_staff(
    monkeypatch: pytest.MonkeyPatch, db: Any, governance: Any, rol: str
) -> None:
    _staff_de(monkeypatch)

    with pytest.raises(HTTPException) as exc:
        await generate_tarea_practica(req=_pedido_de_tp(), user=_user(frozenset({rol})))

    assert exc.value.status_code == 502


async def test_un_ejercicio_sin_materia_usa_una_del_propio_staff(
    monkeypatch: pytest.MonkeyPatch, db: Any, governance: Any
) -> None:
    """No se busca "la primera materia del tenant" para quien no es supervision."""
    _staff_de(monkeypatch, materias={OTRA_MATERIA})

    with pytest.raises(HTTPException) as exc:
        await generate_ejercicio(req=_pedido_de_ejercicio(materia_id=None), user=_user())

    assert exc.value.status_code == 502
    assert db.sentencias == []


# ── La comision y el template del pedido ──────────────────────────────


async def test_una_comision_ajena_en_el_pedido_da_403(
    monkeypatch: pytest.MonkeyPatch, db: Any, governance: Any
) -> None:
    _staff_de(monkeypatch, materias={MATERIA}, comisiones={COMISION})

    with pytest.raises(HTTPException) as exc_ej:
        await generate_ejercicio(req=_pedido_de_ejercicio(comision_id=OTRA_COMISION), user=_user())
    with pytest.raises(HTTPException) as exc_tp:
        await generate_tarea_practica(req=_pedido_de_tp(comision_id=OTRA_COMISION), user=_user())

    assert exc_ej.value.status_code == 403
    assert exc_tp.value.status_code == 403
    governance.get_prompt.assert_not_awaited()


async def test_la_comision_propia_en_el_pedido_pasa(
    monkeypatch: pytest.MonkeyPatch, db: Any, governance: Any
) -> None:
    _staff_de(monkeypatch, materias={MATERIA}, comisiones={COMISION})

    with pytest.raises(HTTPException) as exc:
        await generate_tarea_practica(req=_pedido_de_tp(comision_id=COMISION), user=_user())

    assert exc.value.status_code == 502


async def test_el_template_se_busca_solo_dentro_de_la_materia_del_pedido(
    monkeypatch: pytest.MonkeyPatch, db: Any, governance: Any
) -> None:
    """La consulta del template filtra por materia: uno de otra materia no aparece."""
    _staff_de(monkeypatch, materias={MATERIA})

    with pytest.raises(HTTPException):
        await generate_tarea_practica(req=_pedido_de_tp(template_id=uuid4()), user=_user())

    del_template = [s for s in db.sentencias if "tareas_practicas_templates" in s]
    assert len(del_template) == 1
    assert "tareas_practicas_templates.materia_id" in del_template[0]
