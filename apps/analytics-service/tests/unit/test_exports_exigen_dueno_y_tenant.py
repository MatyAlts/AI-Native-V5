"""El estado y la descarga de un export son de quien lo pidio.

EL BUG (auditoria de seguridad 2026-12-21, ANV5-AUTHZ-008)
----------------------------------------------------------
`GET /cohort/export/{job_id}/status` y `GET /cohort/export/{job_id}/download`
no recibian identidad: ni tenant ni usuario. Pedir el export ya exigia ser
staff de la comision, pero con el `job_id` cualquiera leia el estado y bajaba
el dataset. Ademas un export fallido devolvia el tipo y el mensaje de la
excepcion.

EL ARREGLO
----------
- Las dos rutas exigen los headers de identidad y comparan contra el job:
  si no existe, es de otro tenant o lo pidio otro usuario, 404. El mismo 404
  en los tres casos, para no revelar que el job existe.
- Un export fallido responde con un texto fijo; el detalle queda en el log.

Se llama a los handlers directamente con un job puesto a mano en el store.
Viven en `tests/unit/`, que es lo que corre el CI.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from analytics_service.main import app
from analytics_service.routes.analytics import download_export, get_export_status
from analytics_service.services.export import get_job_store
from fastapi import HTTPException
from fastapi.testclient import TestClient
from platform_ops import ExportJob, JobStatus

TENANT = UUID("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa")
OTRO_TENANT = UUID("bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb")
DUENO = UUID("11111111-1111-1111-1111-111111111111")
OTRO_USUARIO = UUID("22222222-2222-2222-2222-222222222222")

DETALLE_INTERNO = "OperationalError: could not connect to server at 10.0.0.7"
DATASET = {"schema_version": "1.0.0", "total_episodes": 3}


@pytest.fixture
def store() -> Any:
    get_job_store.cache_clear()
    yield get_job_store()
    get_job_store.cache_clear()


async def _job(store: Any, estado: JobStatus = JobStatus.SUCCEEDED) -> ExportJob:
    job = ExportJob(
        job_id=uuid4(),
        status=estado,
        comision_id=uuid4(),
        requested_by_user_id=DUENO,
        requested_at=datetime.now(UTC),
        tenant_id=TENANT,
        period_days=90,
        include_prompts=False,
        salt_hash="0" * 16,
        cohort_alias="COHORT",
    )
    if estado == JobStatus.SUCCEEDED:
        job.result_payload = dict(DATASET)
        job.completed_at = datetime.now(UTC)
    if estado == JobStatus.FAILED:
        job.error = DETALLE_INTERNO
        job.completed_at = datetime.now(UTC)
    await store.update(job)
    return job


# ── Quien lo pidio ────────────────────────────────────────────────────


async def test_quien_pidio_el_export_ve_el_estado_y_lo_baja(store: Any) -> None:
    job = await _job(store)

    estado = await get_export_status(job.job_id, tenant_id=TENANT, user_id=DUENO)
    dataset = await download_export(job.job_id, tenant_id=TENANT, user_id=DUENO)

    assert estado["status"] == "succeeded"
    assert estado["job_id"] == str(job.job_id)
    assert dataset == DATASET


# ── Los demas ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("tenant_id", "user_id"),
    [
        pytest.param(TENANT, OTRO_USUARIO, id="otro-usuario-del-mismo-tenant"),
        pytest.param(OTRO_TENANT, DUENO, id="mismo-usuario-en-otro-tenant"),
        pytest.param(OTRO_TENANT, OTRO_USUARIO, id="otro-tenant-y-otro-usuario"),
    ],
)
async def test_el_export_de_otro_da_404_en_estado_y_en_descarga(
    store: Any, tenant_id: UUID, user_id: UUID
) -> None:
    job = await _job(store)

    with pytest.raises(HTTPException) as exc_estado:
        await get_export_status(job.job_id, tenant_id=tenant_id, user_id=user_id)
    with pytest.raises(HTTPException) as exc_descarga:
        await download_export(job.job_id, tenant_id=tenant_id, user_id=user_id)

    assert exc_estado.value.status_code == 404
    assert exc_descarga.value.status_code == 404


async def test_el_404_de_un_export_ajeno_es_igual_al_de_uno_que_no_existe(store: Any) -> None:
    """La respuesta no deja saber si el `job_id` existe."""
    job = await _job(store)

    fantasma = uuid4()

    with pytest.raises(HTTPException) as ajeno:
        await get_export_status(job.job_id, tenant_id=TENANT, user_id=OTRO_USUARIO)
    with pytest.raises(HTTPException) as no_existe:
        await get_export_status(fantasma, tenant_id=TENANT, user_id=DUENO)

    assert ajeno.value.status_code == no_existe.value.status_code == 404
    # Mismo texto, salvo el id que mandó el propio cliente.
    texto_ajeno = str(ajeno.value.detail).replace(str(job.job_id), "ID")
    texto_no_existe = str(no_existe.value.detail).replace(str(fantasma), "ID")
    assert texto_ajeno == texto_no_existe


@pytest.mark.parametrize("ruta", ["status", "download"])
def test_sin_headers_de_identidad_da_401(ruta: str) -> None:
    client = TestClient(app)  # sin `with`: no arranca el worker

    r = client.get(f"/api/v1/analytics/cohort/export/{uuid4()}/{ruta}")

    assert r.status_code == 401


# ── Un export que fallo no cuenta por que ─────────────────────────────


async def test_la_descarga_de_un_export_fallido_no_devuelve_el_detalle(store: Any) -> None:
    job = await _job(store, JobStatus.FAILED)

    with pytest.raises(HTTPException) as exc:
        await download_export(job.job_id, tenant_id=TENANT, user_id=DUENO)

    assert exc.value.status_code == 500
    assert "OperationalError" not in str(exc.value.detail)
    assert "10.0.0.7" not in str(exc.value.detail)


async def test_el_estado_de_un_export_fallido_no_devuelve_el_detalle(store: Any) -> None:
    job = await _job(store, JobStatus.FAILED)

    estado = await get_export_status(job.job_id, tenant_id=TENANT, user_id=DUENO)

    assert estado["status"] == "failed"
    assert estado["error"]
    assert "OperationalError" not in estado["error"]
    assert "10.0.0.7" not in estado["error"]


async def test_el_estado_de_un_export_que_no_fallo_no_trae_error(store: Any) -> None:
    job = await _job(store)

    estado = await get_export_status(job.job_id, tenant_id=TENANT, user_id=DUENO)

    assert estado["error"] is None
