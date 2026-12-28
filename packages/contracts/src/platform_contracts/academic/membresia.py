"""Cuándo una asignación de `usuarios_comision` está vigente.

`usuarios_comision` (base `academic_main`) dice quién es staff de qué comisión.
La leen cinco servicios, cada uno con su consulta, para decidir si un usuario
puede ver o tocar lo de una comisión. Una asignación vale mientras no esté
borrada (`deleted_at`) y no haya pasado su `fecha_hasta`.

El criterio vive ACÁ, una sola vez. Antes cada consulta lo escribía a mano y la
mayoría se olvidaba de `fecha_hasta`: un docente con la asignación vencida
conservaba el acceso hasta que un administrador borrara la fila.

Toda consulta que use `usuarios_comision` para autorizar arma su `WHERE` con
`asignacion_vigente_sql()`. Un test por servicio
(`test_consultas_de_membresia_miran_la_vigencia`) falla si aparece una que no.

`fecha_desde` NO entra: ninguna consulta la miraba y sumarla es otro cambio de
comportamiento. La fecha de corte es `CURRENT_DATE` del servidor de base (UTC):
una asignación vence unas horas antes de la medianoche argentina.
"""

from __future__ import annotations

# Sin alias de tabla. Para una consulta con alias, `asignacion_vigente_sql("uc")`.
ASIGNACION_VIGENTE_SQL = (
    "deleted_at IS NULL AND (fecha_hasta IS NULL OR fecha_hasta >= CURRENT_DATE)"
)


def asignacion_vigente_sql(alias: str = "") -> str:
    """El predicado de vigencia, con las columnas calificadas por `alias`.

    `alias` es el alias de `usuarios_comision` en la consulta (`"uc"`); vacío si
    la tabla no tiene alias. Es un nombre escrito en el código, nunca un dato
    del pedido.
    """
    if not alias:
        return ASIGNACION_VIGENTE_SQL
    if not alias.isidentifier():
        raise ValueError(f"alias de tabla inválido: {alias!r}")
    return (
        f"{alias}.deleted_at IS NULL "
        f"AND ({alias}.fecha_hasta IS NULL OR {alias}.fecha_hasta >= CURRENT_DATE)"
    )
