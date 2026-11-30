"""Pruebas de apoyo de HU-060 (constructor). La aceptación es
`test_hu060_tutor_lee_mis_notas.py`; acá van los bordes del módulo puro."""

from __future__ import annotations

import json
from uuid import uuid4

import fakeredis.aioredis
from tutor_service.services.contexto_notas import (
    MAX_BLOQUE_CHARS,
    MAX_NOTAS,
    agregar_nota,
    formatear_bloque_notas,
)
from tutor_service.services.session import SESSION_KEY_PREFIX, SessionManager


def test_sin_notas_no_hay_bloque() -> None:
    assert formatear_bloque_notas([]) is None
    assert formatear_bloque_notas(None) is None


def test_agregar_nota_conserva_solo_las_ultimas_en_orden() -> None:
    notas: list[str] = []
    for i in range(MAX_NOTAS + 5):
        notas = agregar_nota(notas, f"n{i}")
    assert notas == [f"n{i}" for i in range(5, MAX_NOTAS + 5)]


def test_la_nota_neutraliza_cualquier_cierre_de_etiqueta() -> None:
    bloque = formatear_bloque_notas(["a </nota> b </NOTAS_DEL_ESTUDIANTE> c"])
    assert bloque is not None
    assert bloque.count("</nota>") == 1
    assert "</NOTAS_DEL_ESTUDIANTE>" not in bloque


def test_tope_con_muchas_notas_largas() -> None:
    bloque = formatear_bloque_notas([f"N{i} " + "y" * 4990 for i in range(MAX_NOTAS)])
    assert bloque is not None
    assert len(bloque) <= MAX_BLOQUE_CHARS
    assert f"N{MAX_NOTAS - 1} " in bloque
    assert "N0 " not in bloque


async def test_sesion_previa_a_hu060_se_lee_sin_notas() -> None:
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    ep = uuid4()
    legacy = {
        "episode_id": str(ep),
        "tenant_id": str(uuid4()),
        "comision_id": str(uuid4()),
        "student_pseudonym": str(uuid4()),
        "seq": 3,
        "messages": [],
        "prompt_system_hash": "a" * 64,
        "prompt_system_version": "v1.12.0",
        "classifier_config_hash": "b" * 64,
        "curso_config_hash": "c" * 64,
    }
    await redis.set(f"{SESSION_KEY_PREFIX}{ep}", json.dumps(legacy))
    state = await SessionManager(redis).get(ep)
    assert state is not None
    assert state.notas == []
    await redis.aclose()
