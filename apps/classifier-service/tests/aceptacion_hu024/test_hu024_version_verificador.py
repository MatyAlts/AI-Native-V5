"""HU-024 · Cada veredicto dice con qué verificador de citas se emitió.

El verificador de citas decide si un veredicto queda en `salida_invalida` o tiene
régimen, sin que cambie el prompt ni `PROMPT_VERSION`. HU-024 lo amplía (citas
repartidas entre los textos del localizador), así que un mismo episodio puede
pasar de «sin poder evaluar» a tener veredicto. Para que eso sea auditable, el
resultado persiste `verificador_citas_version`.

V01  Un veredicto nuevo del juez v2 lleva `citas_v2`.
V02  Un veredicto nuevo del juez v3 lleva `citas_v2`.
V03  Un veredicto viejo releído de la base (sin el campo) queda en None, no en la
     versión actual: no se lo atribuye al verificador nuevo.
"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import UUID

from classifier_service.services.juez_v2 import (
    VERIFICADOR_CITAS_VERSION,
    RegimenV2Result,
    clasificar_regimen_v2,
)
from classifier_service.services.juez_v3 import RegimenV3Result, clasificar_regimen_v3

TENANT = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")

EVENTOS = [
    {
        "seq": 0,
        "event_type": "episodio_abierto",
        "ts": "2026-11-20T10:00:00Z",
        "payload": {"language": "python"},
    },
    {
        "seq": 1,
        "event_type": "prompt_enviado",
        "ts": "2026-11-20T10:00:01Z",
        "payload": {"content": "creo que el for se pasa de largo"},
    },
]


async def _completar(**_kw):
    # JSON roto: el juez arma igual su resultado (error_parseo) por el mismo
    # camino que un veredicto, y ese es el que tiene que llevar la versión.
    return SimpleNamespace(content="{no es json", output_tokens=10, provider="openrouter")


def test_la_version_actual_es_citas_v2() -> None:
    assert VERIFICADOR_CITAS_VERSION == "citas_v2"


async def test_v01_juez_v2_persiste_la_version_del_verificador() -> None:
    res = await clasificar_regimen_v2(
        events=EVENTOS,
        enunciado="e",
        episode_id="id",
        complete=_completar,
        model="m",
        tenant_id=TENANT,
    )
    assert res.verificador_citas_version == "citas_v2"
    assert res.model_dump()["verificador_citas_version"] == "citas_v2"


async def test_v02_juez_v3_persiste_la_version_del_verificador() -> None:
    res = await clasificar_regimen_v3(
        events=EVENTOS,
        enunciado="e",
        episode_id="id",
        complete=_completar,
        model="m",
        tenant_id=TENANT,
    )
    assert res.verificador_citas_version == "citas_v2"


def test_v03_un_veredicto_viejo_releido_no_se_atribuye_al_verificador_nuevo() -> None:
    viejo = {
        "estado": "salida_invalida",
        "regimen": None,
        "confianza": None,
        "raw": None,
        "razon": "cita no textual",
        "model_used": "m",
        "prompt_version": "mtac_v1_juez_v2.0.0",
        "juez_version": "v2",
    }
    assert RegimenV2Result.model_validate(viejo).verificador_citas_version is None
    assert (
        RegimenV3Result.model_validate({**viejo, "juez_version": "v3"}).verificador_citas_version
        is None
    )
