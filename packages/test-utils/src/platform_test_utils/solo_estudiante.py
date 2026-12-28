"""Suite «una cuenta que solo trae `estudiante` no escribe como docente».

Con `DOCENTE_POR_MEMBRESIA` (ANV5-AUTH-001) el api-gateway deja de dar el rol
`docente` a toda cuenta: quien no tiene una asignación vigente en
`usuarios_comision` llega a los servicios con `X-User-Roles: estudiante`. Esta
suite le hace a cada ruta de escritura de un servicio un pedido con esa
identidad y exige 403 o 404.

Cada servicio declara qué rutas de escritura NO son de docente (las usa el
alumno, son del propio usuario, o solo las llama otro servicio) con su motivo.
Todas las demás entran a la suite solas: una ruta de escritura nueva queda
cubierta sin tocar el test, y si es para alumnos hay que declararla.

Es complementaria al test de arquitectura (`rutas_mutantes`), que lee el
código. Esta ejecuta la app. El pedido lleva un cuerpo vacío y UUIDs al azar en
el path: alcanza para llegar al control de rol, que corre antes de validar el
cuerpo. Los tests de comportamiento de cada ruta siguen siendo los que prueban
la membresía con datos.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any
from uuid import uuid4

from platform_test_utils.rutas_mutantes import rutas_de_escritura

CODIGOS_DE_RECHAZO = frozenset({403, 404})

_PARAMETRO = re.compile(r"\{([^}:]+)(?::[^}]+)?\}")


def identidad_solo_estudiante() -> dict[str, str]:
    """Headers de una cuenta sin asignación docente, como los emite el gateway."""
    return {
        "X-User-Id": str(uuid4()),
        "X-Tenant-Id": str(uuid4()),
        "X-User-Email": "alumna@example.test",
        "X-User-Roles": "estudiante",
    }


def rutas_docentes(app: Any, no_docentes: Mapping[str, str]) -> list[str]:
    """Las rutas de escritura de `app` que no están declaradas en `no_docentes`."""
    return sorted(set(rutas_de_escritura(app)) - set(no_docentes))


def declaraciones_sobrantes(app: Any, no_docentes: Mapping[str, str]) -> list[str]:
    """Rutas declaradas en `no_docentes` que la app ya no tiene."""
    return sorted(set(no_docentes) - set(rutas_de_escritura(app)))


def codigo_con_solo_estudiante(
    app: Any, ruta: str, parametros: Mapping[str, str] | None = None
) -> int:
    """Código HTTP de `ruta` (`"MÉTODO /path"`) pedida con solo `estudiante`."""
    from fastapi.testclient import TestClient

    metodo, path = ruta.split(" ", 1)
    valores = dict(parametros or {})
    path = _PARAMETRO.sub(lambda m: valores.get(m.group(1), str(uuid4())), path)
    cliente = TestClient(app, raise_server_exceptions=False)
    respuesta = cliente.request(metodo, path, headers=identidad_solo_estudiante(), json={})
    return respuesta.status_code
