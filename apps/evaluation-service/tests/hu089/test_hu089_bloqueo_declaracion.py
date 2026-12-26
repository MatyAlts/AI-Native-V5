"""Aceptación HU-089 (evaluation-service): el servidor bloquea EMPEZAR un TP sin
la declaración «¿Estás listo para el TP?» (orquestador, antes de construir; el
constructor no la modifica).

Contexto. HU-085 agregó la declaración por unidad: el docente escribe frases en
`unidades.declaraciones` y el alumno las marca al pie de la Introducción (queda
una fila en `declaraciones_unidad`, una por unidad y alumno). Pero el bloqueo
era SOLO del campus. En producción (04/12) se verificó que abrir la URL directa
del TP (`/materia/<materia>?tareaId=<tp>`) crea la entrega (POST
/api/v1/entregas -> 201) sin declarar; desde ahí el campus ve el TP «ya
empezado» (`tpHabilitado` mira `tieneEntrega`) y lo desbloquea para siempre.

Por qué el gate va acá y no en academic-service. `create_entrega` ya lee tablas
de academic-service por SQL crudo en la MISMA base (`academic_main`):
`tareas_practicas`, `tp_ejercicios`, `usuarios_comision`. `unidades` y
`declaraciones_unidad` viven ahí también (con RLS por tenant, igual que las
otras). Leerlas por SQL no agrega un salto de red en el camino de crear la
entrega, y evaluation-service es el dueño de `entregas`, que es lo que decide
N01 («quien ya empezó sigue»). Por eso tampoco hay un «academic-service caído»
en este camino: si la base no responde, no hay entrega posible de todos modos.
El «servicio caído» de N02 es el del tutor-service hacia este servicio (ver
`apps/tutor-service/tests/hu089/`).

DISEÑO PEDIDO
-------------
- `routes/entregas.py::_unidad_con_declaracion_pendiente(db, tarea_practica_id,
  student_pseudonym) -> UUID | None` (async, nivel de módulo: las pruebas la
  reemplazan). Devuelve el id de la unidad del TP si esa unidad tiene al menos
  una declaración no vacía (después de `strip`) Y ese alumno NO tiene fila en
  `declaraciones_unidad` para esa unidad. En cualquier otro caso `None` (TP sin
  unidad, unidad sin declaraciones, ya declaró).
  Forma fija porque las pruebas usan un `db` falso: UNA sola llamada a
  `db.execute(text(...), params)` y el resultado se lee con `.first()`, que
  devuelve `None` (TP inexistente, borrada o sin unidad) o la fila
  `(unidad_id, declaraciones, declarada)`. Sugerido:
    SELECT u.id, u.declaraciones, EXISTS (SELECT 1 FROM declaraciones_unidad d
           WHERE d.unidad_id = u.id AND d.student_pseudonym = :alumno)
    FROM tareas_practicas tp JOIN unidades u ON u.id = tp.unidad_id
         AND u.deleted_at IS NULL
    WHERE tp.id = :tp AND tp.deleted_at IS NULL
- `create_entrega`: DESPUÉS de mirar si ya existe la entrega (si existe, 200
  como siempre, aunque no haya declarado: N01) y ANTES de crearla, si
  `_unidad_con_declaracion_pendiente(db, tp, user.id)` devuelve una unidad ->
  `HTTPException(403, detail={"code": "declaracion_pendiente", "unidad_id":
  "<uuid>", "message": MENSAJE})`. No se crea nada.
- `GET /api/v1/entregas/declaracion-pendiente?tarea_practica_id=<tp>` (mismo
  permiso que crear: `entrega:create`; se registra ANTES de `/{entrega_id}`).
  Responde `{"pendiente": bool, "unidad_id": "<uuid>" | null}` para quien
  llama: con entrega propia de ese TP -> `pendiente: false`; si no, lo que diga
  `_unidad_con_declaracion_pendiente(db, tp, user.id)`. Lo usa el tutor-service
  antes de abrir un episodio.
- `submit`, `mark_ejercicio_completado` y el resto NO se tocan: quien ya tiene
  entrega sigue (N01).
- Actualizar el docstring de `academic_service/services/declaracion_service.py`
  y el de `web-student/src/lib/declaracionUnidad.ts`, que hoy dicen que el
  bloqueo es sólo del frontend.

C01  Sin declarar, crear la entrega de un TP de unidad con declaraciones -> 403
     `declaracion_pendiente` con la `unidad_id` y el mensaje; no se crea nada.
C02  Con la declaración hecha -> la entrega se crea normal.
C03  TP de unidad sin declaraciones (null, vacía o sólo espacios) o TP sin
     unidad -> no hay nada pendiente y la entrega se crea normal.
C04b El endpoint que consulta el tutor dice `pendiente` con la `unidad_id`.
N01  Quien ya tiene entrega de ese TP sigue: crear devuelve la suya (200),
     entregar funciona, y el endpoint dice `pendiente: false`.
N03  La declaración es por alumno: la consulta va filtrada por el alumno que
     llama, no por «alguien declaró en la unidad».
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from evaluation_service.auth import get_db
from evaluation_service.auth.dependencies import User
from evaluation_service.main import app
from evaluation_service.models.entregas import Entrega
from evaluation_service.routes import entregas as ruta
from evaluation_service.schemas.entrega import ArtefactoItem, EntregaCreate, EntregaSubmitBody
from fastapi import HTTPException, Response
from httpx import ASGITransport, AsyncClient

TENANT = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
COMISION = UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")
TP = UUID("77777777-7777-7777-7777-777777777777")
UNIDAD = UUID("22222222-2222-2222-2222-222222222222")
ALUMNO = UUID("a1a1a1a1-0000-0000-0000-000000000001")
EJ = UUID("11111111-1111-1111-1111-111111111111")
EP = uuid4()

MENSAJE = "Antes de empezar, completá «¿Estás listo para el TP?» en la Introducción de la unidad."


def _alumno() -> User:
    return User(
        id=ALUMNO,
        tenant_id=TENANT,
        email="alumno@utn.edu.ar",
        roles=frozenset({"estudiante"}),
        realm=str(TENANT),
    )


async def _inscripto(*_: Any) -> None:
    return None


def _helper():
    f = getattr(ruta, "_unidad_con_declaracion_pendiente", None)
    if f is None:
        pytest.fail("Falta routes.entregas._unidad_con_declaracion_pendiente (HU-089)")
    return f


def _entrega_existente() -> Entrega:
    e = Entrega(
        id=uuid4(),
        tenant_id=TENANT,
        tarea_practica_id=TP,
        student_pseudonym=ALUMNO,
        comision_id=COMISION,
        estado="draft",
        ejercicio_estados=[],
    )
    e.legacy = False
    e.artefacto_sha256 = None
    e.deleted_at = None
    e.submitted_at = None
    e.created_at = datetime(2026, 11, 1, tzinfo=UTC)
    return e


def _db_para_crear() -> MagicMock:
    db = MagicMock()
    db.add = MagicMock()
    db.flush = AsyncMock()

    async def _refresh(obj: Any) -> None:
        obj.created_at = datetime.now(UTC)
        obj.legacy = False if obj.legacy is None else obj.legacy
        obj.deleted_at = None
        obj.submitted_at = None
        obj.artefacto_sha256 = None

    db.refresh = AsyncMock(side_effect=_refresh)
    return db


async def _crear(
    monkeypatch, *, existente: Entrega | None, pendiente: UUID | None
) -> tuple[Any, Response, MagicMock, list[tuple[UUID, UUID]]]:
    llamadas: list[tuple[UUID, UUID]] = []

    async def _comision(db: Any, tp: UUID, comision: UUID) -> UUID:
        return comision

    async def _existe(db: Any, tp: UUID, alumno: UUID) -> Entrega | None:
        return existente

    async def _esperados(db: Any, tp: UUID) -> list[dict[str, Any]]:
        return [{"orden": 1, "ejercicio_id": str(EJ)}]

    async def _pendiente(db: Any, tp: UUID, alumno: UUID) -> UUID | None:
        llamadas.append((tp, alumno))
        return pendiente

    monkeypatch.setattr(ruta, "_assert_comision_de_la_tp", _comision)
    # El alumno de estos casos está inscripto: la inscripción tiene su propio
    # test (`tests/unit/test_entrega_exige_inscripcion.py`).
    monkeypatch.setattr(ruta, "_assert_puede_empezar", _inscripto)
    monkeypatch.setattr(ruta, "_find_existing_entrega", _existe)
    monkeypatch.setattr(ruta, "_ejercicios_esperados", _esperados)
    monkeypatch.setattr(ruta, "_unidad_con_declaracion_pendiente", _pendiente, raising=False)
    db = _db_para_crear()
    response = Response()
    out = await ruta.create_entrega(
        EntregaCreate(tarea_practica_id=TP, comision_id=COMISION), response, _alumno(), db
    )
    return out, response, db, llamadas


# ── C01 ────────────────────────────────────────────────────────────────


async def test_c01_sin_declarar_crear_la_entrega_da_403_declaracion_pendiente(
    monkeypatch,
) -> None:
    try:
        out, _, _, _ = await _crear(monkeypatch, existente=None, pendiente=UNIDAD)
    except HTTPException as exc:
        assert exc.status_code == 403
        assert isinstance(exc.detail, dict), exc.detail
        assert exc.detail.get("code") == "declaracion_pendiente"
        assert exc.detail.get("unidad_id") == str(UNIDAD)
        assert exc.detail.get("message") == MENSAJE
        return
    pytest.fail(f"Se creó la entrega sin declarar: {out}")


async def test_c01_el_rechazo_no_crea_nada_y_consulta_por_el_alumno(monkeypatch) -> None:
    llamadas: list[tuple[UUID, UUID]] = []
    db = _db_para_crear()

    async def _pendiente(db_: Any, tp: UUID, alumno: UUID) -> UUID | None:
        llamadas.append((tp, alumno))
        return UNIDAD

    async def _comision(db_: Any, tp: UUID, comision: UUID) -> UUID:
        return comision

    async def _nada(*_: Any) -> None:
        return None

    async def _esperados(db_: Any, tp: UUID) -> list[dict[str, Any]]:
        return []

    monkeypatch.setattr(ruta, "_assert_comision_de_la_tp", _comision)
    # El alumno de estos casos está inscripto: la inscripción tiene su propio
    # test (`tests/unit/test_entrega_exige_inscripcion.py`).
    monkeypatch.setattr(ruta, "_assert_puede_empezar", _inscripto)
    monkeypatch.setattr(ruta, "_find_existing_entrega", _nada)
    monkeypatch.setattr(ruta, "_ejercicios_esperados", _esperados)
    monkeypatch.setattr(ruta, "_unidad_con_declaracion_pendiente", _pendiente, raising=False)
    with pytest.raises(HTTPException):
        await ruta.create_entrega(
            EntregaCreate(tarea_practica_id=TP, comision_id=COMISION), Response(), _alumno(), db
        )
    assert db.add.call_count == 0
    assert db.flush.await_count == 0
    # N03 del lado de la ruta: se pregunta por ESTE alumno y ESTE TP.
    assert llamadas == [(TP, ALUMNO)]


# ── C02 / C03 (ruta) ───────────────────────────────────────────────────


async def test_c02_c03_sin_nada_pendiente_la_entrega_se_crea(monkeypatch) -> None:
    out, response, db, llamadas = await _crear(monkeypatch, existente=None, pendiente=None)
    assert llamadas == [(TP, ALUMNO)], "create_entrega no consultó la declaración"
    assert db.add.call_count == 1
    assert out.estado == "draft"
    assert out.student_pseudonym == ALUMNO
    # El 201 lo pone el decorador; el 200 es sólo para la entrega que ya existía.
    assert response.status_code != 200


# ── N01 (crear) ────────────────────────────────────────────────────────


async def test_n01_con_entrega_previa_crear_devuelve_la_suya_aunque_no_declaro(
    monkeypatch,
) -> None:
    existente = _entrega_existente()
    out, response, db, _ = await _crear(monkeypatch, existente=existente, pendiente=UNIDAD)
    assert out.id == existente.id
    assert response.status_code == 200
    assert db.add.call_count == 0


# ── N01 (entregar): el submit no se traba por la declaración ──────────


def _entrega_para_submit() -> Entrega:
    e = Entrega(
        id=uuid4(),
        tenant_id=TENANT,
        tarea_practica_id=TP,
        student_pseudonym=ALUMNO,
        comision_id=COMISION,
        estado="draft",
        ejercicio_estados=[
            {
                "ejercicio_id": str(EJ),
                "orden": 1,
                "episode_id": str(EP),
                "completado": True,
                "completed_at": "2026-12-01T14:00:00+00:00",
            }
        ],
    )
    e.artefactos = []
    e.legacy = False
    e.artefacto_sha256 = None
    e.deleted_at = None
    e.submitted_at = None
    e.created_at = datetime(2026, 11, 1, tzinfo=UTC)
    return e


async def test_n01_quien_ya_tiene_entrega_puede_entregar_sin_declarar(monkeypatch) -> None:
    entrega = _entrega_para_submit()

    async def _sin_plazo(db: Any, tp: UUID) -> None:
        return None

    async def _pendiente(db: Any, tp: UUID, alumno: UUID) -> UUID | None:
        return UNIDAD

    monkeypatch.setattr(ruta, "_fecha_fin_de_la_tp", _sin_plazo, raising=False)
    monkeypatch.setattr(ruta, "_unidad_con_declaracion_pendiente", _pendiente, raising=False)
    db = MagicMock()
    db.flush = AsyncMock()
    db.refresh = AsyncMock()
    db.execute = AsyncMock(
        side_effect=[
            MagicMock(scalar_one_or_none=MagicMock(return_value=entrega)),
            MagicMock(first=MagicMock(return_value=(str(COMISION),))),
            MagicMock(all=MagicMock(return_value=[(1, str(EJ))])),
        ]
    )
    cod = "print(2)"
    body = EntregaSubmitBody(artefactos=[ArtefactoItem(orden=1, ejercicio_id=EJ, codigo=cod)])
    await ruta.submit_entrega(entrega.id, body, _alumno(), db)
    assert entrega.estado == "submitted"


# ── El helper: C01/C02/C03/N03 contra la fila que devuelve la base ────


class _Resultado:
    def __init__(self, fila: tuple[Any, ...] | None) -> None:
        self._fila = fila

    def first(self) -> tuple[Any, ...] | None:
        return self._fila


class _DbFalsa:
    def __init__(self, fila: tuple[Any, ...] | None) -> None:
        self.fila = fila
        self.llamadas: list[tuple[str, dict[str, Any]]] = []

    async def execute(self, stmt: Any, params: dict[str, Any] | None = None) -> _Resultado:
        self.llamadas.append((str(stmt), dict(params or {})))
        return _Resultado(self.fila)


async def _consultar(fila: tuple[Any, ...] | None) -> tuple[UUID | None, _DbFalsa]:
    db = _DbFalsa(fila)
    res = await _helper()(db, TP, ALUMNO)
    return res, db


async def test_c01_helper_unidad_con_declaraciones_y_sin_declarar_es_pendiente() -> None:
    res, db = await _consultar((UNIDAD, ["Sé declarar variables"], False))
    assert res is not None, "con declaraciones y sin declarar tiene que haber pendiente"
    assert UUID(str(res)) == UNIDAD
    assert len(db.llamadas) == 1


async def test_c02_helper_ya_declaro_no_hay_pendiente() -> None:
    res, _ = await _consultar((UNIDAD, ["Sé declarar variables"], True))
    assert res is None


@pytest.mark.parametrize("declaraciones", [None, [], ["   ", ""]])
async def test_c03_helper_unidad_sin_declaraciones_no_hay_pendiente(declaraciones) -> None:
    res, _ = await _consultar((UNIDAD, declaraciones, False))
    assert res is None


async def test_c03_helper_tp_sin_unidad_no_hay_pendiente() -> None:
    res, _ = await _consultar(None)
    assert res is None


async def test_n03_helper_la_consulta_va_filtrada_por_el_alumno_que_llama() -> None:
    """Una implementación que mire «alguien declaró en la unidad» (EXISTS sin
    filtrar por alumno) dejaría pasar al que no declaró si otro sí lo hizo."""
    _, db = await _consultar((UNIDAD, ["Sé declarar variables"], False))
    sql, params = db.llamadas[0]
    valores = {str(v) for v in params.values()}
    assert str(ALUMNO) in valores, f"la consulta no recibe al alumno: {params}"
    assert str(TP) in valores, f"la consulta no recibe el TP: {params}"
    assert "declaraciones_unidad" in sql
    assert "student_pseudonym" in sql


# ── C04b / N01 / N03: el endpoint que consulta el tutor-service ───────


def _headers(user_id: UUID) -> dict[str, str]:
    return {
        "X-User-Id": str(user_id),
        "X-Tenant-Id": str(TENANT),
        "X-User-Email": f"{user_id}@test.local",
        "X-User-Roles": "estudiante",
    }


@pytest.fixture
def db_falsa_en_app():
    async def _db() -> AsyncIterator[MagicMock]:
        yield MagicMock()

    app.dependency_overrides[get_db] = _db
    yield
    app.dependency_overrides.pop(get_db, None)


async def _consultar_endpoint(
    monkeypatch, *, existente: Entrega | None, pendiente: UUID | None, quien: UUID = ALUMNO
) -> tuple[Any, list[tuple[UUID, UUID]]]:
    llamadas: list[tuple[UUID, UUID]] = []

    async def _existe(db: Any, tp: UUID, alumno: UUID) -> Entrega | None:
        return existente

    async def _pendiente(db: Any, tp: UUID, alumno: UUID) -> UUID | None:
        llamadas.append((tp, alumno))
        return pendiente

    monkeypatch.setattr(ruta, "_find_existing_entrega", _existe)
    monkeypatch.setattr(ruta, "_unidad_con_declaracion_pendiente", _pendiente, raising=False)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get(
            "/api/v1/entregas/declaracion-pendiente",
            params={"tarea_practica_id": str(TP)},
            headers=_headers(quien),
        )
    return resp, llamadas


async def test_c04b_endpoint_sin_declarar_y_sin_entrega_dice_pendiente(
    monkeypatch, db_falsa_en_app
) -> None:
    resp, llamadas = await _consultar_endpoint(monkeypatch, existente=None, pendiente=UNIDAD)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"pendiente": True, "unidad_id": str(UNIDAD)}
    assert llamadas == [(TP, ALUMNO)]


async def test_n03_endpoint_pregunta_por_el_alumno_que_llama(monkeypatch, db_falsa_en_app) -> None:
    otro = UUID("b2b2b2b2-0000-0000-0000-000000000002")
    resp, llamadas = await _consultar_endpoint(
        monkeypatch, existente=None, pendiente=UNIDAD, quien=otro
    )
    assert resp.status_code == 200, resp.text
    assert llamadas == [(TP, otro)]


async def test_c02_endpoint_declarado_no_hay_pendiente(monkeypatch, db_falsa_en_app) -> None:
    resp, _ = await _consultar_endpoint(monkeypatch, existente=None, pendiente=None)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"pendiente": False, "unidad_id": None}


async def test_n01_endpoint_con_entrega_previa_no_hay_pendiente(
    monkeypatch, db_falsa_en_app
) -> None:
    resp, _ = await _consultar_endpoint(
        monkeypatch, existente=_entrega_existente(), pendiente=UNIDAD
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"pendiente": False, "unidad_id": None}
