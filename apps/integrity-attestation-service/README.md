# integrity-attestation-service

Registro externo auditable del CTR (ADR-021). Firma con Ed25519 el hash final de la cadena de cada episodio cerrado y lo agrega a `attestations-YYYY-MM-DD.jsonl`. Los pedidos llegan del ctr-service por el Redis Stream `attestation.requests`.

**Puerto**: 8012. No está expuesto por el api-gateway.

## Correrlo

Desde la raíz del repo:

```bash
ENVIRONMENT=development uv run uvicorn integrity_attestation_service.main:app --port 8012 --reload
ENVIRONMENT=development uv run python -m integrity_attestation_service.workers.attestation_consumer
curl http://127.0.0.1:8012/api/v1/attestations/pubkey
```

Por default usa las claves de desarrollo de `dev-keys/` (públicas, sin valor). Sin `ENVIRONMENT` se asume producción, y fuera de `development`/`test` el servicio no arranca con esas claves: hay que apuntar `ATTESTATION_PRIVATE_KEY_PATH` y `ATTESTATION_PUBLIC_KEY_PATH` a las institucionales.

## Tests

```bash
uv run pytest apps/integrity-attestation-service/tests -v
```

## Verificar un registro

```bash
uv run python scripts/verify-attestations.py \
  --jsonl-dir apps/integrity-attestation-service/attestations/ \
  --pubkey-pem apps/integrity-attestation-service/dev-keys/dev-public.pem \
  --modo-desarrollo
```

## Documentación

Formato del buffer canónico, configuración e invariantes: [docs/servicios/integrity-attestation-service.md](../../docs/servicios/integrity-attestation-service.md).
