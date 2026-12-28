"""Aislamiento entre dos tenants en lo que el analytics-service guarda en memoria.

Dos tenants sinteticos, A y B (ANV5-MT-001, ADR-067). Este archivo junta lo que
tiene que seguir siendo cierto cuando haya un segundo tenant:

- un job de export es de un tenant: ni el mismo `user_id` ni un rol de
  administracion de otro tenant ven su estado o bajan su dataset. Las rutas no
  miran el rol: comparan tenant y usuario contra el job;
- el cache de `/cohort/{id}/progression` lleva el tenant en la clave: el mismo
  `comision_id` pedido desde otro tenant no recibe lo cacheado.

El cache de `/alerts-summary` ya tiene su prueba en
`test_cohort_alerts_summary_cache.py`, y el dueno del export, la suya en
`test_exports_exigen_dueno_y_tenant.py`.

Unitarios con dobles: el store de jobs es el de memoria y las bases explotan
si alguien llega a tocarlas.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from analytics_service.main import app
from analytics_service.routes import analytics as mod
from analytics_service.services import export as export_mod
from fastapi import HTTPException
from fastapi.testclient import TestClient
from platform_ops import ExportJob, JobStatus

TENANT_A = UUID("aaaaaaaa-0000-4000-8000-00000000000a")
TENANT_B = UUID("bbbbbbbb-0000-4000-8000-00000000000b")
USUARIO = UUID("11111111-1111-4111-8111-111111111111")

DATASET = {"schema_version": "1.0.0", "total_episodes": 3}


# ── Jobs de export ────────────────────────────────────────────────────


@pytest.fixture
def store() -> Any:
    export_mod.get_job_store.cache_clear()
    yield export_mod.get_job_store()
    export_mod.get_job_store.cache_clear()


async def _job_del_tenant(store: Any, tenant_id: UUID) -> ExportJob:
    job = ExportJob(
        job_id=uuid4(),
        status=JobStatus.SUCCEEDED,
        comision_id=uuid4(),
        requested_by_user_id=USUARIO,
        requested_at=datetime.now(UTC),
        tenant_id=tenant_id,
        period_days=90,
        include_prompts=False,
        salt_hash="0" * 16,
        cohort_alias="COHORT",
    )
    job.result_payload = dict(DATASET)
    job.completed_at = datetime.now(UTC)
    await store.update(job)
    return job


async def test_cada_tenant_ve_solo_sus_jobs_aunque_el_usuario_sea_el_mismo(store: Any) -> None:
    job_a = await _job_del_tenant(store, TENANT_A)
    job_b = await _job_del_tenant(store, TENANT_B)

    assert await mod.download_export(job_a.job_id, tenant_id=TENANT_A, user_id=USUARIO) == DATASET
    assert await mod.download_export(job_b.job_id, tenant_id=TENANT_B, user_id=USUARIO) == DATASET

    for job, tenant_ajeno in ((job_a, TENANT_B), (job_b, TENANT_A)):
        for handler in (mod.get_export_status, mod.download_export):
            with pytest.raises(HTTPException) as exc:
                await handler(job.job_id, tenant_id=tenant_ajeno, user_id=USUARIO)
            assert exc.value.status_code == 404


def test_las_rutas_del_export_no_reciben_el_rol() -> None:
    """Ningun rol abre un job ajeno: los handlers ni siquiera lo reciben.

    Si alguien agrega una excepcion por rol (por ejemplo `superadmin`), este
    test obliga a mirar el ADR-067 antes: `superadmin` es de un tenant.
    """
    import inspect

    for handler in (mod.get_export_status, mod.download_export, mod._job_del_que_llama):
        parametros = set(inspect.signature(handler).parameters)
        assert not {p for p in parametros if "rol" in p.lower() or "role" in p.lower()}, handler


# ── Cache de progression ──────────────────────────────────────────────


class _BaseNoDisponibleError(RuntimeError):
    pass


def _la_base_explota() -> None:
    raise _BaseNoDisponibleError("no habia que llegar a la base")


def _progresion(comision: UUID) -> mod.CohortProgressionOut:
    return mod.CohortProgressionOut(
        comision_id=comision,
        n_students=7,
        n_students_with_enough_data=7,
        mejorando=3,
        estable=2,
        empeorando=2,
        insuficiente=0,
        net_progression_ratio=0.14,
        trajectories=[],
    )


@pytest.fixture
def modo_real_sin_base(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(export_mod, "_real_data_source_enabled", lambda: True)
    monkeypatch.setattr(mod, "get_ctr_engine", _la_base_explota)
    mod._progression_cache.clear()
    yield
    mod._progression_cache.clear()


def _headers(tenant: UUID) -> dict[str, str]:
    return {"X-Tenant-Id": str(tenant), "X-User-Id": str(USUARIO)}


def test_la_progresion_cacheada_del_tenant_a_no_se_sirve_al_tenant_b(
    modo_real_sin_base: Any,
) -> None:
    comision = uuid4()
    mod._progression_cache_set((str(TENANT_A), str(comision), ""), _progresion(comision))
    ruta = f"/api/v1/analytics/cohort/{comision}/progression"

    with TestClient(app) as client:
        del_tenant_a = client.get(ruta, headers=_headers(TENANT_A))

    assert del_tenant_a.status_code == 200
    assert del_tenant_a.json()["n_students"] == 7

    # Desde B no hay hit: el pedido sigue de largo hacia la base (que aca explota).
    with TestClient(app) as client, pytest.raises(_BaseNoDisponibleError):
        client.get(ruta, headers=_headers(TENANT_B))
