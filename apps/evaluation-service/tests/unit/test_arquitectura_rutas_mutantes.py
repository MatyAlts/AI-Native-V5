"""Toda ruta de escritura del evaluation-service declara qué control la protege.

Con Clerk toda cuenta trae `estudiante,docente`: el rol no separa a nadie. Este
test recorre las rutas POST, PUT, PATCH y DELETE de la app y falla si aparece
una que no esté en `RUTAS`, o si el control declarado dejó de estar en el
código. El motor y sus límites están en `platform_test_utils.rutas_mutantes`.

AL AGREGAR UNA RUTA DE ESCRITURA: sumala a `RUTAS` con el control que la
protege. `Pendiente` es para rutas que ya existían y tienen un arreglo
planificado, no para rutas nuevas.

`_assert_can_write` y `_assert_can_read` NO están en la lista de helpers a
propósito: solo miran el rol. Los que cuentan consultan `usuarios_comision` o
`inscripciones`, o comparan el dueño de la entrega.
"""

from __future__ import annotations

from evaluation_service.main import app
from platform_test_utils.rutas_mutantes import (
    Control,
    Membresia,
    Propio,
    Reglas,
    errores_de_arquitectura,
)

_PUEDE_CORREGIR = Membresia("_assert_puede_corregir")
_ENTREGA_DE_MI_COMISION = Membresia("_entrega_de_mi_comision")
# HU-122 (ANV5-AUTHZ-012): solo el dueño de la entrega. `_assert_es_el_dueno`
# corre `_assert_comision_visible` (404 a quien no la ve) y después rechaza con
# 403 a todo el que no es el dueño, staff y supervisión incluidos. Antes era
# `_assert_comision_visible` directo, que dejaba pasar al staff.
_SOLO_EL_DUENO = Membresia(
    "_assert_comision_visible", en="evaluation_service.routes.entregas:_assert_es_el_dueno"
)

RUTAS: dict[str, Control] = {
    # ── Entregas ──────────────────────────────────────────────────────
    # Inscripto en la comisión del TP, o de su equipo docente.
    "POST /api/v1/entregas": Membresia("_assert_puede_empezar"),
    "POST /api/v1/entregas/{entrega_id}/submit": _SOLO_EL_DUENO,
    "PATCH /api/v1/entregas/{entrega_id}/ejercicio/{orden}": _SOLO_EL_DUENO,
    "POST /api/v1/entregas/{entrega_id}/calificar": _PUEDE_CORREGIR,
    "PATCH /api/v1/entregas/{entrega_id}/calificacion": _PUEDE_CORREGIR,
    "POST /api/v1/entregas/{entrega_id}/return": _PUEDE_CORREGIR,
    # ── Corrección con IA ─────────────────────────────────────────────
    "POST /api/v1/entregas/{entrega_id}/correccion-ia": _ENTREGA_DE_MI_COMISION,
    "POST /api/v1/entregas/{entrega_id}/devolucion-propuesta": _ENTREGA_DE_MI_COMISION,
    "POST /api/v1/activeia/tp/{tarea_practica_id}/sincronizar": Membresia(
        "_assert_tp_de_mi_comision"
    ),
    "POST /api/v1/activeia/credenciales": Propio("guarda la credencial del que llama"),
    "DELETE /api/v1/activeia/credenciales": Propio("revoca la credencial del que llama"),
    # ── Presencia del corrector ───────────────────────────────────────
    "PUT /api/v1/entregas/{entrega_id}/presencia": Membresia(
        "_assert_comision_visible", en="evaluation_service.routes.presencias:_assert_puede_anunciar"
    ),
    "DELETE /api/v1/entregas/{entrega_id}/presencia": Propio(
        "borra solo la fila de presencia del que llama"
    ),
    # ── Errores de la plataforma (pedidos de ayuda) ───────────────────
    "POST /api/v1/pedidos-ayuda": Membresia("_esta_inscripto"),
    "PATCH /api/v1/pedidos-ayuda/{pedido_id}/resolver": Membresia("_assert_docente_de_comision"),
}

REGLAS = Reglas(
    helpers_de_membresia=frozenset(
        {
            "_assert_puede_corregir",
            "_entrega_de_mi_comision",
            "_assert_comision_visible",
            "_assert_tp_de_mi_comision",
            "_assert_docente_de_comision",
            "_esta_inscripto",
            "_assert_puede_empezar",
        }
    ),
)


def test_toda_ruta_de_escritura_declara_un_control_que_esta_en_el_codigo() -> None:
    errores = errores_de_arquitectura(app, RUTAS, REGLAS)

    assert errores == [], "\n" + "\n".join(errores)
