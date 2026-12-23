"""Buscar el episodio de un alumno es del propio alumno o de un servicio.

EL BUG (auditoria de seguridad 2026-12-21, ANV5-AUTHZ-009)
----------------------------------------------------------
`GET /episodes/open-match` y `GET /episodes/closed-match` autorizaban con
`require_role(READ_ROLES)`, que incluye `docente`, y con Clerk toda cuenta lo
trae: cualquiera averiguaba si un alumno tenia un episodio de un TP y su id.

EL ARREGLO
----------
Pasan las cuentas de servicio y supervision (`CTR_OVERSIGHT_ROLES`) o quien
pregunta por su propio pseudonimo. El resto recibe 403 antes de consultar.

Se llama a los handlers directamente con una base falsa. Vive en
`tests/unit/`, que es lo que corre el CI.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import pytest
from ctr_service.auth import User
from ctr_service.routes.events import find_closed_episode, find_open_episode
from fastapi import HTTPException

TENANT = UUID("11111111-1111-1111-1111-111111111111")
ALUMNO = UUID("22222222-2222-2222-2222-222222222222")

BUSQUEDAS = [find_open_episode, find_closed_episode]


class _Resultado:
    def scalars(self) -> _Resultado:
        return self

    def all(self) -> list[Any]:
        return []


class _Base:
    def __init__(self) -> None:
        self.consultas = 0

    async def execute(self, _stmt: Any) -> _Resultado:
        self.consultas += 1
        return _Resultado()


def _user(roles: set[str], user_id: UUID | None = None) -> User:
    return User(
        id=user_id or uuid4(),
        tenant_id=TENANT,
        email="alguien@utn.edu.ar",
        roles=frozenset(roles),
        realm=str(TENANT),
    )


@pytest.mark.parametrize("buscar", BUSQUEDAS)
async def test_otra_cuenta_no_puede_buscar_el_episodio_de_un_alumno(buscar: Any) -> None:
    db = _Base()

    with pytest.raises(HTTPException) as exc:
        await buscar(
            student_pseudonym=ALUMNO,
            problema_id=uuid4(),
            ejercicio_id=None,
            user=_user({"estudiante", "docente"}),
            db=db,
        )

    assert exc.value.status_code == 403
    assert db.consultas == 0


@pytest.mark.parametrize("buscar", BUSQUEDAS)
@pytest.mark.parametrize(
    "user",
    [
        _user({"tutor_service"}),
        _user({"docente_admin"}),
        _user({"estudiante", "docente"}, user_id=ALUMNO),
    ],
    ids=["tutor_service", "supervision", "el_propio_alumno"],
)
async def test_el_servicio_supervision_y_el_propio_alumno_pueden_buscar(
    buscar: Any, user: User
) -> None:
    db = _Base()

    respuesta = await buscar(
        student_pseudonym=ALUMNO,
        problema_id=uuid4(),
        ejercicio_id=None,
        user=user,
        db=db,
    )

    assert respuesta is None
    assert db.consultas == 1
