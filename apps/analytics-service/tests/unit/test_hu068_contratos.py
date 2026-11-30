"""Aceptación HU-068 · contratos del analytics-service (orquestador, antes de
construir; el constructor no la modifica). Ver el docstring de
`packages/platform-ops/tests/test_hu068_aceptacion.py`.

C02  `StudentEpisodeOut` trae `ejercicio_id` y `sin_veredicto`.
C03  Existe `GET /api/v1/analytics/cohort/{comision_id}/episodes/resumen`
     (query `episode_ids`, separados por coma) que devuelve
     `{"items": [{episode_id, student_pseudonym, tarea_titulo,
     ejercicio_titulo, opened_at}]}` desde
     `RealLongitudinalDataSource.resumen_de_episodios`, con el mismo control de
     acceso por comisión que el resto de los endpoints de cohorte.
"""

from __future__ import annotations

from analytics_service.main import app
from analytics_service.routes.analytics import StudentEpisodeOut


def test_c02_el_episodio_del_alumno_trae_ejercicio_y_sin_veredicto() -> None:
    campos = StudentEpisodeOut.model_fields
    assert "ejercicio_id" in campos
    assert "sin_veredicto" in campos


def test_c03_existe_el_resumen_de_episodios_de_la_cohorte() -> None:
    # Corrección del orquestador (30/11): con FastAPI 0.139 los routers
    # incluidos no se listan en `app.routes` (trampa ya documentada en
    # `test_hu033_campus.py`); la fuente de verdad es el esquema OpenAPI.
    rutas = app.openapi()["paths"]
    assert "/api/v1/analytics/cohort/{comision_id}/episodes/resumen" in rutas
