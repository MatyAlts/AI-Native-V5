"""Un POST que termina con clasificacion cierra la anotacion pendiente del
episodio; si no, las filas ya clasificadas ocupan el lote del barrido."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from classifier_service.main import app
from classifier_service.routes import classify_ep
from fastapi.responses import JSONResponse
from httpx import ASGITransport, AsyncClient

HEADERS = {
    "X-User-Id": str(uuid4()),
    "X-Tenant-Id": str(uuid4()),
    "X-User-Email": "docente@utn.test",
    "X-User-Roles": "docente",
}


@asynccontextmanager
async def _sesion(_tenant_id: Any) -> AsyncIterator[None]:
    yield None


async def _post(resultado: classify_ep.ResultadoClasificacion, marcar: AsyncMock) -> int:
    episode_id = uuid4()
    with (
        patch.object(classify_ep, "clasificar_episodio", AsyncMock(return_value=resultado)),
        patch.object(classify_ep, "tenant_session", _sesion),
        patch.object(classify_ep, "marcar_clasificado", marcar),
        patch.object(classify_ep, "anotar_pendiente", AsyncMock()),
        patch.object(classify_ep, "_salida", lambda _fila: JSONResponse({"ok": True})),
    ):
        transporte = ASGITransport(app=app)
        async with AsyncClient(transport=transporte, base_url="http://test") as cliente:
            res = await cliente.post(f"/api/v1/classify_episode/{episode_id}", headers=HEADERS)
    return res.status_code


def _resultado(clasificado: bool) -> classify_ep.ResultadoClasificacion:
    fila: Any = object() if clasificado else None
    return classify_ep.ResultadoClasificacion(fila, nueva=False, episode={})


@pytest.mark.asyncio
async def test_con_clasificacion_cierra_el_pendiente() -> None:
    marcar = AsyncMock()
    await _post(_resultado(True), marcar)
    marcar.assert_awaited_once()


@pytest.mark.asyncio
async def test_con_202_no_lo_cierra() -> None:
    marcar = AsyncMock()
    assert await _post(_resultado(False), marcar) == 202
    marcar.assert_not_awaited()


@pytest.mark.asyncio
async def test_si_cerrar_falla_la_respuesta_sale_igual() -> None:
    estado = await _post(_resultado(True), AsyncMock(side_effect=RuntimeError("sin base")))
    assert estado == 200
