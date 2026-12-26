"""Crear la entrega de un TP es del alumno inscripto en su comisión.

`POST /api/v1/entregas` valida que la comisión declarada sea la del TP, pero
eso no dice nada de quien llama: una cuenta cualquiera podía empezar el TP de
una comisión ajena, o uno que todavía no se publicó. El rol del token no
sirve para distinguir: con Clerk toda cuenta trae `estudiante` y `docente`.

Lo que decide es la base: inscripción vigente (`inscripciones`), o ser del
equipo docente de la comisión (`usuarios_comision`), que prueba el TP como
alumno también cuando es un borrador.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest
from evaluation_service.auth.dependencies import User
from evaluation_service.models.entregas import Entrega
from evaluation_service.routes import entregas as ruta
from evaluation_service.schemas.entrega import EntregaCreate
from fastapi import HTTPException, Response

TENANT = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
COMISION = UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")
TP = UUID("77777777-7777-7777-7777-777777777777")
UNIDAD = UUID("22222222-2222-2222-2222-222222222222")
CUENTA = UUID("a1a1a1a1-0000-0000-0000-000000000001")

# Los roles con los que llega cualquier cuenta en producción.
ROLES_DE_PRODUCCION = frozenset({"estudiante", "docente"})


def _cuenta(roles: frozenset[str] = ROLES_DE_PRODUCCION) -> User:
    return User(id=CUENTA, tenant_id=TENANT, email="c@utn.edu.ar", roles=roles, realm="utn")


class _Base:
    """Responde las tres lecturas del control según el estado que se le dé."""

    def __init__(self, *, staff: bool = False, inscripto: bool = False, abierta: bool = False):
        self.respuestas = {
            "usuarios_comision": staff,
            "inscripciones": inscripto,
            "tareas_practicas": abierta,
        }
        self.consultas: list[tuple[str, dict[str, Any]]] = []
        self.add = MagicMock()
        self.flush = AsyncMock()

    async def execute(self, sql: Any, params: dict[str, Any]) -> Any:
        texto = str(sql)
        tabla = next(t for t in self.respuestas if f"FROM {t}" in texto)
        self.consultas.append((tabla, params))
        fila = MagicMock()
        fila.first.return_value = (1,) if self.respuestas[tabla] else None
        return fila

    def tablas(self) -> list[str]:
        return [t for t, _ in self.consultas]


# ── El control ─────────────────────────────────────────────────────────


async def test_cuenta_sin_inscripcion_ni_membresia_recibe_403() -> None:
    db = _Base(abierta=True)

    with pytest.raises(HTTPException) as exc:
        await ruta._assert_puede_empezar(db, TP, COMISION, _cuenta())

    assert exc.value.status_code == 403


async def test_el_rol_docente_del_token_no_alcanza() -> None:
    db = _Base(abierta=True)

    with pytest.raises(HTTPException) as exc:
        await ruta._assert_puede_empezar(db, TP, COMISION, _cuenta(frozenset({"docente"})))

    assert exc.value.status_code == 403


async def test_alumno_inscripto_empieza_un_tp_publicado_y_abierto() -> None:
    db = _Base(inscripto=True, abierta=True)

    await ruta._assert_puede_empezar(db, TP, COMISION, _cuenta())


async def test_alumno_inscripto_no_empieza_un_tp_que_no_abrio() -> None:
    """Borrador, archivado o con `fecha_inicio` futura: la consulta no devuelve fila."""
    db = _Base(inscripto=True, abierta=False)

    with pytest.raises(HTTPException) as exc:
        await ruta._assert_puede_empezar(db, TP, COMISION, _cuenta())

    assert exc.value.status_code == 409


async def test_la_consulta_del_tp_exige_publicado_y_fecha_de_inicio() -> None:
    sqls: list[str] = []
    db = _Base(inscripto=True, abierta=True)
    original = db.execute

    async def _espia(sql: Any, params: dict[str, Any]) -> Any:
        sqls.append(str(sql))
        return await original(sql, params)

    db.execute = _espia  # type: ignore[method-assign]
    await ruta._assert_puede_empezar(db, TP, COMISION, _cuenta())

    del_tp = next(s for s in sqls if "FROM tareas_practicas" in s)
    assert "estado = 'published'" in del_tp
    assert "fecha_inicio" in del_tp
    assert "deleted_at IS NULL" in del_tp
    assert "fecha_fin" not in del_tp


async def test_el_equipo_docente_empieza_tambien_un_borrador() -> None:
    db = _Base(staff=True, abierta=False)

    await ruta._assert_puede_empezar(db, TP, COMISION, _cuenta())

    assert db.tablas() == ["usuarios_comision"]


async def test_la_membresia_docente_vencida_no_cuenta() -> None:
    sqls: list[str] = []
    db = _Base(staff=True)
    original = db.execute

    async def _espia(sql: Any, params: dict[str, Any]) -> Any:
        sqls.append(str(sql))
        return await original(sql, params)

    db.execute = _espia  # type: ignore[method-assign]
    await ruta._assert_puede_empezar(db, TP, COMISION, _cuenta())

    assert "fecha_hasta" in sqls[0]
    assert "deleted_at IS NULL" in sqls[0]


async def test_la_supervision_pasa_sin_consultar() -> None:
    db = _Base()

    await ruta._assert_puede_empezar(db, TP, COMISION, _cuenta(frozenset({"docente_admin"})))

    assert db.consultas == []


async def test_las_consultas_van_por_la_cuenta_y_la_comision_del_pedido() -> None:
    db = _Base(inscripto=True, abierta=True)

    await ruta._assert_puede_empezar(db, TP, COMISION, _cuenta())

    por_tabla = dict(db.consultas)
    assert por_tabla["usuarios_comision"] == {"uid": str(CUENTA), "cid": str(COMISION)}
    assert por_tabla["inscripciones"] == {"uid": str(CUENTA), "cid": str(COMISION)}
    assert por_tabla["tareas_practicas"] == {"tp": str(TP)}


# ── La ruta ────────────────────────────────────────────────────────────


def _entrega_propia() -> Entrega:
    e = Entrega(
        id=uuid4(),
        tenant_id=TENANT,
        tarea_practica_id=TP,
        student_pseudonym=CUENTA,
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


def _preparar(monkeypatch: pytest.MonkeyPatch, *, existente: Entrega | None) -> list[str]:
    """Reemplaza lo que rodea al control y anota el orden en que se llama."""
    orden: list[str] = []

    async def _comision(db: Any, tp: UUID, comision: UUID) -> UUID:
        orden.append("comision")
        return comision

    async def _existe(db: Any, tp: UUID, alumno: UUID) -> Entrega | None:
        orden.append("existente")
        return existente

    async def _pendiente(db: Any, tp: UUID, alumno: UUID) -> UUID | None:
        orden.append("declaracion")
        return UNIDAD

    monkeypatch.setattr(ruta, "_assert_comision_de_la_tp", _comision)
    monkeypatch.setattr(ruta, "_find_existing_entrega", _existe)
    monkeypatch.setattr(ruta, "_unidad_con_declaracion_pendiente", _pendiente)
    return orden


async def test_crear_sin_inscripcion_da_403_y_no_escribe(monkeypatch: pytest.MonkeyPatch) -> None:
    orden = _preparar(monkeypatch, existente=None)
    db = _Base(abierta=True)

    with pytest.raises(HTTPException) as exc:
        await ruta.create_entrega(
            EntregaCreate(tarea_practica_id=TP, comision_id=COMISION), Response(), _cuenta(), db
        )

    assert exc.value.status_code == 403
    # El rechazo es el de la inscripción, no el de la declaración pendiente:
    # a una cuenta ajena no se le dice qué le falta declarar.
    assert not isinstance(exc.value.detail, dict)
    assert orden == ["comision", "existente"]
    db.add.assert_not_called()
    db.flush.assert_not_awaited()


async def test_quien_ya_tiene_entrega_sigue_aunque_ya_no_este_inscripto(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    existente = _entrega_propia()
    _preparar(monkeypatch, existente=existente)
    db = _Base()
    response = Response()

    salida = await ruta.create_entrega(
        EntregaCreate(tarea_practica_id=TP, comision_id=COMISION), response, _cuenta(), db
    )

    assert response.status_code == 200
    assert salida.id == existente.id
    assert db.consultas == []


async def test_el_inscripto_llega_a_la_compuerta_de_la_declaracion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """La declaración pendiente sigue rechazando, y después de la inscripción."""
    orden = _preparar(monkeypatch, existente=None)
    db = _Base(inscripto=True, abierta=True)

    with pytest.raises(HTTPException) as exc:
        await ruta.create_entrega(
            EntregaCreate(tarea_practica_id=TP, comision_id=COMISION), Response(), _cuenta(), db
        )

    assert exc.value.status_code == 403
    assert isinstance(exc.value.detail, dict)
    assert exc.value.detail["code"] == "declaracion_pendiente"
    assert orden == ["comision", "existente", "declaracion"]
