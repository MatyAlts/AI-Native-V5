"""Aceptación HU-072 · contratos del analytics-service (orquestador, antes de
construir; el constructor no la modifica). Ver el docstring de
`packages/platform-ops/tests/test_hu072_desanimo.py`.

C02  La lista de episodios del alumno (`StudentEpisodeOut`) trae `desanimo`:
     las citas de `platform_ops.senales_de_desanimo` sobre los mensajes del
     alumno de ese episodio (`prompt_enviado.content`); lista vacía si no hay.
C03  La distribución N1-N4 del episodio (`NLevelDistributionOut`), que es lo
     que lee la pantalla del episodio, trae el mismo `desanimo`.
"""

from __future__ import annotations

from analytics_service.routes.analytics import NLevelDistributionOut, StudentEpisodeOut


def test_c02_el_episodio_del_alumno_trae_desanimo() -> None:
    campo = StudentEpisodeOut.model_fields.get("desanimo")
    assert campo is not None, "StudentEpisodeOut no trae desanimo"
    assert campo.default_factory is not None or campo.default == []


def test_c03_la_distribucion_del_episodio_trae_desanimo() -> None:
    campo = NLevelDistributionOut.model_fields.get("desanimo")
    assert campo is not None, "NLevelDistributionOut no trae desanimo"
    assert campo.default_factory is not None or campo.default == []
