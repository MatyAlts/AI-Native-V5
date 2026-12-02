"""Cache TTL de GET /cohort/{id}/alerts-summary (optimización de la portada docente).

La portada del panel docente pide este endpoint una vez por comisión, todas a
la vez, y el cómputo es CPU-bound sobre la única instancia de analytics: las
llamadas esperaban en fila (medido en prod el 02/12/2026). El cache reusa el
resultado 10 min por (tenant, comisión, periodo).

Lo que estos tests fijan:
- un hit NO toca las bases (devuelve lo cacheado aunque las DBs exploten);
- la clave incluye el tenant: otro tenant con el mismo comision_id NO recibe
  el resultado cacheado (sería una fuga entre universidades);
- vencido el TTL, se vuelve a calcular;
- el guard de acceso sigue corriendo antes del cache (sin headers → 401).
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from analytics_service.main import app
from analytics_service.routes import analytics as mod
from analytics_service.services import export as export_mod
from fastapi.testclient import TestClient

_TENANT = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
_OTRO_TENANT = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
_USER = "11111111-1111-1111-1111-111111111111"


def _headers(tenant: str = _TENANT) -> dict[str, str]:
    return {"X-Tenant-Id": tenant, "X-User-Id": _USER}


def _resumen(comision: str) -> mod.CohortAlertsSummaryOut:
    return mod.CohortAlertsSummaryOut(
        comision_id=comision,
        n_students_evaluated=7,
        min_students_threshold=5,
        insufficient_data=False,
        alerts_summary=mod.CohortAlertsSummaryCounts(
            regresion_vs_cohorte=1,
            bottom_quartile=2,
            slope_negativo_significativo=0,
            students_with_any_alert=3,
        ),
        labeler_version=mod.ALERTS_VERSION,
    )


class _DBNoDisponibleError(RuntimeError):
    pass


def _db_explota() -> None:
    raise _DBNoDisponibleError("el cache debía evitar tocar la base")


@pytest.fixture
def modo_real_sin_db(monkeypatch: pytest.MonkeyPatch):
    """Modo real (con DBs configuradas) pero cualquier acceso a la base explota.

    Si el endpoint llega a la base, la request falla: así se ve si hubo hit.
    El guard de comisión ya es no-op en los unit tests (conftest).
    """
    monkeypatch.setattr(export_mod, "_real_data_source_enabled", lambda: True)
    monkeypatch.setattr(mod, "get_ctr_engine", _db_explota)
    mod._alerts_summary_cache.clear()
    yield
    mod._alerts_summary_cache.clear()


def test_hit_devuelve_lo_cacheado_sin_tocar_la_base(modo_real_sin_db) -> None:
    comision = str(uuid4())
    mod._alerts_summary_cache_set((_TENANT, comision, ""), _resumen(comision))

    with TestClient(app) as client:
        r = client.get(f"/api/v1/analytics/cohort/{comision}/alerts-summary", headers=_headers())

    assert r.status_code == 200
    data = r.json()
    assert data["n_students_evaluated"] == 7
    assert data["alerts_summary"]["students_with_any_alert"] == 3


def test_otro_tenant_no_recibe_el_cache(modo_real_sin_db) -> None:
    comision = str(uuid4())
    mod._alerts_summary_cache_set((_TENANT, comision, ""), _resumen(comision))

    with (
        TestClient(app, raise_server_exceptions=True) as client,
        pytest.raises(_DBNoDisponibleError),
    ):
        client.get(
            f"/api/v1/analytics/cohort/{comision}/alerts-summary",
            headers=_headers(_OTRO_TENANT),
        )


def test_vencido_el_ttl_vuelve_a_calcular(modo_real_sin_db) -> None:
    """Se envejece la entrada a mano: parchear `time.monotonic` cuelga el loop."""
    comision = str(uuid4())
    key = (_TENANT, comision, "")
    ttl = mod._ALERTS_SUMMARY_CACHE_TTL_SEC

    mod._alerts_summary_cache[key] = (mod.time.monotonic() - (ttl - 5), _resumen(comision))
    assert mod._alerts_summary_cache_get(key) is not None

    mod._alerts_summary_cache[key] = (mod.time.monotonic() - (ttl + 1), _resumen(comision))
    with TestClient(app) as client, pytest.raises(_DBNoDisponibleError):
        client.get(f"/api/v1/analytics/cohort/{comision}/alerts-summary", headers=_headers())
    assert key not in mod._alerts_summary_cache


def test_sin_headers_401_aunque_haya_cache(modo_real_sin_db) -> None:
    comision = str(uuid4())
    mod._alerts_summary_cache_set((_TENANT, comision, ""), _resumen(comision))

    with TestClient(app) as client:
        r = client.get(
            f"/api/v1/analytics/cohort/{comision}/alerts-summary",
            headers={"X-Tenant-Id": _TENANT},
        )

    assert r.status_code == 401


def test_modo_dev_no_se_cachea(monkeypatch: pytest.MonkeyPatch) -> None:
    mod._alerts_summary_cache.clear()
    with TestClient(app) as client:
        r = client.get(f"/api/v1/analytics/cohort/{uuid4()}/alerts-summary", headers=_headers())
    assert r.status_code == 200
    assert mod._alerts_summary_cache == {}


def test_ttl_de_los_caches_de_la_portada_es_10_minutos() -> None:
    """Con 60 s la visita real a la portada caía casi siempre en frío (3-5 s).

    Si alguien lo baja, que sea a propósito: este test lo hace visible.
    """
    assert mod._ALERTS_SUMMARY_CACHE_TTL_SEC == 600.0
    assert mod._PROGRESSION_CACHE_TTL_SEC == 600.0
