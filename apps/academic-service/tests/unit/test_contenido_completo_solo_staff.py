"""El contenido completo de ejercicios y TPs es para el staff, no para un rol.

EL BUG (auditoria de seguridad 2026-12-21, ANV5-AUTHZ-002)
----------------------------------------------------------
Tres lecturas decidian por rol quien ve los casos de prueba ocultos y el
material de solucion, y con Clerk TODA cuenta trae el rol `docente`
(`api_gateway/config.py::clerk_base_roles`):

- `GET /ejercicios` y `GET /ejercicios/{id}` devolvian el ejercicio completo
  a quien tuviera un rol de `FULL_CONTENT_ROLES`, que incluia `docente`.
- `GET /tareas-practicas/{id}/test-cases` autorizaba `include_hidden` por rol y
  no miraba la comision de la TP.
- `GET /tareas-practicas-templates/{id}/instances` devolvia las TPs con sus
  `test_cases` enteros.

EL ARREGLO
----------
- Banco de ejercicios: vista completa solo para quien es staff de alguna
  comision, para la supervision y para las cuentas de servicio. El resto
  recibia la vista saneada.
- HU-120 (ANV5-AUTHZ-011) lo acoto por materia: el ejercicio lo lee el staff
  VIGENTE de su materia (uno sin materia, cualquier staff vigente), la
  supervision y las cuentas de servicio. El resto recibe 403: ya no hay vista
  saneada del banco. El listado se filtra por las materias de quien pide.
- `test-cases`: `assert_comision_access` sobre la comision de la TP; los
  ocultos son para el staff de esa comision.
- `instances`: `assert_staff_de_materia` sobre la materia del template.

Los usuarios de estos tests llevan los roles que emite el gateway en
produccion (`estudiante,docente`). Son unitarios (sesion y servicios son
dobles) y viven en `tests/unit/` a proposito: el CI corre `apps/*/tests/unit/`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from academic_service.auth.dependencies import User
from academic_service.routes import ejercicios as rutas_ejercicios
from academic_service.routes import tareas_practicas as rutas_tps
from academic_service.routes import tareas_practicas_templates as rutas_templates
from academic_service.services.content_visibility import (
    FULL_CONTENT_ROLES,
    puede_ver_contenido_completo,
)
from fastapi import HTTPException

TENANT = uuid4()
COMISION = uuid4()
OTRA_COMISION = uuid4()
MATERIA = uuid4()
OTRA_MATERIA = uuid4()

# Lo que el gateway inyecta HOY para CUALQUIER usuario logueado con Clerk.
ROLES_DE_PRODUCCION = frozenset({"estudiante", "docente"})

SECRETO = "RESPUESTA_SECRETA_100"
PISTA = "PISTA_SOLUCION: usa int() y +"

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
    "expected": SECRETO,
    "is_public": False,
    "weight": 1.0,
}


def _user(roles: frozenset[str] = ROLES_DE_PRODUCCION) -> User:
    return User(
        id=uuid4(),
        tenant_id=TENANT,
        email="alguien@utn.edu.ar",
        roles=roles,
        realm=str(TENANT),
    )


def _session(*consultas: list[UUID]) -> MagicMock:
    """Doble de la sesion.

    Con los servicios reemplazados, lo unico que llega a `session.execute` son
    las consultas de membresia, en orden. Cada elemento de `consultas` es la
    lista de ids que devuelve una consulta; sin argumentos, el usuario no es
    staff ni esta inscripto en nada.
    """
    session = MagicMock()

    def _resultado(ids: list[UUID]) -> MagicMock:
        filas = [(i,) for i in ids]
        return MagicMock(
            all=MagicMock(return_value=filas),
            first=MagicMock(return_value=filas[0] if filas else None),
        )

    if consultas:
        session.execute = AsyncMock(side_effect=[_resultado(c) for c in consultas])
    else:
        session.execute = AsyncMock(return_value=_resultado([]))
    return session


def _ejercicio() -> SimpleNamespace:
    """Ejercicio con todos los campos, publicos y de solucion."""
    return SimpleNamespace(
        id=uuid4(),
        tenant_id=TENANT,
        titulo="Suma de dos numeros",
        enunciado_md="Leer dos enteros e imprimir su suma.",
        inicial_codigo="# TODO",
        materia_id=MATERIA,
        unidad_tematica="secuenciales",
        dificultad="basica",
        prerequisitos={"sintacticos": [], "conceptuales": []},
        test_cases=[dict(_PUBLICO), dict(_OCULTO)],
        rubrica={"criterios": []},
        tutor_rules={
            "prohibido_dar_solucion": True,
            "forzar_pregunta_antes_de_hint": False,
            "nivel_socratico_minimo": 1,
            "instrucciones_adicionales": None,
        },
        banco_preguntas=None,
        misconceptions=[],
        respuesta_pista=[{"nivel": 4, "pista": PISTA}],
        heuristica_cierre=None,
        anti_patrones=[],
        created_by=uuid4(),
        created_via_ai=False,
        created_at=datetime(2026, 6, 1, tzinfo=UTC),
        deleted_at=None,
    )


def _tp(estado: str = "published") -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        tenant_id=TENANT,
        comision_id=COMISION,
        codigo="TP1",
        titulo="TP monolitica",
        enunciado="Resolver...",
        inicial_codigo=None,
        fecha_inicio=None,
        fecha_fin=None,
        peso=Decimal("1.0"),
        rubrica=None,
        test_cases=[dict(_PUBLICO), dict(_OCULTO)],
        permite_pausa=True,
        language="python",
        estado=estado,
        version=1,
        parent_tarea_id=None,
        template_id=None,
        has_drift=False,
        created_via_ai=False,
        unidad_id=None,
        created_by=uuid4(),
        created_at=datetime(2026, 6, 1, tzinfo=UTC),
        deleted_at=None,
    )


@pytest.fixture
def ejercicio(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Reemplaza `EjercicioService` en la ruta por uno que devuelve un ejercicio."""
    ej = _ejercicio()
    svc = MagicMock()
    svc.get = AsyncMock(return_value=ej)
    svc.list = AsyncMock(return_value=[ej])
    monkeypatch.setattr(rutas_ejercicios, "EjercicioService", lambda _db: svc)
    return ej


