# Plataforma AI-Native con Trazabilidad Cognitiva N4

Monorepo de la plataforma que sostiene la tesis doctoral de **Alberto Alejandro Cortez**
(UTN): _"Modelo AI-Native con Trazabilidad Cognitiva N4 para la Formación en Programación
Universitaria"_.

La plataforma corre el piloto en la UTN: un campus donde el alumno resuelve ejercicios de
programación (Python, PSeInt y Java) con un **tutor socrático** que no le da la solución, y
donde cada interacción queda registrada en una **cadena criptográfica append-only (CTR)**.
Sobre esa traza, un clasificador estima el nivel de apropiación (N1–N4) y el docente ve la
evolución de su comisión.

No es un producto comercial. Muchas decisiones existen por aceptabilidad académica y ética:
auditabilidad, reproducibilidad bit a bit y privacidad. Las verdades operativas y las
constantes que no deben cambiarse están en [`CLAUDE.md`](CLAUDE.md).

## En números

| | |
|---|---|
| Servicios Python (FastAPI) | 13, más 8 workers del CTR |
| Frontends (React 19 + Vite) | 4: alumno, docente, admin y landing |
| Paquetes compartidos | 8 (`packages/`) |
| ADRs | 65 ([`docs/adr/`](docs/adr/)) |
| Prompt vigente del tutor | `v1.13.0` (`apps/tutor-service/src/tutor_service/config.py`) |

## Arquitectura

La plataforma está partida en dos planos desacoplados por un bus de Redis Streams. Todo
el tráfico externo entra por el `api-gateway`, que autentica y firma los headers de
identidad que leen los servicios internos.

```mermaid
flowchart TB
  subgraph Frontends
    WS[web-student :5175]
    WT[web-teacher :5174]
    WA[web-admin :5173]
    WL[web-landing :5172]
  end
  WS & WT & WA --> GW[api-gateway :8000<br/>auth + ROUTE_MAP]

  subgraph Academico[Plano académico-operacional]
    AC[academic-service :8002]
    EV[evaluation-service :8004]
    AN[analytics-service :8005]
  end

  subgraph Pedagogico[Plano pedagógico-evaluativo]
    TU[tutor-service :8006]
    CTR[ctr-service :8007<br/>+ 8 workers]
    CL[classifier-service :8008]
    CO[content-service :8009]
    GO[governance-service :8010]
  end

  subgraph Transversales
    AI[ai-gateway :8011]
    EX[execution-service :8013]
    RU[execution-runner :8015]
    IA[integrity-attestation :8012]
  end

  GW --> AC & EV & AN & TU & CTR & CL & CO & AI & EX
  TU --> GO & CO & AI
  TU -- eventos --> R[(Redis Streams<br/>ctr.p0..p7)]
  R --> CTR
  CTR -- attestation.requests --> IA
  CL --> CTR
  EV --> EX
  EX --> RU
  RU --> D[[contenedores Docker<br/>sin red ni privilegios]]
  CO --> AI
```

- **Plano académico-operacional:** universidades, comisiones, trabajos prácticos, entregas,
  calificaciones y dashboards.
- **Plano pedagógico-evaluativo:** el núcleo de la tesis. Tutor socrático por SSE, CTR con
  cadena SHA-256, clasificador N4, RAG sobre pgvector y prompts versionados.
- **Transversales:** `ai-gateway` (todo LLM y embedding pasa por acá), `execution-service`
  con su `execution-runner` (ejecución de código en contenedores efímeros) e
  `integrity-attestation-service` (firma Ed25519 externa de cada episodio cerrado, en
  infraestructura institucional separada).

Cuatro bases lógicas de Postgres separadas (`academic_main`, `ctr_store`, `classifier_db`,
`content_db`), con multi-tenancy por Row-Level Security. La documentación de cada servicio
está en [`docs/servicios/`](docs/servicios/README.md); el despliegue, en
[`docs/MAPA-DEPLOY.md`](docs/MAPA-DEPLOY.md).

## Empezar

La guía completa para levantar el entorno local está en [`docs/onboarding.md`](docs/onboarding.md).
El camino corto:

```bash
make init          # primera vez: infra Docker + dependencias + migraciones + Casbin
bash scripts/dev-start-all.sh   # 13 servicios Python + 8 workers del CTR
make dev           # frontends Vite
```

