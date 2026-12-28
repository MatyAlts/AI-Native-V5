"""Aislamiento entre dos tenants en las rutas del ctr-service (ANV5-MT-001).

Dos tenants sinteticos, A y B. Lo que se fija aca (ADR-067):

- nadie del tenant A publica un evento con el `tenant_id` de B, tampoco
  `superadmin`: ese rol administra SU tenant. Hasta este cambio `superadmin`
  estaba exceptuado de la comparacion;
- un pedido legitimo (tenant del evento = tenant de la identidad) sigue
  publicando, y lo que llega al stream lleva el tenant de la identidad;
- las lecturas abren la sesion de base con el tenant de la identidad y las
  busquedas por contexto filtran por ese mismo tenant.

Son unitarios con dobles: no hay base ni Redis. El filtrado por RLS de verdad
lo prueba `scripts/test-aislamiento-cruzado.py` en el job `rls-cuatro-bases`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from ctr_service.auth import User
from ctr_service.auth import dependencies as deps
from ctr_service.routes import events as ruta
from ctr_service.schemas import EventPublishRequest
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

TENANT_A = UUID("aaaaaaaa-0000-4000-8000-00000000000a")
TENANT_B = UUID("bbbbbbbb-0000-4000-8000-00000000000b")


def _usuario(tenant_id: UUID, *roles: str) -> User:
    return User(
        id=uuid4(),
        tenant_id=tenant_id,
        email="alguien@example.org",
        roles=frozenset(roles),
        realm=str(tenant_id),
    )


def _evento(tenant_id: UUID) -> EventPublishRequest:
    return EventPublishRequest(
        event_uuid=uuid4(),
        episode_id=uuid4(),
        tenant_id=tenant_id,
        seq=0,
        event_type="episodio_abierto",
        ts=datetime.now(UTC),
        payload={},
        prompt_system_hash="a" * 64,
        prompt_system_version="v1.0.0",
        classifier_config_hash="b" * 64,
    )


class _ProductorFalso:
    """Guarda lo que se le pide publicar, en vez de escribir en Redis."""

    publicados: list[dict[str, Any]]

    def __init__(self, *_: Any, **__: Any) -> None:
        pass

    async def publish(self, event: dict[str, Any]) -> str:
        type(self).publicados.append(event)
        return "1-0"


@pytest.fixture
def publicados(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    _ProductorFalso.publicados = []
    monkeypatch.setattr(ruta, "EventProducer", _ProductorFalso)
    monkeypatch.setattr(ruta, "_get_redis", object)
    return _ProductorFalso.publicados


# ── Escritura ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("rol", ["superadmin", "tutor_service"])
async def test_nadie_del_tenant_a_publica_un_evento_del_tenant_b(
    publicados: list[dict[str, Any]], rol: str
) -> None:
    with pytest.raises(HTTPException) as exc:
        await ruta.publish_event(_evento(TENANT_B), user=_usuario(TENANT_A, rol))

    assert exc.value.status_code == 403
    assert publicados == []


@pytest.mark.parametrize("rol", ["superadmin", "tutor_service"])
async def test_el_evento_del_propio_tenant_se_publica_con_ese_tenant(
    publicados: list[dict[str, Any]], rol: str
) -> None:
    respuesta = await ruta.publish_event(_evento(TENANT_A), user=_usuario(TENANT_A, rol))

    assert respuesta.message_id == "1-0"
    assert [e["tenant_id"] for e in publicados] == [str(TENANT_A)]


# ── Lectura ───────────────────────────────────────────────────────────


async def test_la_sesion_de_base_se_abre_con_el_tenant_de_la_identidad(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`get_db` fija el tenant de quien pide, tambien si es `superadmin`."""
    abiertas: list[UUID] = []

    class _Sesion:
        async def __aenter__(self) -> str:
            return "sesion"

        async def __aexit__(self, *_: Any) -> None:
            return None

    def _tenant_session(tenant_id: UUID) -> _Sesion:
        abiertas.append(tenant_id)
        return _Sesion()

    monkeypatch.setattr(deps, "tenant_session", _tenant_session)

    async for _ in deps.get_db(_usuario(TENANT_A, "superadmin")):
        pass

    assert abiertas == [TENANT_A]


class _SinFilas:
    def scalars(self) -> _SinFilas:
        return self

    def all(self) -> list[Any]:
        return []


class _BaseQueCaptura:
    def __init__(self) -> None:
        self.stmt: Any = None

    async def execute(self, stmt: Any) -> _SinFilas:
        self.stmt = stmt
        return _SinFilas()


@pytest.mark.parametrize("buscar", [ruta.find_open_episode, ruta.find_closed_episode])
async def test_la_busqueda_por_contexto_filtra_por_el_tenant_de_la_identidad(
    buscar: Any,
) -> None:
    """Un `superadmin` de A busca dentro de A: el filtro no sale del pedido."""
    db = _BaseQueCaptura()

    await buscar(
        student_pseudonym=uuid4(),
        problema_id=uuid4(),
        ejercicio_id=None,
        user=_usuario(TENANT_A, "superadmin"),
        db=db,
    )

    compilada = db.stmt.compile(dialect=postgresql.dialect())
    assert "episodes.tenant_id =" in str(compilada)
    assert TENANT_A in compilada.params.values()
    assert TENANT_B not in compilada.params.values()
