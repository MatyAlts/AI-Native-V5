"""HU-068 (apoyo del constructor): la ruta de la cola completa `classified_at`.

El contrato C05 (`test_hu068_contratos.py`) solo pide que el campo exista. Esto
prueba que la ruta lo llena con la fecha de la clasificación de cada fila, leída
aparte por id porque `services/review.py` está congelado por HU-007 N03.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

from classifier_service.auth import User
from classifier_service.config import settings
from classifier_service.routes import review as ruta_review
from classifier_service.services.review import ReviewQueueItem

TENANT = UUID("11111111-1111-1111-1111-111111111111")
CUANDO = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


async def test_la_cola_trae_la_fecha_de_cada_clasificacion(monkeypatch) -> None:
    monkeypatch.setattr(settings, "enforce_comision_access", False, raising=False)
    item = ReviewQueueItem(
        episode_id=uuid4(),
        comision_id=uuid4(),
        classification_id=7,
        appropriation="apropiacion_superficial",
        needs_review_reason="juez_v3_inconsistente: x",
        estado_juez="inconsistente",
    )

    async def _list(session: Any, comision_id: UUID | None = None) -> list[ReviewQueueItem]:
        return [item]

    class _S:
        async def execute(self, *_a: Any, **_k: Any) -> Any:
            return SimpleNamespace(all=lambda: [SimpleNamespace(id=7, classified_at=CUANDO)])

    @asynccontextmanager
    async def _ts(_tenant: UUID):
        yield _S()

    monkeypatch.setattr(ruta_review, "list_review_queue", _list)
    monkeypatch.setattr(ruta_review, "tenant_session", _ts)
    user = User(
        id=uuid4(),
        tenant_id=TENANT,
        email="x@y.z",
        roles=frozenset({"docente"}),
        realm=str(TENANT),
    )
    out = await ruta_review.get_review_queue(comision_id=None, user=user)
    assert out.items[0].classified_at == CUANDO
