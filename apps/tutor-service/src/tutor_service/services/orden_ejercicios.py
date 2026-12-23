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


def es_docente_de_la_comision(user_id: object, docentes: Iterable[Mapping[str, Any]]) -> bool:
    """True si `user_id` figura en `docentes` (la lista de `usuarios_comision`
    de la comision, con la forma de `UsuarioComisionOut`). Un docente asignado
    que todavia no se logueo viene con `user_id` None: no matchea a nadie."""
    buscado = str(user_id)
    return any(d.get("user_id") is not None and str(d.get("user_id")) == buscado for d in docentes)
