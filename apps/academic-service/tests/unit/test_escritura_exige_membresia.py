"""Escribir TPs, ejercicios y templates exige ser staff, no solo traer el rol.

EL BUG (auditoria de seguridad 2026-12-21, ANV5-AUTHZ-001)
----------------------------------------------------------
El unico control de estas escrituras era Casbin, y el seed le da
`create/update/delete` sobre `tarea_practica`, `tarea_practica_template` y
`ejercicio` al rol `docente`. Con Clerk TODA cuenta trae ese rol
(`api_gateway/config.py::clerk_base_roles`), asi que un alumno podia editar,
publicar, archivar y borrar TPs de cualquier comision, y reescribir los
`test_cases` de cualquier ejercicio del banco, que son los que corre la
correccion.

EL ARREGLO
----------
- TPs y su composicion de ejercicios: `assert_comision_member` sobre la
  comision de la TP, el mismo control que ya usaban unidades y campus.
- Ejercicios y templates, que no tienen comision: `assert_staff_de_materia`.
  Pasa quien es staff de ALGUNA comision de esa materia. Un ejercicio sin
  `materia_id` pide ser staff de alguna comision cualquiera.
- La supervision (`superadmin`, `docente_admin`) pasa siempre.

Los usuarios de estos tests llevan los roles que emite el gateway en
produccion (`estudiante,docente`): un test de autorizacion con un usuario de un
solo rol no prueba nada en este deploy.

Son unitarios (la sesion y los repositorios son dobles) y viven en `tests/unit/`
a proposito: el CI corre `apps/*/tests/unit/`, no `tests/integration/`.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from academic_service.auth.dependencies import User
from academic_service.services.comision_service import assert_staff_de_materia
from academic_service.services.ejercicio_service import EjercicioService
from academic_service.services.tarea_practica_service import TareaPracticaService
from academic_service.services.tarea_practica_template_service import (
    TareaPracticaTemplateService,
)
from academic_service.services.tp_ejercicio_service import TpEjercicioService
from fastapi import HTTPException
from platform_contracts.academic.ejercicio import EjercicioUpdate

TENANT = uuid4()
COMISION = uuid4()
MATERIA = uuid4()
OTRA_MATERIA = uuid4()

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


def _session(*filas: UUID) -> MagicMock:
    """Doble de la sesion.

    Con los repositorios reemplazados, la unica consulta que llega a
    `session.execute` es la de membresia (`comisiones_del_usuario` o
    `materias_del_usuario`). `filas` son los ids que esa consulta devuelve:
    vacio = el usuario no es staff de nada.
    """
    session = MagicMock()
    session.execute = AsyncMock(
        return_value=MagicMock(all=MagicMock(return_value=[(f,) for f in filas]))
    )
    session.flush = AsyncMock()
    session.refresh = AsyncMock()
    return session


def _tp(estado: str = "draft") -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(), tenant_id=TENANT, comision_id=COMISION, estado=estado, language="python"
    )


def _ejercicio(materia_id: UUID | None = MATERIA) -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(), tenant_id=TENANT, materia_id=materia_id, language="python", test_cases=[]
    )


def _template(estado: str = "published") -> SimpleNamespace:
    return SimpleNamespace(id=uuid4(), tenant_id=TENANT, materia_id=MATERIA, estado=estado)


def _tp_service(session: MagicMock, tp: SimpleNamespace) -> TareaPracticaService:
    svc = TareaPracticaService(session)
    svc.repo = MagicMock()
    svc.repo.get_or_404 = AsyncMock(return_value=tp)
    svc.repo.soft_delete = AsyncMock(return_value=tp)
    svc.repo.create = AsyncMock()
    svc.comisiones = MagicMock()
    svc.comisiones.get_or_404 = AsyncMock(return_value=SimpleNamespace(id=COMISION))
    return svc


def _tp_ejercicio_service(session: MagicMock, tp: SimpleNamespace) -> TpEjercicioService:
    svc = TpEjercicioService(session)
    svc.tp_repo = MagicMock()
    svc.tp_repo.get_or_404 = AsyncMock(return_value=tp)
    svc.ejercicio_repo = MagicMock()
    svc.ejercicio_repo.get_or_404 = AsyncMock()
    svc.pair_repo = MagicMock()
    svc.pair_repo.get_pair = AsyncMock()
    svc.pair_repo.create = AsyncMock()
    return svc


def _ejercicio_service(session: MagicMock, ejercicio: SimpleNamespace) -> EjercicioService:
    svc = EjercicioService(session)
    svc.repo = MagicMock()
    svc.repo.get_or_404 = AsyncMock(return_value=ejercicio)
    svc.repo.soft_delete = AsyncMock(return_value=ejercicio)
    svc.repo.create = AsyncMock()
    return svc


def _template_service(
    session: MagicMock, template: SimpleNamespace
) -> TareaPracticaTemplateService:
    svc = TareaPracticaTemplateService(session)
    svc.repo = MagicMock()
    svc.repo.get_by_id = AsyncMock(return_value=template)
    svc.repo.create = AsyncMock()
    svc.repo.list_instances = AsyncMock(return_value=[])
    return svc


def _sin_escrituras(session: MagicMock, *repos: Any) -> None:
    session.add.assert_not_called()
    session.flush.assert_not_awaited()
    for repo in repos:
        repo.create.assert_not_awaited()


# ── El helper nuevo ────────────────────────────────────────────────────────


class TestStaffDeMateria:
    async def test_sin_ninguna_comision_no_pasa(self) -> None:
        with pytest.raises(HTTPException) as exc:
            await assert_staff_de_materia(_session(), _user(), MATERIA)
        assert exc.value.status_code == 403

    async def test_staff_de_otra_materia_no_pasa(self) -> None:
        with pytest.raises(HTTPException) as exc:
            await assert_staff_de_materia(_session(OTRA_MATERIA), _user(), MATERIA)
        assert exc.value.status_code == 403

    async def test_staff_de_una_comision_de_la_materia_pasa(self) -> None:
        await assert_staff_de_materia(_session(MATERIA), _user(), MATERIA)

    async def test_sin_materia_alcanza_con_ser_staff_de_alguna_comision(self) -> None:
        await assert_staff_de_materia(_session(OTRA_MATERIA), _user(), None)

    async def test_sin_materia_y_sin_comisiones_no_pasa(self) -> None:
        with pytest.raises(HTTPException) as exc:
            await assert_staff_de_materia(_session(), _user(), None)
        assert exc.value.status_code == 403

    async def test_supervision_pasa_sin_consultar(self) -> None:
        session = _session()
        await assert_staff_de_materia(
            session, _user(frozenset({"docente_admin", "docente", "estudiante"})), MATERIA
        )
        session.execute.assert_not_awaited()


# ── Tareas practicas ───────────────────────────────────────────────────────


class TestTareasPracticas:
    """Sin fila en `usuarios_comision` para la comision de la TP: 403 y nada escrito."""

    @pytest.mark.parametrize(
        "llamada",
        [
            lambda s, tp, u: s.create(SimpleNamespace(comision_id=COMISION), u),
            lambda s, tp, u: s.update(tp.id, MagicMock(), u),
            lambda s, tp, u: s.soft_delete(tp.id, u),
            lambda s, tp, u: s.publish(tp.id, u),
            lambda s, tp, u: s.archive(tp.id, u),
            lambda s, tp, u: s.new_version(tp.id, MagicMock(), u),
        ],
        ids=["create", "update", "soft_delete", "publish", "archive", "new_version"],
    )
    async def test_quien_no_es_staff_de_la_comision_no_escribe(self, llamada: Any) -> None:
        session, tp = _session(), _tp(estado="published")
        svc = _tp_service(session, tp)

        with pytest.raises(HTTPException) as exc:
            await llamada(svc, tp, _user())

        assert exc.value.status_code == 403
        assert tp.estado == "published"
        svc.repo.soft_delete.assert_not_awaited()
        _sin_escrituras(session, svc.repo)

    async def test_el_staff_de_la_comision_archiva(self) -> None:
        session, tp = _session(COMISION), _tp(estado="published")

        await _tp_service(session, tp).archive(tp.id, _user())

        assert tp.estado == "archived"

    async def test_la_supervision_archiva_sin_membresia(self) -> None:
        session, tp = _session(), _tp(estado="published")

        await _tp_service(session, tp).archive(
            tp.id, _user(frozenset({"superadmin", "docente", "estudiante"}))
        )

        assert tp.estado == "archived"
        session.execute.assert_not_awaited()


class TestComposicionDeLaTP:
    @pytest.mark.parametrize(
        "llamada",
        [
            lambda s, tp, u: s.add_ejercicio(tp.id, uuid4(), 1, 1, u),
            lambda s, tp, u: s.update_pair(tp.id, uuid4(), 2, None, u),
            lambda s, tp, u: s.remove_ejercicio(tp.id, uuid4(), u),
        ],
        ids=["add_ejercicio", "update_pair", "remove_ejercicio"],
    )
    async def test_quien_no_es_staff_no_toca_los_ejercicios_de_la_tp(self, llamada: Any) -> None:
        session, tp = _session(), _tp(estado="draft")
        svc = _tp_ejercicio_service(session, tp)

        with pytest.raises(HTTPException) as exc:
            await llamada(svc, tp, _user())

        assert exc.value.status_code == 403
        svc.pair_repo.get_pair.assert_not_awaited()
        svc.ejercicio_repo.get_or_404.assert_not_awaited()
        _sin_escrituras(session, svc.pair_repo)

    async def test_la_autorizacion_va_antes_que_el_estado(self) -> None:
        """Una TP publicada daria 409: quien no es staff no debe enterarse del estado."""
        session, tp = _session(), _tp(estado="published")

        with pytest.raises(HTTPException) as exc:
            await _tp_ejercicio_service(session, tp).remove_ejercicio(tp.id, uuid4(), _user())

        assert exc.value.status_code == 403


# ── Banco de ejercicios ────────────────────────────────────────────────────


class TestEjercicios:
    @pytest.mark.parametrize(
        "llamada",
        [
            lambda s, ej, u: s.create(SimpleNamespace(materia_id=MATERIA), u),
            lambda s, ej, u: s.update(ej.id, EjercicioUpdate(titulo="otro titulo"), u),
            lambda s, ej, u: s.soft_delete(ej.id, u),
        ],
        ids=["create", "update", "soft_delete"],
    )
    async def test_quien_no_es_staff_de_la_materia_no_escribe(self, llamada: Any) -> None:
        session, ejercicio = _session(), _ejercicio()
        svc = _ejercicio_service(session, ejercicio)

        with pytest.raises(HTTPException) as exc:
            await llamada(svc, ejercicio, _user())

        assert exc.value.status_code == 403
        svc.repo.soft_delete.assert_not_awaited()
        _sin_escrituras(session, svc.repo)

    async def test_no_se_reescriben_los_casos_de_un_ejercicio_ajeno(self) -> None:
        """El caso del reporte: cambiar lo que corre la correccion."""
        session, ejercicio = _session(OTRA_MATERIA), _ejercicio()
        originales = ejercicio.test_cases
        caso = {
            "id": "c1",
            "name": "caso",
            "type": "stdin_stdout",
            "code": "3",
            "expected": "6",
            "weight": 1.0,
        }

        with pytest.raises(HTTPException) as exc:
            await _ejercicio_service(session, ejercicio).update(
                ejercicio.id, EjercicioUpdate(test_cases=[caso]), _user()
            )

        assert exc.value.status_code == 403
        assert ejercicio.test_cases is originales

    async def test_el_staff_de_la_materia_borra(self) -> None:
        session, ejercicio = _session(MATERIA), _ejercicio()
        svc = _ejercicio_service(session, ejercicio)

        await svc.soft_delete(ejercicio.id, _user())

        svc.repo.soft_delete.assert_awaited_once()

    async def test_ejercicio_sin_materia_lo_edita_el_staff_de_cualquier_comision(self) -> None:
        session, ejercicio = _session(OTRA_MATERIA), _ejercicio(materia_id=None)
        svc = _ejercicio_service(session, ejercicio)

        await svc.soft_delete(ejercicio.id, _user())

        svc.repo.soft_delete.assert_awaited_once()

    async def test_no_se_muda_un_ejercicio_a_una_materia_donde_no_se_es_staff(self) -> None:
        """Staff de MATERIA intenta pasar el ejercicio a OTRA_MATERIA."""
        session, ejercicio = _session(MATERIA), _ejercicio()

        with pytest.raises(HTTPException) as exc:
            await _ejercicio_service(session, ejercicio).update(
                ejercicio.id, EjercicioUpdate(materia_id=OTRA_MATERIA), _user()
            )

        assert exc.value.status_code == 403
        assert ejercicio.materia_id == MATERIA


# ── Templates ──────────────────────────────────────────────────────────────


class TestTemplates:
    @pytest.mark.parametrize(
        "llamada",
        [
            lambda s, t, u: s.create(SimpleNamespace(materia_id=MATERIA), u),
            lambda s, t, u: s.update(t.id, MagicMock(), u),
            lambda s, t, u: s.publish(t.id, u),
            lambda s, t, u: s.archive(t.id, u),
            lambda s, t, u: s.new_version(t.id, MagicMock(), u),
            lambda s, t, u: s.soft_delete(t.id, u),
        ],
        ids=["create", "update", "publish", "archive", "new_version", "soft_delete"],
    )
    async def test_quien_no_es_staff_de_la_materia_no_escribe(self, llamada: Any) -> None:
        session, template = _session(), _template(estado="published")
        svc = _template_service(session, template)

        with pytest.raises(HTTPException) as exc:
            await llamada(svc, template, _user())

        assert exc.value.status_code == 403
        assert template.estado == "published"
        _sin_escrituras(session, svc.repo)

    async def test_el_staff_de_la_materia_archiva(self) -> None:
        session, template = _session(MATERIA), _template(estado="published")

        await _template_service(session, template).archive(template.id, _user())

        assert template.estado == "archived"
