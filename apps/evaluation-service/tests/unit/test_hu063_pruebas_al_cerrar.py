"""Aceptación HU-063 (orquestador, antes de construir; el constructor no la
modifica). Criterios acordados con Juani el 30/11/2026: decisión P1 = C.

C02  Marcar un ejercicio completado guarda cuántas pruebas públicas pasaron en
     el último Probar (`pruebas_pasadas`, `pruebas_total`), también si no
     pasaron todas: cerrar con pruebas en rojo completa el ejercicio.
C04  Volver a marcar un ejercicio que ya estaba completado (reabrir y cerrar de
     nuevo, con pruebas en rojo) lo deja completado y actualiza el conteo;
     nunca lo vuelve a pendiente.
N01  Sin conteo (clientes viejos, o cerrar sin haber probado) se marca como
     hoy y los campos quedan en None.
N02  Un conteo imposible (pasadas > total, o negativos) es un error de
     validación.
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
from evaluation_service.schemas.entrega import EjercicioEstadoSchema, MarkEjercicioBody
from pydantic import ValidationError

TENANT = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
COMISION = UUID("cccccccc-cccc-cccc-cccc-cccccccccccc")
EJ = UUID("11111111-1111-1111-1111-111111111111")


def _entrega(completado: bool) -> Entrega:
    e = Entrega(
        id=uuid4(),
        tenant_id=TENANT,
        tarea_practica_id=uuid4(),
        student_pseudonym=uuid4(),
        comision_id=COMISION,
        estado="draft",
        ejercicio_estados=[
            {
                "ejercicio_id": str(EJ),
                "orden": 1,
                "episode_id": str(uuid4()) if completado else None,
                "completado": completado,
                "completed_at": datetime.now(UTC).isoformat() if completado else None,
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


def _db(entrega: Entrega) -> MagicMock:
    llamadas = {"n": 0}

    async def _execute(*_a: Any, **_k: Any) -> MagicMock:
        llamadas["n"] += 1
        if llamadas["n"] == 1:
            return MagicMock(scalar_one_or_none=MagicMock(return_value=entrega))
        if llamadas["n"] == 2:
            return MagicMock(first=MagicMock(return_value=(str(COMISION),)))
        return MagicMock(first=MagicMock(return_value=None), all=MagicMock(return_value=[]))

    db = MagicMock()
    db.flush = AsyncMock()
    db.refresh = AsyncMock()
    db.execute = AsyncMock(side_effect=_execute)
    return db


def _alumno(entrega: Entrega) -> User:
    return User(
        id=entrega.student_pseudonym,
        tenant_id=TENANT,
        email="a@utn.edu.ar",
        roles=frozenset({"estudiante"}),
        realm="utn",
    )


async def test_c02_marcar_con_pruebas_en_rojo_completa_y_guarda_el_conteo() -> None:
    entrega = _entrega(completado=False)
    body = MarkEjercicioBody(
        completado=True,
        ejercicio_id=EJ,
        episode_id=uuid4(),
        pruebas_pasadas=1,
        pruebas_total=3,
    )
    out = await ruta.mark_ejercicio_completado(entrega.id, 1, body, _alumno(entrega), _db(entrega))

    estado = (entrega.ejercicio_estados or [{}])[0]
    assert estado["completado"] is True
    assert estado["pruebas_pasadas"] == 1
    assert estado["pruebas_total"] == 3
    # Y la respuesta lo expone (el docente lo lee de acá).
    expuesto = out.ejercicio_estados[0]
    assert expuesto["pruebas_pasadas"] == 1
    assert expuesto["pruebas_total"] == 3


async def test_c02_un_ejercicio_nuevo_en_la_entrega_tambien_guarda_el_conteo() -> None:
    entrega = _entrega(completado=False)
    entrega.ejercicio_estados = []
    body = MarkEjercicioBody(
        completado=True, ejercicio_id=EJ, episode_id=uuid4(), pruebas_pasadas=0, pruebas_total=2
    )
    await ruta.mark_ejercicio_completado(entrega.id, 1, body, _alumno(entrega), _db(entrega))
    estado = (entrega.ejercicio_estados or [{}])[0]
    assert estado["completado"] is True
    assert estado["pruebas_pasadas"] == 0
    assert estado["pruebas_total"] == 2


async def test_c04_volver_a_cerrar_en_rojo_un_ejercicio_completado_no_lo_descompleta() -> None:
    entrega = _entrega(completado=True)
    episodio_nuevo = uuid4()
    body = MarkEjercicioBody(
        completado=True,
        ejercicio_id=EJ,
        episode_id=episodio_nuevo,
        pruebas_pasadas=0,
        pruebas_total=3,
    )
    await ruta.mark_ejercicio_completado(entrega.id, 1, body, _alumno(entrega), _db(entrega))
    estados = entrega.ejercicio_estados or []
    assert len(estados) == 1
    assert estados[0]["completado"] is True
    assert estados[0]["episode_id"] == str(episodio_nuevo)
    assert estados[0]["pruebas_pasadas"] == 0
    assert estados[0]["pruebas_total"] == 3


async def test_n01_sin_conteo_marca_como_hoy() -> None:
    entrega = _entrega(completado=False)
    body = MarkEjercicioBody(completado=True, ejercicio_id=EJ, episode_id=uuid4())
    out = await ruta.mark_ejercicio_completado(entrega.id, 1, body, _alumno(entrega), _db(entrega))
    estado = (entrega.ejercicio_estados or [{}])[0]
    assert estado["completado"] is True
    assert estado.get("pruebas_pasadas") is None
    assert estado.get("pruebas_total") is None
    assert out.ejercicio_estados[0].get("pruebas_total") is None


def test_n01_un_estado_viejo_sin_las_claves_deserializa() -> None:
    est = EjercicioEstadoSchema.model_validate({"orden": 1, "completado": True})
    assert est.pruebas_pasadas is None
    assert est.pruebas_total is None


@pytest.mark.parametrize(("pasadas", "total"), [(3, 2), (-1, 2), (1, -1)])
def test_n02_conteo_imposible_es_error_de_validacion(pasadas: int, total: int) -> None:
    with pytest.raises(ValidationError):
        MarkEjercicioBody(completado=True, pruebas_pasadas=pasadas, pruebas_total=total)
