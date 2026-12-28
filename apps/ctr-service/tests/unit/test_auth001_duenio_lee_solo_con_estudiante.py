"""ANV5-AUTH-001: el dueño lee su episodio trayendo solo `estudiante`.

`assert_puede_leer_episodio` deja pasar al dueño del episodio (el pie de
auditoría y la clasificación al cierre dependen de eso). Pero la ruta tiene
antes un control de rol, `require_role(*READ_ROLES)`, que el alumno pasaba solo
porque toda cuenta de Clerk traía `docente`. Con `DOCENTE_POR_MEMBRESIA` el
alumno trae solo `estudiante` y ese control lo cortaba antes de mirar de quién
es el episodio.

`estudiante` en `READ_ROLES` no abre nada por sí solo: cada ruta que usa esa
lista comprueba después el objeto.
"""

from __future__ import annotations

import inspect
from uuid import UUID, uuid4

import pytest
from ctr_service.auth import dependencies as deps
from ctr_service.auth.dependencies import READ_ROLES, User, require_role
from ctr_service.routes import events as events_route
from fastapi import HTTPException

TENANT = UUID("11111111-1111-1111-1111-111111111111")


def _user(roles: set[str], uid: UUID | None = None) -> User:
    return User(
        id=uid or uuid4(),
        tenant_id=TENANT,
        email="x@y.z",
        roles=frozenset(roles),
        realm=str(TENANT),
    )


async def test_el_control_de_rol_de_lectura_deja_pasar_a_solo_estudiante() -> None:
    alumno = _user({"estudiante"})
    assert await require_role(*READ_ROLES)(user=alumno) is alumno


async def test_sin_ningun_rol_de_lectura_sigue_403() -> None:
    with pytest.raises(HTTPException) as exc:
        await require_role(*READ_ROLES)(user=_user({"otro"}))
    assert exc.value.status_code == 403


async def test_solo_estudiante_no_lee_un_episodio_ajeno(monkeypatch) -> None:
    """Con el rol adentro, lo que separa es el objeto: dueño o miembro."""
    monkeypatch.setattr(deps.settings, "enforce_comision_access", True)
    monkeypatch.setattr(deps.settings, "academic_db_url", "postgresql://x")

    async def _no_es_miembro(tenant_id: UUID, user_id: UUID, comision_id: UUID) -> bool:
        return False

    monkeypatch.setattr(deps, "_is_comision_member", _no_es_miembro)

    class _Ep:
        student_pseudonym = uuid4()
        comision_id = uuid4()

    with pytest.raises(HTTPException) as exc:
        await deps.assert_puede_leer_episodio(_user({"estudiante"}), _Ep())
    assert exc.value.status_code == 403

    duenio = _user({"estudiante"}, uid=_Ep.student_pseudonym)
    await deps.assert_puede_leer_episodio(duenio, _Ep())


def test_solo_estudiante_no_busca_episodios_de_otro_alumno() -> None:
    alumno = _user({"estudiante"})
    with pytest.raises(HTTPException) as exc:
        events_route._assert_puede_buscar_episodios_de(alumno, uuid4())
    assert exc.value.status_code == 403
    events_route._assert_puede_buscar_episodios_de(alumno, alumno.id)


def test_toda_ruta_con_el_control_de_rol_de_lectura_comprueba_el_objeto() -> None:
    """Si aparece una ruta con `READ_ROLES` sin control de objeto, `estudiante`
    en esa lista pasaría a alcanzar. Las cuatro de hoy lo tienen."""
    controles = ("assert_puede_leer_episodio", "_assert_puede_buscar_episodios_de")
    con_rol_de_lectura = [
        f
        for _, f in inspect.getmembers(events_route, inspect.iscoroutinefunction)
        if "require_role(*READ_ROLES)" in inspect.getsource(f)
    ]
    assert len(con_rol_de_lectura) == 4
    for f in con_rol_de_lectura:
        assert any(c in inspect.getsource(f) for c in controles), f.__name__