def _usar_tp(monkeypatch: pytest.MonkeyPatch, tp: SimpleNamespace) -> None:
    svc = MagicMock()
    svc.get = AsyncMock(return_value=tp)
    monkeypatch.setattr(rutas_tps, "TareaPracticaService", lambda _db: svc)


def _usar_template(monkeypatch: pytest.MonkeyPatch, instancias: list[Any]) -> None:
    svc = MagicMock()
    svc.get = AsyncMock(return_value=SimpleNamespace(id=uuid4(), materia_id=MATERIA))
    svc.list_instances = AsyncMock(return_value=instancias)
    monkeypatch.setattr(rutas_templates, "TareaPracticaTemplateService", lambda _db: svc)


async def _listar(user: User, session: MagicMock) -> Any:
    return await rutas_ejercicios.list_ejercicios(
        limit=50,
        cursor=None,
        unidad_tematica=None,
        dificultad=None,
        created_by=None,
        created_via_ai=None,
        materia_id=None,
        language=None,
        user=user,
        db=session,
    )


# ── El criterio ───────────────────────────────────────────────────────


def test_el_rol_docente_no_esta_entre_los_que_ven_todo() -> None:
    """`docente`, `jtp` y `auxiliar` no alcanzan: los trae cualquiera."""
    assert not ({"docente", "jtp", "auxiliar", "estudiante"} & FULL_CONTENT_ROLES)


async def test_sin_membresia_no_ve_el_contenido_completo() -> None:
    assert await puede_ver_contenido_completo(_session(), _user(), MATERIA) is False


