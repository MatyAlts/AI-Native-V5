# academic-service

CRUD autoritativo del dominio académico: jerarquía institucional, períodos, comisiones, inscripciones, equipo docente, campus (bienvenida, unidades, declaraciones, plantillas), trabajos prácticos, plantillas de TP y banco de ejercicios. Incluye la generación con IA de TPs y ejercicios, el bulk-import y los instrumentos de investigación. Autoriza con Casbin.

**Puerto**: 8002 · **Base**: `academic_main` (RLS por tenant)

## Correr en local

Desde la raíz del repo (los servicios leen `.env` relativo al CWD):

```bash
ENVIRONMENT=development uv run uvicorn academic_service.main:app --host 127.0.0.1 --port 8002 --reload
curl http://127.0.0.1:8002/health/live
```

Migraciones (con un usuario dueño de las tablas):

```bash
ACADEMIC_DB_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/academic_main \
  uv run alembic -c apps/academic-service/alembic.ini upgrade head
make seed-casbin   # después, reiniciar el servicio
```

## Tests

```bash
uv run pytest apps/academic-service/tests/unit -v
uv run pytest apps/academic-service/tests/integration -v
```

## Documentación

Ver [docs/servicios/academic-service.md](../../docs/servicios/academic-service.md).
