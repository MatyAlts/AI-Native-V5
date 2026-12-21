"""El dueno de una entrega no la corrige: calificar es del equipo docente.

EL BUG (auditoria de seguridad 2026-12-21, ANV5-AUTHZ-006)
----------------------------------------------------------
`POST /calificar`, `PATCH /calificacion` y `POST /return` tenian dos controles:
`require_permission("calificacion", ...)`, que deja pasar a quien traiga el rol
`docente`, y `_assert_comision_visible`. Con Clerk TODA cuenta trae `docente`
(`api_gateway/config.py::clerk_base_roles`), y `_assert_comision_visible`
empieza por `if entrega.student_pseudonym == user.id: return`. Ese atajo esta
bien para leer y entregar lo propio. Reusado como unica autorizacion de las
rutas de correccion, dejaba que un alumno se pusiera la nota, se la cambiara
despues de que el docente corrigiera, y se reabriera la entrega. La nota asi
puesta llegaba al Excel de Moodle.

EL ARREGLO
----------
Las tres rutas pasan a `_assert_puede_corregir`: supervision o staff de la
comision de la entrega (`usuarios_comision`). Ser el dueno no alcanza.

`_assert_comision_visible` NO cambia: `test_scope_con_roles_de_produccion.py`
sigue fijando que el alumno lee y entrega lo suyo.

Son unitarios a proposito (la db es un doble), igual que aquel archivo: corren
sin Postgres. La contraparte contra la base real esta en
`tests/test_alumno_no_se_califica.py`.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from evaluation_service.auth.dependencies import User
from evaluation_service.routes import entregas as rutas
from evaluation_service.schemas.entrega import CalificacionCreate, CalificacionUpdate
from fastapi import HTTPException

TENANT = uuid.uuid4()
COMISION = uuid.uuid4()

# Lo que el gateway inyecta HOY para CUALQUIER usuario logueado con Clerk.
ROLES_DE_PRODUCCION = frozenset({"estudiante", "docente"})


def _user(user_id: uuid.UUID, roles: frozenset[str] = ROLES_DE_PRODUCCION) -> User:
    return User(
        id=user_id,
        tenant_id=TENANT,
        email="alguien@utn.edu.ar",
        roles=roles,
        realm=str(TENANT),
    )


def _entrega(dueno: uuid.UUID, estado: str = "submitted"):
    e = MagicMock()
    e.id = uuid.uuid4()
    e.student_pseudonym = dueno
    e.comision_id = COMISION
    e.tenant_id = TENANT
    e.estado = estado
    return e


def _db(hay_membresia: bool):
    """Doble de la sesion: `first()` decide si el user es staff de la comision."""
    db = MagicMock()
    db.execute = AsyncMock(
        return_value=MagicMock(first=MagicMock(return_value=(1,) if hay_membresia else None))
    )
    db.flush = AsyncMock()
    db.refresh = AsyncMock()
    return db


class TestElGuard:
    async def test_el_dueno_sin_membresia_no_corrige(self) -> None:
        """El caso del reporte: el alumno, con los roles que emite el gateway."""
        alumno = uuid.uuid4()

        with pytest.raises(HTTPException) as exc:
            await rutas._assert_puede_corregir(
                _db(hay_membresia=False), _entrega(alumno), _user(alumno)
            )
        # 403 y no 404: el dueno ya sabe que su entrega existe, un 404 no le
        # ocultaria nada y le mentiria sobre el motivo.
        assert exc.value.status_code == 403

    async def test_un_tercero_sin_membresia_recibe_el_404_de_siempre(self) -> None:
        """El docente ajeno sigue sin poder confirmar que la entrega existe."""
        docente, alumno = uuid.uuid4(), uuid.uuid4()

        with pytest.raises(HTTPException) as exc:
            await rutas._assert_puede_corregir(
                _db(hay_membresia=False), _entrega(alumno), _user(docente)
            )
        assert exc.value.status_code == 404
        assert exc.value.detail == "Entrega no existe"

    async def test_el_docente_de_la_comision_corrige(self) -> None:
        docente, alumno = uuid.uuid4(), uuid.uuid4()
        db = _db(hay_membresia=True)

        await rutas._assert_puede_corregir(db, _entrega(alumno), _user(docente))

        db.execute.assert_awaited()

    async def test_el_docente_corrige_su_entrega_de_prueba(self) -> None:
        """«Ver como alumno»: el docente entrega en SU comision y la corrige.

        Lo que habilita es la membresia, no la propiedad. Rechazar al dueno a
        secas le romperia al docente la prueba del flujo completo.
        """
        docente = uuid.uuid4()

        await rutas._assert_puede_corregir(
            _db(hay_membresia=True), _entrega(docente), _user(docente)
        )

    async def test_supervision_corrige_sin_membresia(self) -> None:
        admin, alumno = uuid.uuid4(), uuid.uuid4()
        db = _db(hay_membresia=False)

        await rutas._assert_puede_corregir(
            db,
            _entrega(alumno),
            _user(admin, frozenset({"docente_admin", "estudiante", "docente"})),
        )

        db.execute.assert_not_awaited()


class TestLasTresRutas:
    """Cada ruta de correccion corta al dueno ANTES de leer o escribir nada mas.

    Se llama a la funcion de la ruta directo, con `_get_or_404` reemplazado por
    un doble: lo que se prueba es que la ruta este cableada al guard nuevo y
    que el rechazo ocurra antes de cualquier escritura.
    """

    @pytest.fixture
    def escena(self, monkeypatch: pytest.MonkeyPatch):
        alumno = uuid.uuid4()
        entrega = _entrega(alumno, estado="submitted")
        db = _db(hay_membresia=False)
        monkeypatch.setattr(rutas, "_get_or_404", AsyncMock(return_value=entrega))
        return entrega, db, _user(alumno)

    def _sin_escrituras(self, entrega, db, estado_inicial: str) -> None:
        assert entrega.estado == estado_inicial
        db.add.assert_not_called()
        db.flush.assert_not_awaited()

    async def test_calificar(self, escena) -> None:
        entrega, db, alumno = escena

        with pytest.raises(HTTPException) as exc:
            await rutas.calificar_entrega(
                entrega.id, CalificacionCreate(nota_final=Decimal("10")), user=alumno, db=db
            )

        assert exc.value.status_code == 403
        self._sin_escrituras(entrega, db, "submitted")

    async def test_recalificar(self, escena) -> None:
        entrega, db, alumno = escena
        entrega.estado = "graded"

        with pytest.raises(HTTPException) as exc:
            await rutas.recalificar_entrega(
                entrega.id, CalificacionUpdate(nota_final=Decimal("10")), user=alumno, db=db
            )

        assert exc.value.status_code == 403
        self._sin_escrituras(entrega, db, "graded")

    async def test_devolver(self, escena) -> None:
        entrega, db, alumno = escena
        entrega.estado = "graded"

        with pytest.raises(HTTPException) as exc:
            await rutas.return_entrega(entrega.id, None, user=alumno, db=db)

        assert exc.value.status_code == 403
        self._sin_escrituras(entrega, db, "graded")
