# execution-service

Ejecución server-side de código de alumnos en contenedores Docker efímeros y sin privilegios (ADR-060). Lee el ejercicio con sus casos ocultos, aplica cuotas, manda el código al runner y registra `tests_ejecutados` en el CTR vía el tutor-service. Java siempre; Python y PSeInt solo para la corrección con IA.

El paquete trae dos procesos:

| Proceso | Puerto | Entrada | Imagen |
|---|---|---|---|
| execution-service | 8013 | `execution_service.main:app` | `Dockerfile` |
| execution-runner | 8015 | `execution_service.runner_main:app` | `Dockerfile.runner` (único con el socket de Docker) |

## Correr en local

Necesita Docker. Desde la raíz del repo:

```bash
uv run uvicorn execution_service.runner_main:app --host 127.0.0.1 --port 8015
EXECUTION_ENABLED=true uv run uvicorn execution_service.main:app --host 127.0.0.1 --port 8013 --reload
curl http://127.0.0.1:8015/health/live
```

`EXECUTION_ENABLED` viene en `false`. Fuera de `ENVIRONMENT=development` el runner no arranca sin `RUNNER_TOKEN` e imágenes por digest.

## Tests

```bash
uv run pytest apps/execution-service/tests/unit -v
uv run pytest apps/execution-service/tests/integration -v   # Docker real
```

## Documentación

Ver [docs/servicios/execution-service.md](../../docs/servicios/execution-service.md).
