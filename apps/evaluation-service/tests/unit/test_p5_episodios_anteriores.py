"""P5, change `alumno-ve-entrega-solo-lectura` (revisión de la comisión Test del Pre,
07/12/2026).

Al reabrir un ejercicio y volver a cerrarlo, `mark_ejercicio_completado` pisaba
`episode_id` y el episodio anterior quedaba sin referencia desde la entrega. Ahora
el anterior pasa a `episodios_anteriores`, en orden y sin duplicados, para que
el alumno pueda volver a ver cada intento.
"""

from __future__ import annotations

from uuid import uuid4

from evaluation_service.routes import entregas as ruta
from evaluation_service.schemas.entrega import EjercicioEstadoSchema, MarkEjercicioBody

from .test_hu063_pruebas_al_cerrar import EJ, _alumno, _db, _entrega


async def _marcar(entrega, episode_id):  # type: ignore[no-untyped-def]
    body = MarkEjercicioBody(completado=True, ejercicio_id=EJ, episode_id=episode_id)
    return await ruta.mark_ejercicio_completado(entrega.id, 1, body, _alumno(entrega), _db(entrega))


async def test_reabrir_y_cerrar_guarda_el_episodio_anterior() -> None:
    entrega = _entrega(completado=True)
    original = entrega.ejercicio_estados
    viejo = original[0]["episode_id"]
    nuevo = uuid4()

    out = await _marcar(entrega, nuevo)

    estado = entrega.ejercicio_estados[0]
    assert estado["episode_id"] == str(nuevo)
    assert estado["episodios_anteriores"] == [viejo]
    # Valor nuevo, no el mismo objeto mutado: si no, SQLAlchemy no emite UPDATE.
    assert entrega.ejercicio_estados is not original
    assert "episodios_anteriores" not in original[0]
    assert out.ejercicio_estados[0]["episodios_anteriores"] == [viejo]


async def test_tres_intentos_quedan_en_orden() -> None:
    entrega = _entrega(completado=True)
    primero = entrega.ejercicio_estados[0]["episode_id"]
    segundo, tercero = uuid4(), uuid4()
    await _marcar(entrega, segundo)
    await _marcar(entrega, tercero)
    estado = entrega.ejercicio_estados[0]
    assert estado["episodios_anteriores"] == [primero, str(segundo)]
    assert estado["episode_id"] == str(tercero)


async def test_volver_a_marcar_con_el_mismo_episodio_no_duplica() -> None:
    entrega = _entrega(completado=True)
    mismo = entrega.ejercicio_estados[0]["episode_id"]
    await _marcar(entrega, mismo)
    await _marcar(entrega, mismo)
    assert entrega.ejercicio_estados[0].get("episodios_anteriores", []) == []


async def test_primera_marca_sin_episodio_previo_no_inventa_historial() -> None:
    entrega = _entrega(completado=False)
    await _marcar(entrega, uuid4())
    assert entrega.ejercicio_estados[0].get("episodios_anteriores", []) == []


def test_estados_viejos_sin_la_clave_deserializan_vacio() -> None:
    est = EjercicioEstadoSchema.model_validate({"orden": 1, "completado": True})
    assert est.episodios_anteriores == []
