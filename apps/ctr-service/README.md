# ctr-service

Persistencia del CTR: cadena criptográfica SHA-256 append-only por episodio. Recibe eventos por HTTP, los encola en Redis Streams (`ctr.p0`–`ctr.p7`) y un worker por partición los valida y guarda en `ctr_store`. Al cerrar un episodio pide la attestation externa (ADR-021).

**Puerto**: 8007

## Correrlo

Desde la raíz del repo:

```bash
ENVIRONMENT=development uv run uvicorn ctr_service.main:app --port 8007 --reload
# un worker por partición (0..7), cada uno en su terminal
ENVIRONMENT=development uv run python -m ctr_service.workers.partition_worker --partition 0
curl http://127.0.0.1:8007/health/ready
```

Sin workers los eventos quedan en Redis y el episodio no aparece en la base. En contenedor, `CTR_MODE=server` (default) levanta HTTP + los 8 workers supervisados; `CTR_MODE=http` solo HTTP; `CTR_MODE=worker` + `CTR_WORKER_PARTITION=N` un worker.

## Tests

```bash
uv run pytest apps/ctr-service/tests/unit -v
uv run pytest apps/ctr-service/tests/integration -v   # testcontainers
```

## Documentación

Endpoints, configuración, invariantes y gotchas: [docs/servicios/ctr-service.md](../../docs/servicios/ctr-service.md).
