"""Aceptación HU-068 · contratos del classifier-service (orquestador, antes de
construir; el constructor no la modifica). Ver el docstring de
`packages/platform-ops/tests/test_hu068_aceptacion.py`.

C04  `GET /classifications/{id}` (`_salida`) expone `sin_veredicto`
     (calculado con `platform_ops.sin_veredicto`) y `needs_review_reason`, para
     que la pantalla del episodio no muestre la etiqueta del clasificador por
     comportamiento como si fuera el veredicto.
C05  Cada ítem de la cola de revisión trae `classified_at`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from classifier_service.models import Classification
from classifier_service.routes import review
from classifier_service.routes.classify_ep import _salida


def _clasificacion(features: dict) -> Classification:
    return Classification(
        id=1,
        episode_id=uuid4(),
        tenant_id=uuid4(),
        comision_id=uuid4(),
        classifier_config_hash="c" * 64,
        appropriation="apropiacion_superficial",
        appropriation_reason="x",
        classified_at=datetime(2026, 11, 30, 12, 0, tzinfo=UTC),
        is_current=True,
        features=features,
    )


def test_c04_sin_veredicto_y_motivo_en_la_salida() -> None:
    out = _salida(
        _clasificacion({"needs_review": True, "needs_review_reason": "juez_v3_inconsistente: x"})
    ).model_dump()
    assert out.get("sin_veredicto") is True
    assert out.get("needs_review_reason") == "juez_v3_inconsistente: x"


def test_c04_con_veredicto_no_marca_sin_veredicto() -> None:
    out = _salida(_clasificacion({"regimen_llm": {"estado": "ok"}})).model_dump()
    assert out.get("sin_veredicto") is False


def test_c04_revisada_por_un_docente_no_marca_sin_veredicto() -> None:
    out = _salida(
        _clasificacion({"needs_review": True, "revision_humana": {"verdict": "x"}})
    ).model_dump()
    assert out.get("sin_veredicto") is False


def test_c05_la_cola_trae_la_fecha() -> None:
    assert "classified_at" in review.ReviewQueueItemOut.model_fields
