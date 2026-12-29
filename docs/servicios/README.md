# docs/servicios/

Un documento por servicio backend y por frontend del monorepo. Cada uno describe qué hace el componente, cómo se corre, qué expone o consume y sus particularidades, verificado contra el código.

Para el panorama general (stack, comandos, puesta en marcha) empezar por el [`README.md`](../../README.md) raíz; para invariantes y gotchas, por [`CLAUDE.md`](../../CLAUDE.md). Las decisiones de arquitectura están en [`docs/adr/`](../adr/).

## Servicios backend

Puertos de desarrollo tomados de `service_port` en `apps/<servicio>/src/<paquete>/config.py`. En desarrollo cada servicio se arranca desde la raíz del repo con `ENVIRONMENT=development uv run uvicorn <paquete>.main:app --port <puerto> --reload`.

| Servicio | Puerto | Plano | Qué hace |
|---|---|---|---|
| [api-gateway](./api-gateway.md) | 8000 | Transversal | Única entrada externa: valida el token, inyecta `X-Tenant-Id`, `X-User-Id` y `X-User-Roles`, aplica rate limit y proxea por prefijo según el `ROUTE_MAP`. |
| [academic-service](./academic-service.md) | 8002 | Académico-operacional | Jerarquía académica, comisiones, inscripciones, unidades, campus, ejercicios, trabajos prácticos y sus plantillas, importación masiva, instrumentos y políticas Casbin. |
| [evaluation-service](./evaluation-service.md) | 8004 | Académico-operacional | Entregas, calificaciones, corrección asistida por IA y errores de la plataforma que reportan los alumnos. Comparte la base `academic_main`. |
| [analytics-service](./analytics-service.md) | 8005 | Académico-operacional | Analítica del piloto: progresión, κ, alertas, cuartiles, drill-downs por alumno y episodio, export académico anonimizado. Lee de varias bases en modo lectura. |
| [tutor-service](./tutor-service.md) | 8006 | Pedagógico-evaluativo | Tutor socrático: abre y cierra episodios, responde por SSE, aplica guardrails y emite los eventos del CTR. |
| [ctr-service](./ctr-service.md) | 8007 | Pedagógico-evaluativo | Cuaderno de trabajo: cadena SHA-256 append-only de eventos por episodio, workers por partición y alias públicos de auditoría. |
| [classifier-service](./classifier-service.md) | 8008 | Pedagógico-evaluativo | Clasificación N4 de episodios cerrados (coherencias, árbol, juez semántico), cola de revisión humana y estudio de codificación ciega. |
| [content-service](./content-service.md) | 8009 | Pedagógico-evaluativo | Materiales de cátedra y recuperación (RAG con pgvector) para el tutor. |
| [governance-service](./governance-service.md) | 8010 | Pedagógico-evaluativo | Prompts versionados del tutor, leídos desde el repositorio de prompts. Solo interno. |
| [ai-gateway](./ai-gateway.md) | 8011 | Transversal (IA) | Único punto de llamada a proveedores de LLM y embeddings: presupuesto por tenant, caché, fallback y claves BYOK. |
| [integrity-attestation-service](./integrity-attestation-service.md) | 8012 | Auditoría | Firma Ed25519 de los cierres de episodio y registro JSONL append-only ([ADR-021](../adr/021-external-integrity-attestation.md)). Solo interno. |
| [execution-service](./execution-service.md) | 8013 (runner en 8015) | Transversal (ejecución) | Ejecuta código de alumnos en contenedores Docker efímeros sin privilegios ([ADR-060](../adr/060-ejecucion-java-docker-directo-sin-judge0.md)). El `execution-runner` (mismo paquete, `Dockerfile.runner`) es el único con acceso al socket de Docker. |

Servicios retirados: `enrollment-service` ([ADR-030](../adr/030-deprecate-enrollment-service.md), su importación masiva pasó al academic-service) e `identity-service` ([ADR-041](../adr/041-deprecacion-identity-service.md), la autenticación pasó al api-gateway y Casbin). Ya no están en `apps/`.

## Frontends

Puertos tomados de los scripts `dev` de cada `package.json`. En producción los cuatro se sirven desde un mismo contenedor Nginx (`infrastructure/frontends.Dockerfile`, `infrastructure/nginx-frontends.conf`), que además proxea `/api/` al api-gateway.

| Frontend | Puerto | Ruta en producción | Qué hace |
|---|---|---|---|
| [web-landing](./web-landing.md) | 5172 | `/landing/` | Landing pública y comercial. Estática, sin login ni backend. |
| [web-admin](./web-admin.md) | 5173 | `/admin/` | Administración institucional: jerarquía académica, importación masiva, BYOK, auditoría CTR y gobernanza. |
| [web-teacher](./web-teacher.md) | 5174 | `/teacher/` | Panel del docente: campus, ejercicios, TPs, correcciones, seguimiento de alumnos e investigación. |
| [web-student](./web-student.md) | 5175 | `/` (catch-all) | App del alumno: campus, episodio con editor y tutor, entregas, notas y progreso. |

`make dev` (`turbo dev`) levanta los cuatro frontends; los servicios Python se arrancan aparte.

## Infraestructura de desarrollo

`infrastructure/docker-compose.dev.yml` levanta Postgres (5432), Redis (6379), MinIO (9000 y consola 9001), Keycloak (8180) y el stack de observabilidad (OTel Collector 4317/4318, Jaeger 16686, Prometheus 9090, Loki 3100, Grafana 3000).

## Dependencias en runtime

Quién llama a quién. Los frontends solo conocen al api-gateway; `governance-service` e `integrity-attestation-service` no están en el `ROUTE_MAP` y solo se alcanzan desde adentro.

```mermaid
flowchart TD
    landing[web-landing]
    admin[web-admin] --> gw
    teacher[web-teacher] --> gw
    student[web-student] --> gw
    gw[api-gateway :8000]

    gw --> academic[academic-service :8002]
    gw --> evaluation[evaluation-service :8004]
    gw --> analytics[analytics-service :8005]
    gw --> tutor[tutor-service :8006]
    gw --> ctr[ctr-service :8007<br/>solo /audit]
    gw --> classifier[classifier-service :8008]
    gw --> content[content-service :8009]
    gw --> aigw[ai-gateway :8011<br/>solo /byok]
    gw --> exec[execution-service :8013]

    tutor --> academic
    tutor --> content
    tutor --> governance[governance-service :8010]
    tutor --> aigw
    tutor --> evaluation
    tutor -- eventos CTR --> ctr

    classifier --> ctr
    classifier --> aigw
    evaluation --> exec
    evaluation --> aigw
    exec --> runner[execution-runner :8015]
    ctr -- stream attestation.requests --> attest[integrity-attestation-service :8012]
```

`analytics-service` no aparece llamando a otros servicios porque lee directamente las bases `academic_main`, `ctr_store` y `classifier_db`, con sesiones separadas y RLS por tenant.
