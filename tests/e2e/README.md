# Tests end-to-end

Dos suites distintas viven acá:

| Suite | Carpeta | Qué ejercita | CI |
|---|---|---|---|
| Smoke de API (pytest) | [`smoke/`](smoke/README.md) | El api-gateway y los servicios reales con Postgres y Redis, sin navegador. | Sí: `e2e-smoke.yml` (con stack) y `ci.yml` (la parte `sin_stack`). |
| Journeys de navegador (Playwright) | `journeys/` | Los frontends Vite reales contra los servicios reales. | No. Se corre a mano. |

`video-recording/` tiene su propia configuración de Playwright, para grabar
recorridos; no es parte de la suite.

## Suite Playwright

Cinco journeys en `journeys/`:

```text
01-admin-auditoria.spec.ts               verificación de cadena desde el web-admin
02-teacher-tareas-practicas.spec.ts      trabajos prácticos en el web-teacher
03-teacher-progression.spec.ts           progresión de la cohorte en el web-teacher
04-student-tutor-flow.spec.ts            alumno: episodio con el tutor
05-cross-frontend-ctr-integrity.spec.ts  episodio del alumno verificado desde el admin
```

No se corre en CI y no está verificada contra la interfaz actual: el panel
docente y el campus del alumno cambiaron bastante desde que se escribió.
Antes de confiar en un resultado verde o rojo, revisar los selectores del
journey contra la pantalla.

### Requisitos

1. Infraestructura local: `make dev-bootstrap`.
2. Migraciones: `make migrate` (ver en `CLAUDE.md` el override de
   `ACADEMIC_DB_URL` si falla por permisos).
3. Servicios Python y los 8 workers del CTR:
   `LLM_PROVIDER=mock EMBEDDER=mock STORAGE=mock bash scripts/dev-start-all.sh`.
   Sin esas variables el script arranca con proveedores reales (`gemini`,
   embeddings locales, MinIO) y el journey 4 consume cuota de LLM.
4. El api-gateway con `DEV_TRUST_HEADERS=true` (en `.env` o exportada antes
   del paso 3): los frontends en desarrollo mandan headers `X-*` en lugar de
   un token.
5. Frontends en `:5173`, `:5174`, `:5175`: `make dev`. Si Vite toma otro
   puerto por colisión, el `globalSetup` falla.
6. Seed: `uv run python scripts/seed-3-comisiones.py`.
7. Navegador: `pnpm exec playwright install chromium`.

`global-setup.ts` verifica antes de arrancar: que respondan los servicios
(incluido el `integrity-attestation-service` en `:8012`, que
`dev-start-all.sh` levanta), que respondan los tres frontends, que haya
consumidores en el grupo `ctr_workers` de `ctr.p0..p7` y que el seed esté
cargado. Si algo falta, corta con el comando para arreglarlo.

### Comandos

```bash
make test-e2e          # asume el seed cargado
make test-e2e-clean    # vuelve a correr el seed y después la suite (pisa el tenant demo)
make test-e2e-headed   # Chromium visible con el inspector, para depurar
pnpm e2e:report        # reporte HTML
```

### Estructura

```text
tests/e2e/
  playwright.config.ts      Chromium, sin reintentos, artefactos en .dev-logs/
  global-setup.ts           los 4 chequeos previos
  fixtures/seeded-ids.ts    UUID y códigos del seed (única fuente)
  helpers/                  selección de comisión, espera del stream del tutor
  journeys/                 los 5 journeys
```

Si cambia `scripts/seed-3-comisiones.py` (UUID, códigos de TP, cantidad de
alumnos), actualizar `fixtures/seeded-ids.ts` en el mismo PR.

### Selectores

En este orden de preferencia: `getByRole`, `getByTestId` (agregando el
`data-testid` al frontend cuando el rol no alcanza) y `getByText`. Nunca
clases de Tailwind ni ids generados.

### Problemas frecuentes

| Síntoma | Causa | Qué hacer |
|---|---|---|
| `ningun consumer activo en ctr.p0..p7` | Los workers del CTR no corren | `bash scripts/dev-stop-all.sh && bash scripts/dev-start-all.sh` |
| Timeout esperando el mensaje del tutor | `LLM_PROVIDER` no es `mock`, o ai-gateway / tutor caídos, o presupuesto agotado | Revisar `.dev-logs/ai-gateway.log` y `.dev-logs/tutor-service.log`. |
| No aparece un TP o una fila esperada | El seed cambió o no corrió | Comparar `scripts/seed-3-comisiones.py` con `fixtures/seeded-ids.ts`. |

### Limitaciones

- Solo Chromium.
- No cubre el login real con Clerk: usa los headers `X-*` de desarrollo.
- Sin regresión visual: las aserciones son funcionales.
- El journey 4 crea un episodio nuevo en cada corrida.
- El journey 4 intercepta `GET /api/v1/comisiones/mis` con `page.route(...)`.