async def test_el_staff_de_la_materia_ve_el_contenido_completo() -> None:
    assert await puede_ver_contenido_completo(_session([MATERIA]), _user(), MATERIA) is True


async def test_el_staff_de_otra_materia_no_ve_el_contenido_completo() -> None:
    """HU-120: antes alcanzaba con ser staff de cualquier comision."""
    sesion = _session([OTRA_MATERIA])
    assert await puede_ver_contenido_completo(sesion, _user(), MATERIA) is False


async def test_sin_materia_alcanza_con_alguna_asignacion_vigente() -> None:
    assert await puede_ver_contenido_completo(_session([uuid4()]), _user(), None) is True
    assert await puede_ver_contenido_completo(_session(), _user(), None) is False


@pytest.mark.parametrize(
    "rol", ["tutor_service", "execution_service", "superadmin", "docente_admin"]
)
async def test_servicios_y_supervision_ven_todo_sin_consultar_membresia(rol: str) -> None:
    """El execution-service corre los casos ocultos y el tutor arma su contexto."""
    session = _session()
    assert await puede_ver_contenido_completo(session, _user(frozenset({rol})), MATERIA) is True
    session.execute.assert_not_awaited()


# ── Banco de ejercicios ───────────────────────────────────────────────


async def test_detalle_de_ejercicio_sin_membresia_da_403(ejercicio: SimpleNamespace) -> None:
    with pytest.raises(HTTPException) as exc:
        await rutas_ejercicios.get_ejercicio(ejercicio.id, user=_user(), db=_session())

    assert exc.value.status_code == 403
    assert SECRETO not in str(exc.value.detail)


async def test_detalle_de_ejercicio_de_otra_materia_da_403(ejercicio: SimpleNamespace) -> None:
    with pytest.raises(HTTPException) as exc:
        await rutas_ejercicios.get_ejercicio(
            ejercicio.id, user=_user(), db=_session([OTRA_MATERIA])
        )

    assert exc.value.status_code == 403


async def test_listado_de_ejercicios_sin_membresia_da_403(ejercicio: SimpleNamespace) -> None:
    # Primera consulta: sus materias. Segunda: si tiene alguna asignacion.
    with pytest.raises(HTTPException) as exc:
        await _listar(_user(), _session([], []))

    assert exc.value.status_code == 403


async def test_listado_de_una_materia_ajena_da_403(ejercicio: SimpleNamespace) -> None:
    with pytest.raises(HTTPException) as exc:
        await rutas_ejercicios.list_ejercicios(
            limit=50,
            cursor=None,
            unidad_tematica=None,
            dificultad=None,
            created_by=None,
            created_via_ai=None,
            materia_id=MATERIA,
            language=None,
            user=_user(),
            db=_session([OTRA_MATERIA]),
        )

    assert exc.value.status_code == 403


async def test_el_staff_ve_el_ejercicio_completo(ejercicio: SimpleNamespace) -> None:
    out = await rutas_ejercicios.get_ejercicio(ejercicio.id, user=_user(), db=_session([MATERIA]))

    assert [tc.id for tc in out.test_cases] == ["tc-pub", "tc-oculto"]
    assert PISTA in out.model_dump_json()


