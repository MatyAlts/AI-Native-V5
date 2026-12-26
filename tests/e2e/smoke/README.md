# Smoke de API — `tests/e2e/smoke/`

Suite pytest que pega al api-gateway y a los servicios reales, con Postgres y
Redis reales y el stack ya levantado. Existe para la clase de bugs que los
tests unitarios no ven porque mockean la base (el caso que la motivó: el CRUD
de BYOK roto en runtime por un `SET LOCAL` con parámetro enlazado, con toda la
suite unitaria en verde).

No es la suite Playwright de [`../journeys/`](../README.md): esta no usa
navegador.

## Conteo

63 tests, contados como los cuenta `scripts/check-claude-md.py` (que corre en
CI): líneas que empiezan con `def test_`, sin indentar, en los `test_*.py` de
esta carpeta. Un test parametrizado cuenta una vez.

| Archivo | Tests | Qué cubre |
|---|---:|---|
| `test_route_map_integrity.py` | 3 | Que cada destino del `ROUTE_MAP` del api-gateway exista y responda. |
| `test_smoke_health.py` | 2 | `/health` de 11 servicios en `ready` o `degraded` (un test parametrizado, incluye el `:8012`) y el proxy del gateway a academic. |
| `test_smoke_pedagogico.py` | 3 | Abrir un episodio y abandonarlo (idempotente). |
| `test_smoke_byok.py` | 4 | CRUD de claves BYOK por el gateway y el 403 para no administradores. |
| `test_smoke_analytics.py` | 5 | κ, encabezados obligatorios, CII longitudinal, umbral de privacidad de cuartiles y alertas. |
| `test_smoke_audit.py` | 3 | Alias `/api/v1/audit/*` del CTR (ADR-031) contra el endpoint original. |
| `test_smoke_chain_e2e.py` | 1 | Recalcula la cadena SHA-256 de un episodio sembrado y la compara bit a bit. |
| `test_smoke_governance.py` | 4 | Prompts del governance y `complete` del ai-gateway con el proveedor mock. |
| `test_smoke_entregas.py` | 6 | Ciclo de entregas y calificaciones del evaluation-service. |
| `test_smoke_review_queue.py` | 1 | Revisión humana: el episodio deriva a la cola, un docente lo revisa y sale con historial. |
| `test_smoke_estudio_codificacion.py` | 6 | Ciclo mínimo del estudio de codificación ciega (ADR-063). |
| `test_smoke_java_language.py` | 9 | Autoría de un TP en Java. |
| `test_smoke_java_authoring.py` | 5 | El lenguaje del ejercicio llega hasta la vista del alumno. |
| `test_smoke_java_execution.py` | 6 | Ejecución de Java por el execution-service y el runner, con el camino de fallo. |
| `test_smoke_language_provenance.py` | 3 | Lenguaje registrado en el episodio. |
| `test_smoke_longitudinal.py` | 2 | CII longitudinal de punta a punta con el seed. |
| `test_smoke_activeia_doble.py` | 0 | 20 tests dentro de clases, marcados `sin_stack`: la corrección con Active-IA contra un doble HTTP en proceso. No los cuenta el script ni los corre `make test-smoke`. |

Los tests con stack llevan `@pytest.mark.smoke`; los del doble, `sin_stack`.

## Cómo correrlo

Con el stack levantado:

```bash
make dev-bootstrap
make migrate
uv run python scripts/seed-3-comisiones.py
LLM_PROVIDER=mock EMBEDDER=mock STORAGE=mock bash scripts/dev-start-all.sh
make test-smoke
```

Otros targets:

```bash
make test-smoke-local   # corre scripts/seed-smoke.py y saltea el chequeo del :8012
make test-sin-stack     # solo los sin_stack; no necesita stack
```

Variables:

| Variable | Default | Para qué |
|---|---|---|
| `SMOKE_API_BASE_URL` | `http://127.0.0.1:8000` | api-gateway. |
| `SMOKE_PG_DSN` | `postgresql://postgres:postgres@127.0.0.1:5432` | Lecturas directas a las bases. |
| `SMOKE_LOGS_DIR` | `.dev-logs` | Logs que se adjuntan a los fallos. |
| `SMOKE_SKIP_ATTESTATION_CHECK` | vacío | Con `1`, `true` o `yes`, el chequeo de health no exige el `integrity-attestation-service`. |

Los tests de Java necesitan el runner en `:8015`, Docker y la imagen de Java
disponible; `EXECUTION_ENABLED=true` en el execution-service.

## Autenticación

La suite manda headers `X-User-Id`, `X-Tenant-Id`, `X-User-Email` y
`X-User-Roles` (plural) sin token, igual que los `vite.config.ts` de los
frontends en desarrollo. Eso funciona solo con el api-gateway arrancado con
`DEV_TRUST_HEADERS=true`, que **no** es el default: sin él, todo da 401
`Autenticación requerida`. Nunca va prendido en producción: fuera de
desarrollo el gateway no arranca con el flag, por eso el comando declara
`ENVIRONMENT=development`.

```bash
ENVIRONMENT=development DEV_TRUST_HEADERS=true uv run uvicorn api_gateway.main:app --host 127.0.0.1 --port 8000
```

## En CI

- `.github/workflows/e2e-smoke.yml` (PR y push a `main`): crea las bases,
  migra, carga Casbin y `seed-3-comisiones`, levanta el stack con
  `dev-start-all.sh` (`DEV_TRUST_HEADERS=true`, `EXECUTION_ENABLED=true`,
  proveedores mock) y corre `make test-smoke`.
- `.github/workflows/ci.yml` corre `pytest tests/e2e/smoke/ -m sin_stack`.

## Agregar un test

1. Ponerlo en el archivo del flujo que corresponde y marcarlo
   `@pytest.mark.smoke`.
2. Usar las fixtures de `conftest.py`: `client`, `auth_headers`, `tenant_id`,
   `comision_id`, `student_id`, `tarea_practica_id`, `seeded_episode_id`,
   `unique_uuid`, `unique_suffix`. Helpers sin fixture en `_helpers.py`:
   `fetch_pg` (lectura directa) y `tail_log` (últimas líneas del log de un
   servicio).
3. Rápido (menos de 5 s) y con un mensaje de falla accionable.
4. Nada de mocks: si hace falta uno, no es un smoke.
5. No modificar la base por fuera de la API. Lo que se crea, se limpia por el
   endpoint correspondiente.
6. Después de agregar tests, actualizar el número en `CLAUDE.md` (lo controla
   `scripts/check-claude-md.py` en CI) y en la tabla de este archivo (eso no lo
   controla nadie).

## Limitaciones

- No espera a que los workers persistan los eventos después de abrir un
  episodio: valida las respuestas HTTP.
- No verifica firmas Ed25519 de attestation.
- Con `LLM_PROVIDER=mock` no prueba el proveedor real.
