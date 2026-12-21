# api-gateway

Entrada única de la plataforma: valida el token del usuario (Clerk o Keycloak), reescribe los headers de identidad `X-User-Id` / `X-Tenant-Id` / `X-User-Roles`, aplica rate limit y reenvía cada request al servicio interno según el `ROUTE_MAP`.

**Puerto**: 8000 · **Base de datos**: ninguna · **Redis**: DB 4 (rate limit)

## Correr en local

Desde la raíz del repo (los servicios leen `.env` relativo al CWD):

```bash
# Sin proveedor de identidad configurado, prender el modo dev a mano
DEV_TRUST_HEADERS=true uv run uvicorn api_gateway.main:app --host 127.0.0.1 --port 8000 --reload

curl http://127.0.0.1:8000/health/live
```

`DEV_TRUST_HEADERS=true` acepta los headers `X-*` sin token. Nunca en producción.

## Tests

```bash
uv run pytest apps/api-gateway/tests -v
```

## Agregar un endpoint público

Un prefijo que no está en `ROUTE_MAP` (`src/api_gateway/routes/proxy.py`) es inalcanzable desde los frontends. Agregalo ahí apuntando al `*_SERVICE_URL` correspondiente.

## Documentación

Ver [docs/servicios/api-gateway.md](../../docs/servicios/api-gateway.md).
