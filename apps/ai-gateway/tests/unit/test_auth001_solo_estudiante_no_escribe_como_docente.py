"""ANV5-AUTH-001: con solo `estudiante`, las escrituras docentes dan 403 o 404.

Con `DOCENTE_POR_MEMBRESIA` una cuenta sin asignación vigente en
`usuarios_comision` llega con `X-User-Roles: estudiante`. Acá se le pide cada
ruta de escritura del ai-gateway con esa identidad.

Las claves BYOK son de la supervisión: ni `docente` ni `estudiante` las tocan.
"""

from __future__ import annotations

import pytest
from ai_gateway.main import app
from platform_test_utils.solo_estudiante import (
    CODIGOS_DE_RECHAZO,
    codigo_con_solo_estudiante,
    declaraciones_sobrantes,
    rutas_docentes,
)

# Rutas de escritura que NO son de docente, con su motivo. Todas las demás
# tienen que rechazar a una cuenta que solo trae `estudiante`.
NO_DOCENTES: dict[str, str] = {
    "POST /api/v1/complete": "solo entre servicios: exige el token interno",
    "POST /api/v1/stream": "solo entre servicios: exige el token interno",
}


def test_las_rutas_declaradas_como_no_docentes_existen() -> None:
    assert declaraciones_sobrantes(app, NO_DOCENTES) == []


@pytest.mark.parametrize("ruta", rutas_docentes(app, NO_DOCENTES))
def test_solo_estudiante_no_escribe_como_docente(ruta: str) -> None:
    assert codigo_con_solo_estudiante(app, ruta) in CODIGOS_DE_RECHAZO, ruta


def test_la_suite_no_esta_vacia() -> None:
    """Si el listado de rutas dejara de funcionar, la suite pasaría sin probar nada."""
    assert len(rutas_docentes(app, NO_DOCENTES)) >= 4
