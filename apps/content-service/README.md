# content-service

Ingesta de material de cátedra (PDF, Markdown, ZIP de código, texto) y retrieval RAG con pgvector para el tutor. El corpus se aísla por materia y cada retrieval devuelve el `chunks_used_hash` que el tutor registra en el CTR.

- **Puerto**: 8009
- **Base**: `content_db` (tablas `materiales` y `chunks`, RLS por tenant)
- **Documentación completa**: [docs/servicios/content-service.md](../../docs/servicios/content-service.md)

## Correrlo

Desde la raíz del repo (el `.env` se busca relativo al directorio actual):

```bash
ENVIRONMENT=development EMBEDDER=mock RERANKER=identity STORAGE=mock \
  uv run uvicorn content_service.main:app --port 8009 --reload
curl http://127.0.0.1:8009/health/ready
```

`EMBEDDER`, `RERANKER` y `STORAGE` se leen del entorno del proceso, no del `.env`. En `production`/`staging` el servicio se niega a usar el embedder mock: hay que usar `EMBEDDER=gemini` (con `GEMINI_API_KEY`) o `EMBEDDER=local`.

Migraciones:

```bash
uv run alembic -c apps/content-service/alembic.ini upgrade head
```

## Tests

```bash
uv run pytest apps/content-service/tests -v
make eval-retrieval
```
