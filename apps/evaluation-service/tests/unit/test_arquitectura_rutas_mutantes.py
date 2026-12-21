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
    Pendiente,
    Propio,
    Reglas,
    errores_de_arquitectura,
)

_PUEDE_CORREGIR = Membresia("_assert_puede_corregir")
_ENTREGA_DE_MI_COMISION = Membresia("_entrega_de_mi_comision")
# Deja pasar al dueño de la entrega, a la supervisión y al staff de la comisión.
_DUENO_O_STAFF = Membresia("_assert_comision_visible")

RUTAS: dict[str, Control] = {
    # ── Entregas ──────────────────────────────────────────────────────
    "POST /api/v1/entregas": Pendiente(
        "AUTHZ-007", "crea la entrega del que llama sin comprobar su inscripción"
    ),
    "POST /api/v1/entregas/{entrega_id}/submit": _DUENO_O_STAFF,
    "PATCH /api/v1/entregas/{entrega_id}/ejercicio/{orden}": _DUENO_O_STAFF,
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
        }
    ),
    hallazgos_abiertos=frozenset({"AUTHZ-007"}),
)


def test_toda_ruta_de_escritura_declara_un_control_que_esta_en_el_codigo() -> None:
    errores = errores_de_arquitectura(app, RUTAS, REGLAS)

    assert errores == [], "\n" + "\n".join(errores)
