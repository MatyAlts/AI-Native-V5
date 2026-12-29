"""Cola en memoria de clasificaciones y corte del barrido con el juez caído."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from classifier_service.config import settings
from classifier_service.routes import classify_ep
from classifier_service.services import barrido, segundo_plano


@pytest.fixture(autouse=True)
async def _limpia():
    yield
    await segundo_plano.cancelar_todas()


async def test_no_corren_mas_a_la_vez_que_el_tope(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "clasificacion_lock_conexiones", 3)
    corriendo = maximo = hechas = 0

    async def trabajo() -> None:
        nonlocal corriendo, maximo, hechas
        corriendo += 1
        maximo = max(maximo, corriendo)
        await asyncio.sleep(0.005)
        corriendo -= 1
        hechas += 1

    for _ in range(20):
        assert segundo_plano.lanzar(uuid4(), uuid4(), trabajo)
    await segundo_plano.esperar_todas()
    assert (maximo, hechas) == (3, 20)


async def test_el_mismo_episodio_no_se_lanza_dos_veces() -> None:
    tenant, ep, trabajo = uuid4(), uuid4(), AsyncMock()
    assert segundo_plano.lanzar(tenant, ep, trabajo) is True
    assert segundo_plano.lanzar(tenant, ep, trabajo) is False
    assert segundo_plano.en_curso(tenant, ep)
    await segundo_plano.esperar_todas()
    trabajo.assert_awaited_once()
    assert not segundo_plano.en_curso(tenant, ep)


async def test_un_error_no_deja_el_episodio_trabado() -> None:
    tenant, ep = uuid4(), uuid4()
    segundo_plano.lanzar(tenant, ep, AsyncMock(side_effect=RuntimeError("x")))
    await segundo_plano.esperar_todas()
    assert not segundo_plano.en_curso(tenant, ep)


async def test_el_barrido_corta_la_pasada_si_el_juez_esta_caido() -> None:
    """Cada intento puede tardar minutos: no se recorre el lote entero."""
    filas = [SimpleNamespace(episode_id=uuid4(), vencido=False, juez_vencido=False)] * 10
    filas = [SimpleNamespace(**{**vars(f), "episode_id": uuid4()}) for f in filas]
    clasificar = AsyncMock(
        return_value=classify_ep.ResultadoClasificacion(
            None, nueva=False, episode={}, juez_fallo=True
        )
    )
    with (
        patch.object(barrido, "_pendientes", AsyncMock(return_value=filas)),
        patch.object(barrido, "_candidatas_a_recalculo", AsyncMock(return_value=[])),
        patch.object(barrido, "_marcar", AsyncMock()),
        patch.object(classify_ep, "clasificar_episodio", clasificar),
    ):
        cuenta = await barrido.barrer(uuid4())
    assert clasificar.await_count == barrido.FALLOS_DEL_JUEZ_PARA_CORTAR == 3
    assert cuenta["siguen_pendientes"] == 3
