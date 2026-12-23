# analytics-service

Agregados analíticos de solo lectura para los paneles y la investigación del piloto: progresión por cohorte, distribución N1–N4, CII longitudinal, cuartiles y alertas, eventos adversos y de integridad, Cohen κ, A/B testing de profiles del clasificador, export académico anonimizado y exports Caliper/xAPI.

**Puerto**: 8005 · **Bases (lectura)**: `ctr_store`, `classifier_db`, `academic_main`

## Correr en local

Desde la raíz del repo. Sin `CTR_STORE_URL` y `CLASSIFIER_DB_URL` corre en modo stub (respuestas vacías):

```bash
ENVIRONMENT=development uv run uvicorn analytics_service.main:app --host 127.0.0.1 --port 8005 --reload
curl http://127.0.0.1:8005/health/live
```

Los endpoints piden `X-Tenant-Id` y `X-User-Id`. Ejemplos de `kappa`, `progression`, `cohort/export` y `ab-test-profiles` en la documentación del servicio.

## Tests

```bash
uv run pytest apps/analytics-service/tests -v
```

## Documentación

Ver [docs/servicios/analytics-service.md](../../docs/servicios/analytics-service.md).
