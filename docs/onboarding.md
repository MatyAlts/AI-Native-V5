# Onboarding

Guía para entender qué hace la plataforma y levantarla en tu máquina. Para el panorama
general, ver el [`README`](../README.md); para las reglas que no se tocan,
[`CLAUDE.md`](../CLAUDE.md).

## 1. Qué hace la plataforma

Es el campus del piloto de la tesis. El docente arma su comisión (bienvenida, unidades,
trabajos prácticos y ejercicios); el alumno resuelve los ejercicios en un editor del
navegador (Python con Pyodide, PSeInt con un intérprete propio, Java ejecutado en el
servidor) y puede consultar a un **tutor socrático** que lo guía con preguntas en lugar
de darle la solución.

Todo lo que pasa en un episodio (leer la consigna, editar, ejecutar, probar, preguntarle al
tutor, cerrar) queda como evento en el **CTR**, una cadena SHA-256 append-only por episodio.
Al cerrar, el `classifier-service` calcula las 3 coherencias (en 5 métricas) y un nivel de
apropiación, y el docente ve la evolución de cada alumno y de la cohorte.

Flujo típico:

1. El docente crea unidades y TPs en su comisión, y vincula ejercicios del banco
   (manuales, cargados desde YAML o generados con IA).
2. El alumno entra a su materia, abre una unidad, declara que está listo para el TP y
   resuelve los ejercicios en orden.
3. Cada ejercicio abre un episodio; al cerrarlo se clasifica.
4. El docente corrige las entregas (con o sin la corrección asistida por IA) y revisa
   progresión, alertas y la cola de revisión humana.

## 2. Requisitos

| Herramienta | Versión |
|---|---|
| Python | 3.12 |
| `uv` | reciente |
| Node.js | 20 |
| `pnpm` | 9 o superior (`corepack enable`) |
| Docker + Compose v2 | Docker Desktop alcanza |
| `make` | en Windows: `winget install ezwinports.make` y reiniciar Git Bash |

`make check-tools` verifica que estén todas. En Windows, usar Git Bash o WSL: el `Makefile`
asume bash.

## 3. Primera vez

```bash
cp .env.example .env        # completar lo necesario; ver abajo
make init
```

`make init` corre, en orden:

1. `make dev-bootstrap`: levanta la infraestructura de
   [`infrastructure/docker-compose.dev.yml`](../infrastructure/docker-compose.dev.yml)
   (Postgres con pgvector, Redis, MinIO, Keycloak, Prometheus, Grafana, Loki, Jaeger y el
   colector OpenTelemetry).
2. `make install`: `uv sync --all-packages` y `pnpm install` (la primera vez tarda unos
   minutos).
3. `make migrate`: migraciones de las 4 bases (`scripts/migrate-all.sh`).
4. `make setup-dev-perms` y `make setup-rls-user`: permisos de los usuarios de servicio y el
   usuario no-superuser para los tests de RLS.
5. `make seed-casbin`: la matriz de permisos.

En `.env`:

- Con los defaults (`LLM_PROVIDER=mock`, `EMBEDDER=mock`, `RERANKER=identity`,
  `STORAGE=mock`) todo corre sin API keys; el tutor responde mensajes de prueba.
- Para un tutor real, configurá `LLM_PROVIDER` y la API key oficial del proveedor (ver
  `apps/ai-gateway/src/ai_gateway/config.py`).
- `BYOK_MASTER_KEY` se genera con `openssl rand -base64 32`.
- `PROMPTS_REPO_PATH` apunta a `ai-native-prompts/` (el governance-service sirve los
  prompts desde ahí; sin eso, abrir un episodio da 500).
- `DEV_TRUST_HEADERS=true` para entrar sin login en local (ver sección 5). Nunca en
  producción.

Datos de prueba (idempotentes):