async def test_el_listado_del_staff_se_filtra_por_sus_materias_en_la_consulta(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ej = _ejercicio()
    svc = MagicMock()
    svc.list = AsyncMock(return_value=[ej])
    monkeypatch.setattr(rutas_ejercicios, "EjercicioService", lambda _db: svc)

    listado = await _listar(_user(), _session([MATERIA]))

    assert SECRETO in listado.model_dump_json()
    assert svc.list.await_args.kwargs["materias_permitidas"] == {MATERIA}


async def test_el_execution_service_recibe_los_casos_ocultos(
    ejercicio: SimpleNamespace,
) -> None:
    """Si esto se corta, se rompen la correccion con IA y el Probar de Java."""
    out = await rutas_ejercicios.get_ejercicio(
        ejercicio.id, user=_user(frozenset({"execution_service"})), db=_session()
    )

    assert SECRETO in out.model_dump_json()


# ── Casos de prueba de una TP ─────────────────────────────────────────


async def test_casos_ocultos_de_una_tp_sin_membresia_da_403(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tp = _tp()
    _usar_tp(monkeypatch, tp)

    with pytest.raises(HTTPException) as exc:
        await rutas_tps.get_tarea_practica_test_cases(
            tp.id, include_hidden=True, user=_user(), db=_session()
        )

    assert exc.value.status_code == 403


async def test_casos_de_una_tp_ajena_dan_403_aunque_sean_los_publicos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sin membresia ni inscripcion en la comision de la TP no se lee nada."""
    tp = _tp()
    _usar_tp(monkeypatch, tp)

    with pytest.raises(HTTPException) as exc:
        await rutas_tps.get_tarea_practica_test_cases(
            tp.id, include_hidden=False, user=_user(), db=_session([OTRA_COMISION], [])
        )

    assert exc.value.status_code == 403


async def test_alumno_inscripto_ve_solo_los_casos_publicos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tp = _tp()
    _usar_tp(monkeypatch, tp)
    # Primera consulta: no es staff de nada. Segunda: esta inscripto.
    inscripto = _session([], [COMISION])

    out = await rutas_tps.get_tarea_practica_test_cases(
        tp.id, include_hidden=False, user=_user(), db=inscripto
    )

    assert [tc["id"] for tc in out["test_cases"]] == ["tc-pub"]


async def test_alumno_inscripto_que_pide_los_ocultos_recibe_403(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tp = _tp()
    _usar_tp(monkeypatch, tp)

    with pytest.raises(HTTPException) as exc:
        await rutas_tps.get_tarea_practica_test_cases(
            tp.id, include_hidden=True, user=_user(), db=_session([], [COMISION])
        )

    assert exc.value.status_code == 403


async def test_alumno_inscripto_no_lee_los_casos_de_un_borrador(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tp = _tp(estado="draft")
    _usar_tp(monkeypatch, tp)

    with pytest.raises(HTTPException) as exc:
        await rutas_tps.get_tarea_practica_test_cases(
            tp.id, include_hidden=False, user=_user(), db=_session([], [COMISION])
        )

    assert exc.value.status_code == 404


async def test_el_staff_de_la_comision_ve_los_casos_ocultos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tp = _tp(estado="draft")
    _usar_tp(monkeypatch, tp)

    out = await rutas_tps.get_tarea_practica_test_cases(
        tp.id, include_hidden=True, user=_user(), db=_session([COMISION])
    )

    assert [tc["id"] for tc in out["test_cases"]] == ["tc-pub", "tc-oculto"]


# ── Instancias de un template ─────────────────────────────────────────


async def test_instancias_de_un_template_sin_membresia_dan_403(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _usar_template(monkeypatch, [_tp()])

    with pytest.raises(HTTPException) as exc:
        await rutas_templates.list_template_instances(uuid4(), user=_user(), db=_session())

    assert exc.value.status_code == 403


async def test_instancias_de_un_template_de_otra_materia_dan_403(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _usar_template(monkeypatch, [_tp()])

    with pytest.raises(HTTPException) as exc:
        await rutas_templates.list_template_instances(
            uuid4(), user=_user(), db=_session([OTRA_MATERIA])
        )

    assert exc.value.status_code == 403


async def test_el_staff_de_la_materia_ve_las_instancias(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _usar_template(monkeypatch, [_tp()])

    out = await rutas_templates.list_template_instances(
        uuid4(), user=_user(), db=_session([MATERIA])
    )

    assert len(out) == 1
    assert out[0].test_cases[1]["expected"] == SECRETO