`make dev` levanta solo los frontends. Los servicios Python se arrancan con
`scripts/dev-start-all.sh` (logs en `.dev-logs/`) y se apagan con
`scripts/dev-stop-all.sh`.

Requisitos: Python 3.12, `uv`, Node 20, `pnpm`, Docker con Compose v2 y `make`. Sin API
keys: los defaults de desarrollo (`LLM_PROVIDER=mock`, `EMBEDDER=mock`, `STORAGE=mock`)
alcanzan para correr la suite de tests.

## Tests

```bash
make test          # Python + frontends
make test-fast     # solo Python
make test-smoke    # smoke E2E contra el stack levantado
make test-rls      # aislamiento multi-tenant (requiere CTR_STORE_URL_FOR_RLS_TESTS)
make check-rls     # toda tabla con tenant_id tiene policy RLS
```

Detalle de la suite smoke en [`tests/e2e/smoke/README.md`](tests/e2e/smoke/README.md).

## Estructura del repo

```
apps/              13 servicios Python + 4 frontends
packages/          contracts, observability, platform-ops, ctr-client,
                   auth-client, ui, pseint, test-utils
ai-native-prompts/ prompts versionados que sirve governance-service
infrastructure/    docker-compose, Dockerfile y nginx de frontends, Grafana, Helm
ops/k8s/           manifests de referencia (CronJob de backup, canary)
scripts/           arranque local, seeds, migraciones, backups, análisis del piloto
tests/e2e/         smoke tests contra el stack real
design-system/     tokens y componentes de referencia
openspec/          changes y specs del flujo OpenSpec
docs/
  adr/             decisiones de arquitectura
  servicios/       un documento por servicio y frontend
  specs/           historias de usuario (HU) y reglas de negocio (RN)
  pilot/           operación del piloto UTN: runbook, checklist, kappa, auditoría
  research/        instrumentos de investigación del piloto
  EASYPANEL-DEPLOY.md, MAPA-DEPLOY.md, onboarding.md, CAPABILITIES.md,
  limitaciones-declaradas.md, SESSION-LOG.md
```

## Documentación por rol

- **Desarrollo:** [`docs/onboarding.md`](docs/onboarding.md), [`CONTRIBUTING.md`](CONTRIBUTING.md),
  [`docs/servicios/`](docs/servicios/README.md), [`docs/adr/`](docs/adr/) y
  [`CLAUDE.md`](CLAUDE.md).
- **Operación y despliegue:** [`docs/EASYPANEL-DEPLOY.md`](docs/EASYPANEL-DEPLOY.md) y
  [`docs/MAPA-DEPLOY.md`](docs/MAPA-DEPLOY.md).
- **Docentes del piloto:** [`docs/pilot/README.md`](docs/pilot/README.md) y, ante un
  incidente, [`docs/pilot/runbook.md`](docs/pilot/runbook.md).
- **Investigación:** [`docs/pilot/kappa-workflow.md`](docs/pilot/kappa-workflow.md),
  [`docs/pilot/auditabilidad-externa.md`](docs/pilot/auditabilidad-externa.md),
  [`docs/limitaciones-declaradas.md`](docs/limitaciones-declaradas.md) y los
  instrumentos de [`docs/research/`](docs/research/).
- **Producto y UI:** [`PRODUCT.md`](PRODUCT.md) y [`DESIGN.md`](DESIGN.md).

## Propiedades que el código preserva

Verificadas por tests. Antes de tocar estas áreas, leer el ADR correspondiente y
[`CLAUDE.md`](CLAUDE.md):

- **CTR append-only** (ADR-010): nunca `UPDATE` ni `DELETE` de eventos.
- **RLS multi-tenant** (ADR-001): toda tabla con `tenant_id` tiene policy activa.
- **El `api-gateway` es la única fuente de identidad**: los servicios internos confían en
  los headers `X-Tenant-Id`, `X-User-Id` y `X-User-Roles` que inyecta.
- **Hashes deterministas**: `self_hash`, `chain_hash` y `classifier_config_hash` tienen
  fórmulas canónicas fijas; cambiarlas rompe la reproducibilidad.
- **Las 3 coherencias se mantienen separadas** en 5 métricas; nunca se colapsan en un score.
- **Export académico**: `salt` de 16 caracteres o más, sin prompts por default.
- **Federación LDAP de solo lectura**.

## Licencia

Ver [`LICENSE`](LICENSE). Dudas sobre el código: issues del repositorio.
