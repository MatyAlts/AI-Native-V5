"""Un material lo borra quien lo subio, no cualquiera con el rol.

EL BUG (auditoria de seguridad 2026-12-21, ANV5-AUTHZ-010)
----------------------------------------------------------
`DELETE /api/v1/materiales/{id}` autorizaba con `require_role("docente", ...)`,
y con Clerk TODA cuenta trae `docente`: cualquier cuenta podia borrar material
subido por otro. La reingesta y la lectura de chunks ya pasaban por
`assert_material_owner`; el borrado habia quedado afuera.

EL ARREGLO
----------
- `delete_material` llama a `assert_material_owner`: 404 a quien no lo subio
  (no revela que existe). La supervision (`superadmin`, `docente_admin`) pasa.
- Un material ya borrado responde 404, igual que en la reingesta. Antes un
  segundo borrado volvia a escribir `deleted_at`.

Los usuarios llevan los roles que emite el gateway en produccion
(`estudiante,docente`). Son unitarios (la sesion es un doble) y viven en
`tests/unit/`, que es lo que corre el CI.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from content_service.auth.dependencies import User
from content_service.routes import materiales as ruta
from fastapi import HTTPException

TENANT = UUID("11111111-1111-1111-1111-111111111111")
DUENO = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")

# Lo que el gateway inyecta HOY para CUALQUIER usuario logueado con Clerk.
ROLES_DE_PRODUCCION = frozenset({"estudiante", "docente"})


def _user(user_id: UUID | None = None, roles: frozenset[str] = ROLES_DE_PRODUCCION) -> User:
    return User(
        id=user_id or uuid4(),
        tenant_id=TENANT,
        email="alguien@utn.edu.ar",
        roles=roles,
        realm=str(TENANT),
    )


def _material(deleted_at: datetime | None = None) -> SimpleNamespace:
    return SimpleNamespace(id=uuid4(), uploaded_by=DUENO, deleted_at=deleted_at)


def _db(material: SimpleNamespace | None) -> MagicMock:
    """Doble de la sesion: la unica consulta de la ruta devuelve `material`."""
    db = MagicMock()
    db.execute = AsyncMock(
        return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=material))
    )
    db.get = AsyncMock(return_value=material)
    db.flush = AsyncMock()
    return db


async def test_quien_no_subio_el_material_recibe_404_y_no_lo_borra() -> None:
    material = _material()
    db = _db(material)

    with pytest.raises(HTTPException) as exc:
        await ruta.delete_material(material.id, user=_user(), db=db)

    assert exc.value.status_code == 404
    assert material.deleted_at is None
    db.flush.assert_not_awaited()


async def test_quien_lo_subio_lo_borra() -> None:
    material = _material()
    db = _db(material)

    await ruta.delete_material(material.id, user=_user(DUENO), db=db)

    assert material.deleted_at is not None
    db.flush.assert_awaited_once()


@pytest.mark.parametrize("rol", ["superadmin", "docente_admin"])
async def test_la_supervision_borra_material_ajeno(rol: str) -> None:
    material = _material()

    await ruta.delete_material(material.id, user=_user(roles=frozenset({rol})), db=_db(material))

    assert material.deleted_at is not None


async def test_un_material_ya_borrado_da_404_y_conserva_su_fecha() -> None:
    borrado_el = datetime(2026, 6, 1, tzinfo=UTC)
    material = _material(deleted_at=borrado_el)
    db = _db(material)

    with pytest.raises(HTTPException) as exc:
        await ruta.delete_material(material.id, user=_user(DUENO), db=db)

    assert exc.value.status_code == 404
    assert material.deleted_at == borrado_el
    db.flush.assert_not_awaited()


async def test_un_material_que_no_existe_da_404() -> None:
    with pytest.raises(HTTPException) as exc:
        await ruta.delete_material(uuid4(), user=_user(DUENO), db=_db(None))

    assert exc.value.status_code == 404
