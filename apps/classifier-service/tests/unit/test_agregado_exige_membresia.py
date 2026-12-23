"""El agregado de clasificaciones de una comision es de su staff.

EL BUG (auditoria de seguridad 2026-12-21, ANV5-AUTHZ-009)
----------------------------------------------------------
`GET /api/v1/classifications/aggregated` autorizaba con `require_role`, y con
Clerk toda cuenta trae `docente`: cualquiera leia la distribucion y los
promedios de cualquier comision.

EL ARREGLO
----------
La ruta llama a `assert_docente_de_comision` antes de leer: pasa el staff de
esa comision y supervision.

Se llama al handler directamente. Vive en `tests/unit/`, que es lo que corre
el CI.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import pytest
from classifier_service.auth import User, acceso
from classifier_service.config import settings
from classifier_service.routes import classify_ep as ruta
from fastapi import HTTPException

TENANT = UUID("11111111-1111-1111-1111-111111111111")
COM_PROPIA = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
COM_AJENA = UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")


class _LecturaError(Exception):
    """Se llego a la lectura de clasificaciones."""


def _user(roles: set[str]) -> User:
    return User(
        id=uuid4(),
        tenant_id=TENANT,
        email="alguien@utn.edu.ar",
        roles=frozenset(roles),
        realm=str(TENANT),
    )


@pytest.fixture(autouse=True)
def produccion(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "enforce_comision_access", True)
    monkeypatch.setattr(settings, "academic_db_url", "postgresql://x")

    async def _membresia(tenant_id: UUID, user_id: UUID, comision_id: UUID) -> bool:
        return comision_id == COM_PROPIA

    def _sesion(_tenant_id: UUID) -> Any:
        raise _LecturaError

    monkeypatch.setattr(acceso, "es_miembro_de_comision", _membresia)
    monkeypatch.setattr(ruta, "tenant_session", _sesion)


async def test_agregado_rechaza_a_quien_no_es_staff_de_la_comision() -> None:
    with pytest.raises(HTTPException) as exc:
        await ruta.get_aggregated_classifications(
            comision_id=COM_AJENA, period_days=30, user=_user({"estudiante", "docente"})
        )

    assert exc.value.status_code == 403


@pytest.mark.parametrize(
    ("comision", "roles"),
    [(COM_PROPIA, {"estudiante", "docente"}), (COM_AJENA, {"superadmin"})],
    ids=["staff_de_la_comision", "supervision"],
)
async def test_agregado_deja_pasar_al_staff_y_a_supervision(
    comision: UUID, roles: set[str]
) -> None:
    with pytest.raises(_LecturaError):
        await ruta.get_aggregated_classifications(
            comision_id=comision, period_days=30, user=_user(roles)
        )
