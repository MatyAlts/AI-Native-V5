# governance-service

Sirve los prompts versionados de la plataforma (tutor, corrección, devolución, generadores) desde el repositorio de prompts en disco, con su SHA-256. Si una versión declara un hash en su `manifest.yaml` y el contenido no coincide, no la sirve. Es interno: no está en el `ROUTE_MAP` del api-gateway.

- **Puerto**: 8010
- **Base**: ninguna (lee `PROMPTS_REPO_PATH`, en el repo `ai-native-prompts/`)
- **Documentación completa**: [docs/servicios/governance-service.md](../../docs/servicios/governance-service.md)

## Correrlo

Desde la raíz del repo:

```bash
ENVIRONMENT=development PROMPTS_REPO_PATH="$(pwd)/ai-native-prompts" \
  uv run uvicorn governance_service.main:app --port 8010 --reload
curl http://127.0.0.1:8010/health/ready
```

Sin `PROMPTS_REPO_PATH` el default es `/var/lib/platform/prompts` y el tutor-service no puede abrir episodios (404 al pedir el prompt).

## Tests

```bash
uv run pytest apps/governance-service/tests -v
```
