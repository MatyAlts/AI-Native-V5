# Mapa del despliegue

Qué componentes corren, en qué puerto interno, de quién dependen y cuáles se
exponen. Armado leyendo el código (`config.py` de cada servicio, clientes HTTP,
`ROUTE_MAP` del api-gateway, Dockerfiles y `nginx-frontends.conf`). Cómo
desplegarlo: [`EASYPANEL-DEPLOY.md`](EASYPANEL-DEPLOY.md).

Versión saneada para un repo público: no incluye dominios, direcciones,
nombres de proyecto del panel ni datos del host.

## Diagrama

```mermaid
graph TD
    U[Navegador] -->|HTTPS| FE["frontends :80<br/>nginx + 4 SPA"]
    FE -->|"/api/"| GW["api-gateway :8000"]
    U -.->|"login"| CLERK[(Clerk)]
    GW -.->|JWKS| CLERK

    GW --> AC["academic-service :8002"]
    GW --> EV["evaluation-service :8004"]
    GW --> AN["analytics-service :8005"]
    GW --> TU["tutor-service :8006"]
    GW -->|"/api/v1/audit"| CTR["ctr-service :8007"]
    GW --> CL["classifier-service :8008"]
    GW --> CO["content-service :8009"]
    GW -->|"/api/v1/byok"| AI["ai-gateway :8011"]
    GW --> EX["execution-service :8013"]

    TU --> GO["governance-service :8010"]
    TU --> AI
    TU --> CO
    TU --> CTR
    TU --> AC
    TU --> EV
    AC --> GO
    AC --> AI
    AC --> CO
    AC --> CL
    EV --> CTR
    EV --> AI
    EV --> GO
    EV --> EX
    EV --> AC
    CL --> CTR
    CL --> AI
    EX --> RUN["execution-runner :8015"]
    EX --> AC
    EX --> TU
    RUN -->|"docker.sock"| DK[[Docker del host]]

    AI -.-> LLM[(Proveedor LLM)]
    CO -.->|embeddings| GEM[(API de Gemini)]
    EV -.->|"si ACTIVEIA_ENABLED"| AIA[(Active-IA)]

    CTR --> RD[(Redis)]
    W["ctr workers x8"] --> RD
    W --> PCTR[(ctr_store)]
    CTR --> PCTR
    CTR -->|lectura| PAC[(academic_main)]
    AC --> PAC
    EV --> PAC
    AI --> PAC
    AN --> PAC
    AN --> PCTR
    AN --> PCL[(classifier_db)]
    CL --> PCL
    CL -->|lectura| PAC
    CO --> PCO[(content_db)]
    CO --> S3[(MinIO / S3)]
    EV --> S3
    TU --> RD
    AI --> RD
    GW --> RD
    AC --> RD
    CL --> RD
    EX --> RD

    RD -.->|"attestation.requests"| ATT["integrity-attestation-service :8012<br/>(fuera de este despliegue)"]
```

Flechas llenas: llamada HTTP o conexión a datos dentro de la red interna.
Punteadas: servicios externos o componentes fuera de este despliegue.

## Componentes

| Componente | Puerto | Expuesto | Llama por HTTP a | Datos |
|---|---:|---|---|---|
| frontends (nginx) | 80 | Sí (único necesario) | api-gateway (`/api/`) | — |
| api-gateway | 8000 | Solo si los frontends usan `VITE_API_URL` | academic, evaluation, analytics, tutor, ctr (solo `/api/v1/audit`), classifier, content, ai-gateway (solo `/api/v1/byok`), execution | Redis (rate limit); JWKS de Clerk |
| academic-service | 8002 | No | governance, ai-gateway, content, classifier | `academic_main`; Redis (intentos de código de invitación) |
| evaluation-service | 8004 | No | ctr, ai-gateway, governance, execution, academic; Active-IA si está habilitado | `academic_main` (tablas `entregas`, `calificaciones`, `correcciones_ia`); S3 (PDF de devoluciones) |
| analytics-service | 8005 | No | — | `academic_main`, `ctr_store`, `classifier_db` (lectura) |
| tutor-service | 8006 | No | governance, ai-gateway, content, ctr, academic, evaluation | Redis (sesiones, ventana de sobreuso, rate limit) |
| ctr-service | 8007 | No | — | `ctr_store`; `academic_main` (lectura de membresías); Redis (`ctr.p0..p7`) |
| ctr workers (8, o dentro del ctr-service en modo `server`) | — | No | — | Redis (`ctr.pN`) → `ctr_store`; publican `attestation.requests` |
| classifier-service | 8008 | No | ctr, ai-gateway | `classifier_db`; `academic_main` (lectura de membresías); Redis (solo lo chequea el health) |
| content-service | 8009 | No | API de Gemini (embeddings) | `content_db` (pgvector); S3 (materiales) |
| governance-service | 8010 | No | — | Prompts dentro de la imagen |
| ai-gateway | 8011 | No | Proveedor LLM | Redis (presupuesto y caché); `academic_main` (`byok_keys`) |
| execution-service | 8013 | No | execution-runner, academic, tutor | Redis (cuotas) |
| execution-runner | 8015 | **Nunca** | Docker del host | — |
| integrity-attestation-service | 8012 | Fuera de este despliegue | — | Redis (consume `attestation.requests`), journal JSONL |

Infraestructura compartida: un Postgres con las 4 bases lógicas
(`academic_main`, `ctr_store`, `classifier_db`, `content_db`, ADR-003), un
Redis y un MinIO.

## Qué no expone el api-gateway

El gateway solo enruta los prefijos de su `ROUTE_MAP`
(`apps/api-gateway/src/api_gateway/routes/proxy.py`). Quedan solo para la red
interna:

- `governance-service` entero.
- `integrity-attestation-service` entero.
- En `ctr-service`, todo lo que no sea `/api/v1/audit/*` (alias de lectura y
  verificación, ADR-031).
- En `ai-gateway`, todo lo que no sea `/api/v1/byok/*` (el proxy de LLM es
  interno).

## Puntos de acoplamiento

- **api-gateway**: única entrada desde el navegador. Si cae, los frontends
  cargan pero no pueden hacer nada.
- **Redis**: lo usan casi todos. Es además el bus del CTR (los eventos que el
  tutor manda al ctr-service se encolan en `ctr.p0..p7` antes de llegar a
  Postgres) y la cola de `attestation.requests`.
- **`academic_main` leída desde otros planos**: el ai-gateway (claves BYOK), el
  analytics-service (cruza las tres bases), y el ctr-service y el
  classifier-service (membresías para autorizar lecturas). Son lecturas
  directas a la base, no joins entre bases.
- **governance-service**: hoja, no depende de nada. Si falta el prompt pedido,
  el tutor no puede abrir episodios y la corrección nativa falla.
- **execution-runner**: único con acceso al Docker del host. Lo protege que no
  tenga dominio, el `RUNNER_TOKEN` y que solo acepte comandos fijos.
- **Servicios externos**: el proveedor LLM (por el ai-gateway), la API de
  Gemini (embeddings del content-service, por fuera del ai-gateway), Clerk
  (login y JWKS) y, opcionalmente, Active-IA y Sentry.