```bash
uv run python scripts/seed-3-comisiones.py       # comisiones, docentes, alumnos y episodios
uv run python scripts/seed-ejercicios-piloto.py  # ejercicios del banco desde scripts/data/ejercicios-piloto.yaml
```

`seed-3-comisiones.py` pisa lo que haya dejado `seed-demo-data.py`. El UUID del alumno que
usa el proxy del `web-student` (`vite.config.ts`) tiene que existir en el seed activo; CI lo
controla con `scripts/check-vite-seed-sync.py`.

## 4. Día a día

```bash
make dev-bootstrap                 # si la infra Docker está apagada
bash scripts/dev-start-all.sh      # 13 servicios HTTP + 8 workers del CTR
make dev                           # frontends Vite
```

`dev-start-all.sh` arranca cada servicio desde la raíz del repo (así `pydantic_settings`
encuentra el `.env`), deja logs en `.dev-logs/` y los PIDs en `.dev-logs/pids.txt`. Para
apagar: `bash scripts/dev-stop-all.sh`.

Para arrancar un servicio suelto, siempre desde la raíz:

```bash
ENVIRONMENT=development uv run uvicorn tutor_service.main:app --host 127.0.0.1 --port 8006 --reload
```

`make check-health` consulta el `/health` de todos. `make status` muestra containers y
health checks.

### Puertos

| Puerto | Servicio |
|---|---|
| 8000 | api-gateway (única entrada de los frontends) |
| 8002 | academic-service |
| 8004 | evaluation-service |
| 8005 | analytics-service |
| 8006 | tutor-service |
| 8007 | ctr-service (+ 8 workers sin puerto) |
| 8008 | classifier-service |
| 8009 | content-service |
| 8010 | governance-service |
| 8011 | ai-gateway |
| 8012 | integrity-attestation-service (opcional en local) |
| 8013 | execution-service |
| 8015 | execution-runner (el único con acceso al socket de Docker) |
| 5172 / 5173 / 5174 / 5175 | web-landing / web-admin / web-teacher / web-student |
| 5432 / 6379 | Postgres / Redis |
| 9000 / 9001 | MinIO (API / consola) |
| 3000 / 9090 / 16686 / 8180 | Grafana / Prometheus / Jaeger / Keycloak |

Si un puerto de Vite está ocupado, Vite toma el siguiente libre: mirar el log de `make dev`.

El flujo mínimo (un alumno abre un ejercicio y chatea con el tutor) necesita api-gateway,
academic, evaluation, tutor, ctr (con sus workers), governance, content y ai-gateway.
`integrity-attestation-service` vive en infraestructura institucional; en local los pedidos
de firma se acumulan en el stream de Redis y no bloquean nada (exportar
`SMOKE_SKIP_ATTESTATION_CHECK=1` para la suite smoke).

## 5. Autenticación en desarrollo

En producción los frontends autentican con **Clerk** y el api-gateway valida el token. En
local, si el frontend no tiene `VITE_CLERK_PUBLISHABLE_KEY`, entra en modo sin Clerk: el
proxy de Vite (`apps/web-*/vite.config.ts`) inyecta `X-User-Id`, `X-Tenant-Id`,
`X-User-Email` y `X-User-Roles`, y el api-gateway los acepta solo si arrancó con
`DEV_TRUST_HEADERS=true` (por default es `false`; sin el flag todo request sin token da
401). El flag solo se acepta con `ENVIRONMENT=development`: sin esa variable el gateway
se trata como producción y no arranca.

| Frontend | Usuario que inyecta el proxy |
|---|---|
| web-admin | admin con roles `docente_admin,superadmin` |
| web-teacher | docente del seed (`11111111-1111-1111-1111-111111111111`) |
| web-student | alumno 1 de la comisión A de `seed-3-comisiones.py` (`b1b1b1b1-0001-0001-0001-000000000001`) |

Para entrar como otro usuario, cambiar el UUID en el `vite.config.ts` correspondiente.

