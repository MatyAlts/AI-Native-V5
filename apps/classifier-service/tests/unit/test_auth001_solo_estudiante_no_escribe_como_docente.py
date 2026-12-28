"""ANV5-AUTH-001: con solo `estudiante`, las escrituras docentes dan 403 o 404.

Con `DOCENTE_POR_MEMBRESIA` una cuenta sin asignación vigente en
`usuarios_comision` llega con `X-User-Roles: estudiante`. Acá se le pide cada
ruta de escritura del classifier-service con esa identidad.

Las rutas del estudio de codificación (ADR-063) no son de docente: las abre la
membresía del estudio o un rol de supervisión, nunca el rol `docente`.
"""

from __future__ import annotations

import pytest
from classifier_service.main import app
from platform_test_utils.solo_estudiante import (
    CODIGOS_DE_RECHAZO,
    codigo_con_solo_estudiante,
    declaraciones_sobrantes,
    rutas_docentes,
)

# Rutas de escritura que NO son de docente, con su motivo. Todas las demás
# tienen que rechazar a una cuenta que solo trae `estudiante`.
NO_DOCENTES: dict[str, str] = {
    "POST /api/v1/classify_episode/{episode_id}": (
        "la pide el alumno al cerrar su episodio; el CTR decide de quién es"
    ),
    **dict.fromkeys(
        (
            "POST /api/v1/interrater/estudios",
            "PUT /api/v1/interrater/estudios/{clave}/codebook-vigente",
            "POST /api/v1/interrater/estudios/{clave}/codebook",
            "PUT /api/v1/interrater/estudios/{clave}/codebook/{etiqueta}",
            "POST /api/v1/interrater/estudios/{clave}/codebook/{etiqueta}/congelar",
            "POST /api/v1/interrater/estudios/{clave}/codebook/{etiqueta}/anclas",
            "PUT /api/v1/interrater/estudios/{clave}/codebook/{etiqueta}/anclas/{item_id}",
            "DELETE /api/v1/interrater/estudios/{clave}/codebook/{etiqueta}/anclas/{item_id}",
            "POST /api/v1/interrater/estudios/{clave}/membresias",
            "DELETE /api/v1/interrater/estudios/{clave}/membresias/{membresia_id}",
            "POST /api/v1/interrater/estudios/{clave}/muestra",
            "POST /api/v1/interrater/estudios/{clave}/enunciados",
            "POST /api/v1/interrater/estudios/{clave}/enunciados/{enunciado_id}/revision",
            "POST /api/v1/interrater/estudios/{clave}/entrenamiento/{item_id}/respuesta",
            "POST /api/v1/interrater/estudios/{clave}/mi-codificacion/cerrar",
            "PUT /api/v1/interrater/estudios/{clave}/items/{item_id}/mi-etiqueta",
        ),
        "estudio de codificación: membresía del estudio o supervisión",
    ),
}


def test_las_rutas_declaradas_como_no_docentes_existen() -> None:
    assert declaraciones_sobrantes(app, NO_DOCENTES) == []


@pytest.mark.parametrize("ruta", rutas_docentes(app, NO_DOCENTES))
def test_solo_estudiante_no_escribe_como_docente(ruta: str) -> None:
    assert codigo_con_solo_estudiante(app, ruta) in CODIGOS_DE_RECHAZO, ruta


def test_la_suite_no_esta_vacia() -> None:
    """Si el listado de rutas dejara de funcionar, la suite pasaría sin probar nada."""
    assert len(rutas_docentes(app, NO_DOCENTES)) >= 2
