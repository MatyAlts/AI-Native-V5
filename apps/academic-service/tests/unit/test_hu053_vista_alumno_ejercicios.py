"""Aceptación HU-053 (orquestador, antes de construir; el constructor no la modifica).

Criterios acordados con Juani el 29/11/2026.

C04  (P8, verificación) Un alumno inscripto que pide
     `GET /api/v1/tareas-practicas/{id}/ejercicios` recibe SOLO los casos
     públicos y sin `respuesta_pista`, `misconceptions`, `banco_preguntas`,
     `heuristica_cierre`, `anti_patrones` ni `tutor_rules`. Un docente de la
     comisión recibe todo.

Lo que agrega sobre `tests/integration/test_ejercicio_test_case_visibility.py`:
ahí `assert_comision_access` se reemplaza por "staff si el rol es docente". Acá
corre el `assert_comision_access` REAL y solo se simulan las dos consultas de
membresía (`comisiones_del_usuario`, `comisiones_inscriptas_del_usuario`). Y el
alumno trae los roles `{"estudiante", "docente"}`, que es lo que trae toda
cuenta de Clerk (HU-022): lo que lo hace alumno es NO ser staff de esa
comisión, no la falta del rol `docente`. Un saneo decidido por rol en vez de
por membresía le mostraría la solución.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest
from academic_service.auth.dependencies import User, get_current_user, get_db
from academic_service.main import app
from fastapi.testclient import TestClient

TENANT = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
COMISION = UUID("c0c0c0c0-0000-0000-0000-000000000053")

_PUBLICO = {
    "id": "tc-pub",
    "name": "caso publico",
    "type": "stdin_stdout",
    "code": "2 3",
    "expected": "5",
    "is_public": True,
    "weight": 1.0,
}
_OCULTO = {
    "id": "tc-oculto",
    "name": "caso oculto",
    "type": "stdin_stdout",
    "code": "99 1",
    "expected": "RESPUESTA_SECRETA_HU053",
    "is_public": False,
    "weight": 1.0,
}

_CAMPOS_DE_SOLUCION_VACIOS = {
    "respuesta_pista": [],
    "misconceptions": [],
    "banco_preguntas": None,
    "heuristica_cierre": None,
    "anti_patrones": [],
    "tutor_rules": None,
}


def _ejercicio() -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        tenant_id=TENANT,
        titulo="Suma de dos numeros",
        enunciado_md="Leer dos enteros e imprimir su suma.",
        inicial_codigo="# TODO",
        materia_id=uuid4(),
        unidad_tematica="secuenciales",
        dificultad="basica",
        prerequisitos={"sintacticos": [], "conceptuales": []},
        test_cases=[dict(_PUBLICO), dict(_OCULTO)],
        rubrica={"criterios": []},
        tutor_rules={
            "prohibido_dar_solucion": True,
            "forzar_pregunta_antes_de_hint": False,
            "nivel_socratico_minimo": 1,
            "instrucciones_adicionales": "REGLA_TUTOR_HU053",
        },
        banco_preguntas={
            "n1": [
                {
                    "texto": "PREGUNTA_BANCO_HU053",
                    "senal_comprension": "sabe leer",
                    "senal_alerta": "no sabe",
                }
            ],
            "n2": [],
            "n3": [],
            "n4": [],
        },
        misconceptions=[
            {
                "descripcion": "MISCONCEPTION_HU053",
                "probabilidad_estimada": 0.6,
                "pregunta_diagnostica": "que tipo devuelve input()?",
            }
        ],
        respuesta_pista=[{"nivel": 4, "pista": "PISTA_SOLUCION_HU053"}],
        heuristica_cierre={"tests_min_pasados": 1, "heuristica": "HEURISTICA_HU053"},
        anti_patrones=[
            {
                "patron": "ANTIPATRON_HU053",
                "descripcion": "no dar la solucion",
                "mensaje_orientacion": "pregunta",
            }
        ],
        created_by=uuid4(),
        created_via_ai=False,
        created_at=datetime(2026, 11, 1, tzinfo=UTC),
        deleted_at=None,
    )


def _tp() -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        tenant_id=TENANT,
        comision_id=COMISION,
        codigo="TP1",
        titulo="TP",
        enunciado="Resolver...",
        inicial_codigo=None,
        fecha_inicio=None,
        fecha_fin=None,
        peso=Decimal("1.0"),
        rubrica=None,
        test_cases=[],
        permite_pausa=True,
        estado="published",
        version=1,
        parent_tarea_id=None,
        template_id=None,
        has_drift=False,
        created_via_ai=False,
        unidad_id=None,
        created_by=uuid4(),
        created_at=datetime(2026, 11, 1, tzinfo=UTC),
        deleted_at=None,
    )


_SECRETOS = (
    "RESPUESTA_SECRETA_HU053",
    "PISTA_SOLUCION_HU053",
    "MISCONCEPTION_HU053",
    "PREGUNTA_BANCO_HU053",
    "HEURISTICA_HU053",
    "ANTIPATRON_HU053",
    "REGLA_TUTOR_HU053",
)


@pytest.fixture
def cliente(monkeypatch):
    """App con auth y DB simuladas; la membresía la decide `membresia`.

    `assert_comision_access` NO se reemplaza: corre el real.
    """
    from academic_service.services import comision_service
    from academic_service.services.tarea_practica_service import TareaPracticaService
    from academic_service.services.tp_ejercicio_service import TpEjercicioService

    monkeypatch.setattr(
        "academic_service.auth.casbin_setup.check_permission",
        lambda user, resource, action: True,
    )

    membresia: dict[str, set[UUID]] = {"staff": set(), "inscripto": set()}

    async def _staff(session, user_id):
        return set(membresia["staff"])

    async def _inscripto(session, user_id):
        return set(membresia["inscripto"])

    monkeypatch.setattr(comision_service, "comisiones_del_usuario", _staff)
    monkeypatch.setattr(comision_service, "comisiones_inscriptas_del_usuario", _inscripto)

    async def _get(self, tarea_id):
        return _tp()

    async def _list_by_tp(self, tarea_id):
        ej = _ejercicio()
        par = SimpleNamespace(
            id=uuid4(),
            tarea_practica_id=tarea_id,
            ejercicio_id=ej.id,
            orden=1,
            peso_en_tp=Decimal("1.0"),
        )
        return [(par, ej)]

    monkeypatch.setattr(TareaPracticaService, "get", _get)
    monkeypatch.setattr(TpEjercicioService, "list_by_tp", _list_by_tp)

    async def _user() -> User:
        # Toda cuenta de Clerk trae los dos roles (HU-022).
        return User(
            id=uuid4(),
            tenant_id=TENANT,
            email="u@demo.edu",
            roles=frozenset({"estudiante", "docente"}),
            realm=str(TENANT),
        )

    async def _db():
        yield MagicMock()

    app.dependency_overrides[get_current_user] = _user
    app.dependency_overrides[get_db] = _db
    try:
        yield TestClient(app), membresia
    finally:
        app.dependency_overrides.clear()


def test_c04_alumno_inscripto_recibe_solo_publicos_y_sin_material_de_solucion(cliente) -> None:
    client, membresia = cliente
    membresia["inscripto"] = {COMISION}  # inscripto, NO docente de esta comisión

    r = client.get(f"/api/v1/tareas-practicas/{uuid4()}/ejercicios")

    assert r.status_code == 200, r.text
    ej = r.json()[0]["ejercicio"]
    assert [tc["id"] for tc in ej["test_cases"]] == ["tc-pub"]
    assert all(tc["is_public"] for tc in ej["test_cases"])
    for campo, vacio in _CAMPOS_DE_SOLUCION_VACIOS.items():
        assert ej[campo] == vacio, f"{campo} le llega al alumno: {ej[campo]!r}"
    for secreto in _SECRETOS:
        assert secreto not in r.text, f"{secreto} viaja en la respuesta del alumno"
    # Lo que necesita para resolver sí le llega.
    assert ej["enunciado_md"] == "Leer dos enteros e imprimir su suma."
    assert ej["inicial_codigo"] == "# TODO"


def test_c04_docente_de_la_comision_recibe_todo(cliente) -> None:
    client, membresia = cliente
    membresia["staff"] = {COMISION}

    r = client.get(f"/api/v1/tareas-practicas/{uuid4()}/ejercicios")

    assert r.status_code == 200, r.text
    ej = r.json()[0]["ejercicio"]
    assert {tc["id"] for tc in ej["test_cases"]} == {"tc-pub", "tc-oculto"}
    for campo, vacio in _CAMPOS_DE_SOLUCION_VACIOS.items():
        assert ej[campo] != vacio, f"al docente le falta {campo}"
    for secreto in _SECRETOS:
        assert secreto in r.text, f"al docente no le llega {secreto}"


def test_c04_ajeno_a_la_comision_no_recibe_nada(cliente) -> None:
    client, _ = cliente  # ni staff ni inscripto

    r = client.get(f"/api/v1/tareas-practicas/{uuid4()}/ejercicios")

    assert r.status_code == 403
    for secreto in _SECRETOS:
        assert secreto not in r.text
