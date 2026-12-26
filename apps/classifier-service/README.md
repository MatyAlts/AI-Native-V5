# classifier-service

Clasifica episodios cerrados del CTR (`delegacion_pasiva`, `apropiacion_superficial`, `apropiacion_reflexiva`, `autonomo`, `sin_clasificar`) a partir de un subgrupo conductual y un juez LLM del eje fino, y guarda la clasificación en `classifier_db` como historial con bandera `is_current`. También aloja la cola de revisión humana, la codificación inter-jueces y el estudio de codificación ciega (ADR-063).

- **Puerto**: 8008
- **Base**: `classifier_db`
- **Depende de**: ctr-service (traza), ai-gateway (juez LLM), opcionalmente `academic_main` (acceso por comisión)

## Correr localmente

Desde el root del repo (el `.env` se busca relativo al directorio actual):

```bash
uv run alembic -c apps/classifier-service/alembic.ini upgrade head
ENVIRONMENT=development uv run uvicorn classifier_service.main:app --port 8008 --reload
curl http://127.0.0.1:8008/health/ready
```

En dev sin base académica: `ENFORCE_COMISION_ACCESS=false`. Para no llamar al ai-gateway: `EJE_FINO_LLM_ENABLED=false`. Para no arrancar el barrido de pendientes: `BARRIDO_HABILITADO=false`.

## Tests

```bash
uv run pytest apps/classifier-service/tests/unit -q
uv run pytest apps/classifier-service/tests/integration -q   # Postgres real (testcontainers)
```

El test que vigila el hash de configuración es `tests/unit/test_pipeline_reproducibility.py::test_classifier_config_hash_golden`.

## Documentación

- Servicio completo (endpoints, tablas, variables, invariantes, subgrupos, runbook del estudio): [`docs/servicios/classifier-service.md`](../../docs/servicios/classifier-service.md)
- Juez LLM del eje fino: [`docs/JUEZ-LLM-EJE-FINO.md`](./docs/JUEZ-LLM-EJE-FINO.md)