Multi-tenancy: **1 universidad = 1 tenant**, aislado por RLS. El admin tiene un selector de
universidad que cambia el tenant activo.

## 6. Tests

```bash
make test            # Python + frontends
make test-fast       # solo Python
make test-sin-stack  # smoke que no necesita el stack levantado
make test-smoke      # smoke E2E contra el stack levantado
make test-rls        # requiere CTR_STORE_URL_FOR_RLS_TESTS
make lint && make typecheck
```

Un test puntual:

```bash
uv run pytest apps/tutor-service/tests/unit/test_tutor_core.py -v
cd apps/web-student && pnpm test -- src/components/Foo.test.tsx
```

## 7. Cargar contenido

Ejercicios del banco (tabla `ejercicios`, aislada por tenant), por tres caminos:

| Camino | Cuándo |
|---|---|
| Editar `scripts/data/ejercicios-piloto.yaml` y correr `scripts/seed-ejercicios-piloto.py` | Fuente formal versionada en git |
| Web-teacher, banco de ejercicios, crear manual | Un ejercicio puntual |
| Web-teacher, crear con IA | Exploración; queda marcado `created_via_ai` |

Los ejercicios se vinculan a un TP desde el web-teacher (tabla `tp_ejercicios`); el alumno
los resuelve en orden. Los materiales para el RAG se suben por el content-service
(`scripts/upload-utn-materiales.sh` exige `DOCS_DIR` con la carpeta de PDF/DOCX/MD).

`scripts/reset-to-seed.sh` vuelve al estado de los seeds sin re-migrar: borra TPs, unidades,
episodios, clasificaciones y ejercicios generados por IA, y conserva comisiones, usuarios,
ejercicios canónicos, Casbin y claves BYOK.

## 8. Problemas frecuentes

| Síntoma | Causa | Qué hacer |
|---|---|---|
| Todo da 401 desde los frontends | api-gateway sin `DEV_TRUST_HEADERS=true` y sin Clerk | Exportar el flag y reiniciar el gateway |
| Abrir un episodio da 500 (`404 ... /prompts/tutor/...`) | Falta `PROMPTS_REPO_PATH` | Apuntarlo a `ai-native-prompts/` |
| `POST /episodes` da 201 y el `GET` siguiente 404 | No hay workers del CTR drenando el stream | `pgrep -af partition_worker` debe mostrar 8 procesos |
| `make migrate` falla con permission denied | El `alembic/env.py` del academic-service usa `academic_user` | Correr con `ACADEMIC_DB_URL` apuntando al usuario `postgres` |
| Un servicio cae a modo stub o ignora una variable del `.env` | La variable no está declarada en su `Settings` | Declararla o exportarla en el shell |
| Modales sin `max-width` | Falta el `@source` de `packages/ui` en `src/index.css` | Ver el gotcha de Tailwind v4 en `CLAUDE.md` |
| Cambios en `packages/` no se ven con `--reload` | uvicorn no observa `packages/` | Reiniciar el servicio |
| Algo responde raro en un puerto (Windows) | Container de otro proyecto en `0.0.0.0` | Usar `127.0.0.1` en URLs entre servicios |
| pytest se comporta raro tras cambiar imports | Caché vieja | `find apps packages -type d -name __pycache__ -exec rm -rf {} +` |

Más detalle en la sección "Gotchas de entorno" de [`CLAUDE.md`](../CLAUDE.md).

## 9. Para seguir

- [`docs/servicios/`](servicios/README.md): un documento por servicio y frontend.
- [`docs/adr/`](adr/): decisiones de arquitectura.
- [`docs/specs/`](specs/): historias de usuario (HU) y reglas de negocio (RN).
- [`docs/EASYPANEL-DEPLOY.md`](EASYPANEL-DEPLOY.md): despliegue.
- [`CONTRIBUTING.md`](../CONTRIBUTING.md): cómo abrir un PR.
