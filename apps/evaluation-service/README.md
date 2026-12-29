# evaluation-service

Ciclo de las entregas de trabajos prácticos (crear, marcar ejercicios, entregar, calificar, devolver), corrección asistida por IA, propuesta de devolución, Excel de estado académico para Moodle y pedidos de ayuda por errores de la plataforma.

**Puerto**: 8004 · **Base**: `academic_main` (compartida, con `alembic_version_evaluation` propia)

## Correr en local

Desde la raíz del repo:

```bash
ENVIRONMENT=development uv run uvicorn evaluation_service.main:app --host 127.0.0.1 --port 8004 --reload
curl http://127.0.0.1:8004/health/live
```

Migraciones (los cambios a `entregas`/`calificaciones` van por este Alembic, no por el del academic-service):

```bash
ACADEMIC_DB_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/academic_main \
  uv run alembic -c apps/evaluation-service/alembic.ini upgrade head
```

## Tests

```bash
uv run pytest apps/evaluation-service/tests -v
```

## Documentación

Ver [docs/servicios/evaluation-service.md](../../docs/servicios/evaluation-service.md).
