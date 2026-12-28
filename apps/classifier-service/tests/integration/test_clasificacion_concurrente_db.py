"""Dos `POST /classify_episode/{id}` simultáneos del mismo episodio, bajo el
router completo y contra Postgres real (ANV5-AI-007).

Todo es real salvo el CTR y el juez: `tenant_session`, el advisory lock de
`services/lock_episodio.py`, `persist_classification` y el índice único. El
juez es un doble que tarda y cuenta sus llamadas: tiene que ser una.

Commitea de verdad bajo un tenant aleatorio y limpia al terminar.
"""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from classifier_service.main import app
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

RUTA = "classifier_service.routes.classify_ep"


def _episodio(episode_id: Any, comision_id: Any) -> dict[str, Any]:
    return {
        "episode_id": str(episode_id),
        "comision_id": str(comision_id),
        "events": [
            {
                "seq": 0,
                "event_type": "episodio_abierto",
                "ts": "2026-09-01T10:00:00Z",
                "payload": {},
            },
            {
                "seq": 1,
                "event_type": "episodio_cerrado",
                "ts": "2026-09-01T10:05:00Z",
                "payload": {"reason": "completed"},
            },
        ],
    }


async def test_dos_post_simultaneos_llaman_al_juez_una_vez_y_dejan_una_fila(
    app_db: str,
) -> None:
    tenant_id, episode_id, comision_id = uuid4(), uuid4(), uuid4()
    headers = {
        "X-User-Id": str(uuid4()),
        "X-Tenant-Id": str(tenant_id),
        "X-User-Email": "docente@utn.test",
        "X-User-Roles": "docente",
    }
    llamadas = 0

    async def _juez(*_a: Any, **_k: Any) -> None:
        nonlocal llamadas
        llamadas += 1
        await asyncio.sleep(0.5)  # la ventana en la que entraba la segunda

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            with (
                patch(
                    f"{RUTA}._fetch_episode_from_ctr",
                    AsyncMock(return_value=_episodio(episode_id, comision_id)),
                ),
                patch(f"{RUTA}._aplicar_juez_eje_fino", _juez),
            ):
                r1, r2 = await asyncio.gather(
                    client.post(f"/api/v1/classify_episode/{episode_id}", headers=headers),
                    client.post(f"/api/v1/classify_episode/{episode_id}", headers=headers),
                )
                # Un tercero, ya terminado todo: idempotente y sin juez.
                r3 = await client.post(f"/api/v1/classify_episode/{episode_id}", headers=headers)

        assert sorted([r1.status_code, r2.status_code]) == [200, 201], (r1.text, r2.text)
        assert r3.status_code == 200, r3.text
        assert llamadas == 1

        engine = create_async_engine(app_db)
        try:
            async with engine.begin() as conn:
                await conn.execute(
                    text("SELECT set_config('app.current_tenant', :t, true)"),
                    {"t": str(tenant_id)},
                )
                filas = (
                    await conn.execute(
                        text("SELECT count(*) FROM classifications WHERE episode_id = :ep"),
                        {"ep": str(episode_id)},
                    )
                ).scalar()
        finally:
            await engine.dispose()
        assert filas == 1
    finally:
        engine = create_async_engine(app_db)
        try:
            async with engine.begin() as conn:
                await conn.execute(
                    text("SELECT set_config('app.current_tenant', :t, true)"),
                    {"t": str(tenant_id)},
                )
                await conn.execute(
                    text("DELETE FROM classifications WHERE episode_id = :ep"),
                    {"ep": str(episode_id)},
                )
        finally:
            await engine.dispose()
