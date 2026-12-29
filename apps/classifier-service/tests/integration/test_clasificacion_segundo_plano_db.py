"""El cierre responde sin esperar al juez, y el juez corre por detrás.

Todo es real (router, Postgres, lock por episodio, índice único y tabla de
pendientes) salvo el CTR y la llamada al ai-gateway. Commitea bajo un tenant
aleatorio y limpia al terminar.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from classifier_service.config import settings
from classifier_service.db import tenant_session
from classifier_service.main import app
from classifier_service.routes import classify_ep
from classifier_service.services import barrido
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

RUTA = "classifier_service.routes.classify_ep"
PROMPT = "prompt_de_prueba_v1"


def _episodio(ep: Any, com: Any, *, cierre: bool = True) -> dict[str, Any]:
    tipos = ["episodio_abierto"]
    for _ in range(3):
        tipos += ["prompt_enviado", "tutor_respondio", "edicion_codigo", "codigo_ejecutado"]
    if cierre:
        tipos.append("episodio_cerrado")
    eventos = [
        {"seq": i, "event_type": t, "ts": f"2026-09-01T10:{i:02d}:00Z", "payload": {}}
        for i, t in enumerate(tipos)
    ]
    return {"episode_id": str(ep), "comision_id": str(com), "events": eventos}


class _Juez:
    """Doble de `clasificar_regimen_llm`: tarda, puede fallar y cuenta."""

    def __init__(self) -> None:
        self.llamadas = 0
        self.falla = False
        self.seguir = asyncio.Event()
        self.seguir.set()

    async def __call__(self, **_k: Any) -> Any:
        self.llamadas += 1
        await self.seguir.wait()
        if self.falla:
            raise ConnectionError("ai-gateway caido")

        class _Veredicto:
            estado, regimen, razon = "ok", "REFLEXIVA", "doble"

            def model_dump(self, **_: Any) -> dict[str, Any]:
                return {"estado": "ok", "regimen": "REFLEXIVA", "prompt_version": PROMPT}

        return _Veredicto()


class _Caso:
    def __init__(self, client: AsyncClient, juez: _Juez, ctr: AsyncMock) -> None:
        self.client, self.juez, self.ctr = client, juez, ctr
        self.tenant, self.ep, self.com = uuid4(), uuid4(), uuid4()
        self.traza()

    def traza(self, *, cierre: bool = True) -> None:
        self.ctr.return_value = _episodio(self.ep, self.com, cierre=cierre)

    async def post(self, rol: str = "estudiante,docente") -> Any:
        # Con límite: si el pedido vuelve a esperar al juez, la prueba falla en
        # vez de colgarse.
        pedido = self.client.post(
            f"/api/v1/classify_episode/{self.ep}",
            headers={
                "X-User-Id": str(uuid4()),
                "X-Tenant-Id": str(self.tenant),
                "X-User-Email": "a@utn.test",
                "X-User-Roles": rol,
            },
        )
        return await asyncio.wait_for(pedido, 5)

    async def sql(self, consulta: str, **p: Any) -> Any:
        async with tenant_session(self.tenant) as s:
            return await s.execute(text(consulta), {"ep": str(self.ep), **p})

    async def filas(self) -> list[Any]:
        r = await self.sql(
            "SELECT appropriation, features, is_current, classifier_config_hash "
            "FROM classifications WHERE episode_id = :ep ORDER BY id"
        )
        return list(r.all())

    async def estado(self) -> str | None:
        r = await self.sql("SELECT estado FROM clasificaciones_pendientes WHERE episode_id = :ep")
        return r.scalar()

    async def terminar(self) -> None:
        from classifier_service.services import segundo_plano

        await asyncio.wait_for(segundo_plano.esperar_todas(), 10)


@pytest.fixture
async def caso(app_db: str, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[_Caso]:
    monkeypatch.setattr(settings, "clasificacion_en_segundo_plano", True)
    monkeypatch.setattr(settings, "eje_fino_llm_enabled", True)
    monkeypatch.setattr(settings, "eje_fino_juez_version", "v1")
    juez, ctr = _Juez(), AsyncMock()
    with (
        patch(f"{RUTA}._fetch_episode_from_ctr", ctr),
        patch(f"{RUTA}.clasificar_regimen_llm", juez),
    ):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
            c = _Caso(client, juez, ctr)
            try:
                yield c
            finally:
                juez.seguir.set()
                await c.terminar()
                await c.sql("DELETE FROM classifications WHERE episode_id = :ep")
                await c.sql("DELETE FROM clasificaciones_pendientes WHERE episode_id = :ep")


async def test_responde_sin_esperar_al_juez_y_clasifica_por_detras(caso: _Caso) -> None:
    caso.juez.seguir.clear()  # el juez no contesta hasta que lo soltemos
    r = await caso.post()
    assert r.status_code == 202, r.text
    assert await caso.estado() == "pendiente"
    assert await caso.filas() == []

    caso.juez.seguir.set()
    await caso.terminar()
    (fila,) = await caso.filas()
    assert fila.appropriation == "apropiacion_reflexiva"
    assert fila.features["regimen_llm"]["prompt_version"] == PROMPT
    assert fila.classifier_config_hash == classify_ep.compute_classifier_config_hash(
        classify_ep.DEFAULT_REFERENCE_PROFILE
    )
    assert await caso.estado() == "clasificado"

    r = await caso.post()
    assert r.status_code == 200
    assert r.json()["appropriation"] == "apropiacion_reflexiva"


async def test_reintentos_y_barrido_no_clasifican_dos_veces(caso: _Caso) -> None:
    caso.juez.seguir.clear()
    respuestas = await asyncio.gather(*(caso.post() for _ in range(5)))
    assert {r.status_code for r in respuestas} == {202}
    # El barrido saltea lo que ya está en curso: no espera el lock (20 s).
    await asyncio.wait_for(barrido.barrer(caso.tenant), 5)

    caso.juez.seguir.set()
    await caso.terminar()
    await barrido.barrer(caso.tenant)
    assert caso.juez.llamadas == 1
    assert len(await caso.filas()) == 1


async def test_si_falla_el_juez_queda_pendiente_y_el_barrido_lo_clasifica(caso: _Caso) -> None:
    caso.juez.falla = True
    assert (await caso.post()).status_code == 202
    await caso.terminar()
    assert caso.juez.llamadas == 1
    assert await caso.filas() == []
    assert await caso.estado() == "pendiente"

    await barrido.barrer(caso.tenant)  # sigue caido
    assert await caso.filas() == []
    assert await caso.estado() == "pendiente"

    caso.juez.falla = False
    await barrido.barrer(caso.tenant)
    (fila,) = await caso.filas()
    assert fila.appropriation == "apropiacion_reflexiva"
    assert fila.features["regimen_llm"]["prompt_version"] == PROMPT
    assert await caso.estado() == "clasificado"


async def test_pasado_el_plazo_se_guarda_para_revision_humana(caso: _Caso) -> None:
    caso.juez.falla = True
    await caso.post()
    await caso.terminar()
    await caso.sql(
        "UPDATE clasificaciones_pendientes SET creado_at = now() - interval '25 hours' "
        "WHERE episode_id = :ep"
    )
    await barrido.barrer(caso.tenant)
    (fila,) = await caso.filas()
    assert fila.features["needs_review"] is True
    assert "error_gateway" in fila.features["needs_review_reason"]
    assert await caso.estado() == "clasificado"


async def test_un_reinicio_a_mitad_no_pierde_el_episodio(caso: _Caso) -> None:
    from classifier_service.services import segundo_plano

    caso.juez.seguir.clear()
    await caso.post()
    async with asyncio.timeout(5):
        while caso.juez.llamadas == 0:
            await asyncio.sleep(0.01)
    await segundo_plano.cancelar_todas()  # lo que hace el apagado del servicio
    assert await caso.filas() == []
    assert await caso.estado() == "pendiente"

    caso.juez.seguir.set()
    await barrido.barrer(caso.tenant)
    assert len(await caso.filas()) == 1


async def test_un_cierre_nuevo_reabre_un_pendiente_descartado(caso: _Caso) -> None:
    caso.traza(cierre=False)
    assert (await caso.post()).status_code == 202
    await caso.sql(
        "UPDATE clasificaciones_pendientes SET estado = 'descartado', "
        "creado_at = now() - interval '9 days' WHERE episode_id = :ep"
    )
    # Sin cierre no se reabre: es el mismo abandonado de antes.
    await caso.post()
    assert await caso.estado() == "descartado"

    caso.traza()
    caso.juez.falla = True
    await caso.post()
    await caso.terminar()
    assert await caso.estado() == "pendiente"
    await barrido.barrer(caso.tenant)
    assert await caso.filas() == [], "el plazo del juez se cuenta desde el cierre nuevo"


async def test_la_reclasificacion_masiva_sigue_esperando_el_resultado(caso: _Caso) -> None:
    r = await caso.post("classifier_worker")
    assert r.status_code == 201, r.text
    assert len(await caso.filas()) == 1


async def test_sin_poder_anotar_el_pendiente_clasifica_en_el_pedido(caso: _Caso) -> None:
    """Sin la anotación, un reinicio perdería el episodio: mejor esperar."""
    with patch(f"{RUTA}.anotar_por_clasificar", AsyncMock(side_effect=RuntimeError("sin tabla"))):
        r = await caso.post()
    assert r.status_code == 201, r.text
