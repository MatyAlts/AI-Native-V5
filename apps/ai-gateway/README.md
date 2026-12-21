# ai-gateway

Proxy único hacia los proveedores de LLM: resolver BYOK jerárquico, budget mensual por tenant y feature, caché de respuestas deterministas y reintentos ante errores transitorios. Ningún otro servicio llama a un proveedor directo.

**Puerto**: 8011 · **Redis**: DB 1 · **Base**: `academic_main` (solo tablas BYOK)

## Correr en local

Desde la raíz del repo:

```bash
# LLM_PROVIDER=mock (default) no necesita API keys
uv run uvicorn ai_gateway.main:app --host 127.0.0.1 --port 8011 --reload
curl http://127.0.0.1:8011/health/live
```

El proxy LLM (`/api/v1/complete`, `/api/v1/stream`, `/api/v1/budget`) es interno y pide los headers `X-Tenant-Id` y `X-Caller`. Solo `/api/v1/byok/*` se expone por el api-gateway.

## Tests

```bash
uv run pytest apps/ai-gateway/tests -v
```

## Documentación

Ver [docs/servicios/ai-gateway.md](../../docs/servicios/ai-gateway.md).
