"""Aislamiento entre dos tenants al leer una ejecucion (ANV5-MT-001).

La clave de Redis de una corrida es `exec:run:<execution_id>`, sin tenant: el
id es un UUID al azar y la entrada vive diez minutos. Lo que separa a los
tenants es la comprobacion al LEER: la entrada guarda `owner_id` y `tenant_id`,
y `GET /api/v1/executions/{id}` responde 404 si alguno de los dos no coincide
con la identidad del pedido. Este archivo fija esa comprobacion con dos
tenants sinteticos, para que nadie la quite pensando que el dueno alcanza.

Unitario con dobles: el store se reemplaza por un diccionario.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import pytest
from execution_service.auth import User
from execution_service.routes import executions as ruta
from fastapi import HTTPException

TENANT_A = UUID("aaaaaaaa-0000-4000-8000-00000000000a")
TENANT_B = UUID("bbbbbbbb-0000-4000-8000-00000000000b")
DUENO = UUID("11111111-1111-4111-8111-111111111111")


def _usuario(tenant_id: UUID, user_id: UUID = DUENO, *roles: str) -> User:
    return User(
        id=user_id,
        tenant_id=tenant_id,
        email="alguien@example.org",
        roles=frozenset(roles or {"estudiante"}),
    )


@pytest.fixture
def corrida_del_tenant_b(monkeypatch: pytest.MonkeyPatch) -> UUID:
    execution_id = uuid4()
    entradas: dict[UUID, dict[str, Any]] = {
        execution_id: {
            "state": "done",
            "owner_id": str(DUENO),
            "tenant_id": str(TENANT_B),
            "result": {"stdout": "salida del tenant B"},
        }
    }

    async def _get(eid: UUID, **_: Any) -> dict[str, Any] | None:
        return entradas.get(eid)

    monkeypatch.setattr(ruta.execution_store, "get", _get)
    return execution_id


async def test_el_dueno_en_su_tenant_lee_su_corrida(corrida_del_tenant_b: UUID) -> None:
    respuesta = await ruta.get_execution(corrida_del_tenant_b, user=_usuario(TENANT_B))

    assert respuesta["result"] == {"stdout": "salida del tenant B"}


@pytest.mark.parametrize(
    "roles",
    [("estudiante",), ("docente",), ("superadmin", "docente_admin")],
    ids=["alumno", "docente", "superadmin"],
)
async def test_el_mismo_user_id_en_otro_tenant_recibe_404(
    corrida_del_tenant_b: UUID, roles: tuple[str, ...]
) -> None:
    """Ni el mismo `user_id` ni un rol de administracion cruzan de tenant."""
    with pytest.raises(HTTPException) as exc:
        await ruta.get_execution(corrida_del_tenant_b, user=_usuario(TENANT_A, DUENO, *roles))

    assert exc.value.status_code == 404


async def test_el_404_ajeno_es_el_mismo_que_el_de_una_corrida_que_no_existe(
    corrida_del_tenant_b: UUID,
) -> None:
    with pytest.raises(HTTPException) as ajeno:
        await ruta.get_execution(corrida_del_tenant_b, user=_usuario(TENANT_A))
    with pytest.raises(HTTPException) as no_existe:
        await ruta.get_execution(uuid4(), user=_usuario(TENANT_A))

    assert ajeno.value.status_code == no_existe.value.status_code == 404
    assert ajeno.value.detail == no_existe.value.detail
