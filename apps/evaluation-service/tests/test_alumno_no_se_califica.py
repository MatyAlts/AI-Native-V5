"""ANV5-AUTHZ-006 contra la base real: el alumno no corrige su propia entrega.

El porque y el arreglo estan en `tests/unit/test_guard_de_correccion.py`,
que corre sin Postgres. Este archivo repite el caso por HTTP, con la app
entera y la fixture `scope_setup` de `conftest.py`, para que el rechazo se
verifique tambien contra `usuarios_comision` de verdad y se compruebe que no
dejo nada escrito.

El alumno se arma con los roles que el gateway emite en produccion
(`estudiante,docente`), no con `alumno_de(key)`, que usa `estudiante` a secas:
con ese rol solo `require_permission` ya lo frenaba y el test no probaba nada.
"""

from __future__ import annotations

from evaluation_service.main import app
from httpx import ASGITransport, AsyncClient

ROLES_DE_PRODUCCION = "estudiante,docente"
CAL_BODY = {"nota_final": 10.0, "feedback_general": "me pongo un diez", "detalle_criterios": []}


def _dueno(scope_setup: dict, key: str) -> dict[str, str]:
    """Headers del dueño de la entrega `key`, con los roles de produccion."""
    uid = scope_setup["alumno_de"](key)["X-User-Id"]
    return scope_setup["headers"](uid, ROLES_DE_PRODUCCION)


def _rechazo_al_dueno(resp) -> None:
    assert resp.status_code == 403, resp.text


async def test_el_alumno_no_califica_su_entrega(scope_setup: dict) -> None:
    """POST /calificar del dueño sobre lo suyo → 403 (era 201)."""
    entrega_id = scope_setup["propia_submitted"]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post(
            f"/api/v1/entregas/{entrega_id}/calificar",
            json=CAL_BODY,
            headers=_dueno(scope_setup, "propia_submitted"),
        )
        estado = await client.get(f"/api/v1/entregas/{entrega_id}", headers=scope_setup["admin"])
    _rechazo_al_dueno(resp)
    assert estado.status_code == 200, estado.text
    assert estado.json()["estado"] == "submitted"


async def test_el_alumno_no_se_cambia_la_nota(scope_setup: dict) -> None:
    """PATCH /calificacion del dueño → 403 (era 200) y la nota no se mueve."""
    entrega_id = scope_setup["ajena_graded"]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.patch(
            f"/api/v1/entregas/{entrega_id}/calificacion",
            json={"nota_final": 10.0},
            headers=_dueno(scope_setup, "ajena_graded"),
        )
        nota = await client.get(
            f"/api/v1/entregas/{entrega_id}/calificacion", headers=scope_setup["admin"]
        )
    _rechazo_al_dueno(resp)
    assert nota.status_code == 200, nota.text
    assert float(nota.json()["nota_final"]) == 5.0


async def test_el_alumno_no_se_reabre_la_entrega(scope_setup: dict) -> None:
    """POST /return del dueño → 403 (era 200) y la entrega sigue calificada."""
    entrega_id = scope_setup["ajena_graded"]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post(
            f"/api/v1/entregas/{entrega_id}/return",
            headers=_dueno(scope_setup, "ajena_graded"),
        )
        estado = await client.get(f"/api/v1/entregas/{entrega_id}", headers=scope_setup["admin"])
    _rechazo_al_dueno(resp)
    assert estado.status_code == 200, estado.text
    assert estado.json()["estado"] == "graded"


async def test_el_alumno_sigue_leyendo_su_entrega_y_su_nota(scope_setup: dict) -> None:
    """El arreglo no le saca al alumno lo que si es suyo: leer."""
    entrega_id = scope_setup["ajena_graded"]
    headers = _dueno(scope_setup, "ajena_graded")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        entrega = await client.get(f"/api/v1/entregas/{entrega_id}", headers=headers)
        nota = await client.get(f"/api/v1/entregas/{entrega_id}/calificacion", headers=headers)
    assert entrega.status_code == 200, entrega.text
    assert nota.status_code == 200, nota.text


async def test_el_docente_de_la_comision_con_roles_de_produccion_califica(
    scope_setup: dict,
) -> None:
    """El flujo legitimo, con la identidad que el gateway emite de verdad."""
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post(
            f"/api/v1/entregas/{scope_setup['propia_submitted']}/calificar",
            json=CAL_BODY,
            headers=scope_setup["docente_prod"],
        )
    assert resp.status_code == 201, resp.text
