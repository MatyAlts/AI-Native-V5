"""ANV5-AUTH-001: con solo `estudiante`, las escrituras docentes dan 403 o 404.

Con `DOCENTE_POR_MEMBRESIA` una cuenta sin asignación vigente en
`usuarios_comision` llega con `X-User-Roles: estudiante`. Acá se le pide cada
ruta de escritura del evaluation-service con esa identidad.
"""

from __future__ import annotations

import pytest
from evaluation_service.main import app
from platform_test_utils.solo_estudiante import (
    CODIGOS_DE_RECHAZO,
    codigo_con_solo_estudiante,
    declaraciones_sobrantes,
    rutas_docentes,
)

# Rutas de escritura que NO son de docente, con su motivo. Todas las demás
# tienen que rechazar a una cuenta que solo trae `estudiante`.
NO_DOCENTES: dict[str, str] = {
    "POST /api/v1/entregas": "el alumno crea su entrega",
    "POST /api/v1/entregas/{entrega_id}/submit": "el alumno entrega la suya",
    "PATCH /api/v1/entregas/{entrega_id}/ejercicio/{orden}": "el alumno marca su ejercicio",
    "POST /api/v1/pedidos-ayuda": "el alumno avisa un error de la plataforma",
}


def test_las_rutas_declaradas_como_no_docentes_existen() -> None:
    assert declaraciones_sobrantes(app, NO_DOCENTES) == []


@pytest.mark.parametrize("ruta", rutas_docentes(app, NO_DOCENTES))
def test_solo_estudiante_no_escribe_como_docente(ruta: str) -> None:
    assert codigo_con_solo_estudiante(app, ruta) in CODIGOS_DE_RECHAZO, ruta


def test_la_suite_no_esta_vacia() -> None:
    """Si el listado de rutas dejara de funcionar, la suite pasaría sin probar nada."""
    assert len(rutas_docentes(app, NO_DOCENTES)) >= 11
