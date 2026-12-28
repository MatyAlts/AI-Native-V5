"""Desbloqueo secuencial de los ejercicios de un TP (HU-038).

Un ejercicio se puede abrir si todos los ejercicios QUE EXISTEN con `orden`
menor estan completados. Los numeros que no existen no cuentan: un TP con
ordenes 1, 2, 3, 101 deja abrir el 101 con el 1, el 2 y el 3 completos (antes
se exigia el `orden - 1`, que puede no existir, y el TP quedaba trabado).

Espejo de `estaBloqueado` del web-student (`apps/web-student/src/lib/
estaBloqueado.ts`). Funciones puras: `estados` es la lista `ejercicio_estados`
de la entrega (dicts con `orden` y `completado`).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime
from typing import Any


def primer_anterior_sin_completar(
    ejercicio_orden: int, estados: Iterable[Mapping[str, Any]]
) -> int | None:
    """El menor `orden` anterior a `ejercicio_orden` que existe y no esta
    completado, o None si no hay ninguno."""
    pendientes = [
        e["orden"]
        for e in estados
        if isinstance(e.get("orden"), int)
        and e["orden"] < ejercicio_orden
        and not e.get("completado")
    ]
    return min(pendientes) if pendientes else None


def ejercicio_anterior_completado(
    ejercicio_orden: int, estados: Iterable[Mapping[str, Any]]
) -> bool:
    """True si todos los ejercicios que existen con orden menor estan
    completados (sin anteriores, True)."""
    return primer_anterior_sin_completar(ejercicio_orden, estados) is None


# ── Quien puede abrir los ejercicios en cualquier orden ────────────────
#
# El docente que entra con "Ver como alumno" (HU-022) usa SU cuenta, inscripta
# como un alumno mas, asi que le tocaba el mismo orden obligatorio que al
# alumno. Para probar un TP necesita saltar al ejercicio que quiera.
#
# Quedan libres del orden: los admins y los docentes ASIGNADOS a la comision.
# NUNCA "cualquiera con rol docente": el api-gateway corre con
# `clerk_base_roles = "estudiante,docente"`, o sea que TODO usuario logueado
# trae el rol `docente`; eximir por ese rol liberaria a todos los alumnos.
# `superadmin` y `docente_admin` si son seguros: el gateway solo los da a los
# emails de `CLERK_ADMIN_EMAILS`.

ROLES_ADMIN: frozenset[str] = frozenset({"superadmin", "docente_admin"})


def es_admin(roles: Iterable[str]) -> bool:
    """True si entre los roles hay alguno de admin (nunca por `docente`)."""
    return any(r in ROLES_ADMIN for r in roles)


def _asignacion_vencida(docente: Mapping[str, Any], hoy: date) -> bool:
    """True si la asignacion tiene `fecha_hasta` y ya paso.

    El listado del academic-service trae tambien las asignaciones vencidas (es
    el que usa el administrador para gestionarlas), asi que la vigencia se mira
    aca. Una fecha que no se puede leer cuenta como vencida: ante la duda, no
    es staff.
    """
    hasta = docente.get("fecha_hasta")
    if hasta is None:
        return False
    try:
        return date.fromisoformat(str(hasta)[:10]) < hoy
    except ValueError:
        return True


def es_docente_de_la_comision(
    user_id: object,
    docentes: Iterable[Mapping[str, Any]],
    *,
    hoy: date | None = None,
) -> bool:
    """True si `user_id` figura en `docentes` (la lista de `usuarios_comision`
    de la comision, con la forma de `UsuarioComisionOut`) con una asignacion
    vigente. Un docente asignado que todavia no se logueo viene con `user_id`
    None: no matchea a nadie. Una asignacion con `fecha_hasta` vencida tampoco:
    es el mismo criterio que `platform_contracts.academic.membresia`.

    `hoy` es la fecha de corte; por defecto, la de hoy en UTC, que es la que
    usa la base (`CURRENT_DATE`) en el resto de los servicios.
    """
    buscado = str(user_id)
    corte = hoy or datetime.now(UTC).date()
    return any(
        d.get("user_id") is not None
        and str(d.get("user_id")) == buscado
        and not _asignacion_vencida(d, corte)
        for d in docentes
    )
