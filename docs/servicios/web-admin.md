# web-admin

## 1. Qué es y para quién

Panel de administración institucional. Lo usan los roles `superadmin` y `docente_admin` para:

- administrar la jerarquía académica del tenant (universidades, facultades, carreras, planes, materias, periodos y comisiones, con sus docentes e inscripciones);
- importar entidades en masa desde CSV ([ADR-029](../adr/029-bulk-import-inscripciones.md));
- mirar indicadores pedagógicos agregados (sección «Pedagogía» y clasificaciones N4 por comisión);
- administrar las claves de proveedor de IA (BYOK, [ADR-038](../adr/038-byok-aes-gcm-master-key-env.md) y [ADR-039](../adr/039-byok-resolver-jerarquico.md));
- verificar la integridad de la cadena CTR de un episodio ([ADR-031](../adr/031-audit-aliases-ctr.md)) y revisar los eventos de gobernanza (intentos adversos, [ADR-037](../adr/037-governance-ui-read-only.md)).

No es la herramienta del docente de cursada (eso es [web-teacher](./web-teacher.md)) ni del alumno ([web-student](./web-student.md)).

## 2. Puerto y despliegue

| Entorno | Dónde |
|---|---|
| Desarrollo | `pnpm --filter @platform/web-admin dev` → Vite en el puerto **5173**. Como `vite.config.ts` declara `base: "/admin/"`, la app se abre en `http://localhost:5173/admin/`. |
| Producción | Build estático servido por el Nginx del contenedor `frontends` bajo **`/admin/`** (`infrastructure/nginx-frontends.conf`, `infrastructure/frontends.Dockerfile`). El mismo Nginx proxea `/api/` al api-gateway. |

El proxy de desarrollo reenvía `/api` y `/health` al api-gateway (`VITE_API_URL`, por defecto `http://127.0.0.1:8000`).

## 3. Autenticación

- **Clerk**. Con `VITE_CLERK_PUBLISHABLE_KEY` definida en el build, `main.tsx` envuelve la app en `ClerkProvider`: sin sesión muestra el `SignIn` de Clerk; con sesión, el panel. El token de Clerk viaja como `Authorization: Bearer` por el interceptor compartido `installApiFetchInterceptor` de `@platform/auth-client/fetch`.
- El acceso real al panel lo decide el backend: el api-gateway asigna el rol `superadmin` a las cuentas listadas en su configuración `CLERK_ADMIN_EMAILS` y cada servicio aplica Casbin. El frontend no valida permisos.
- **Desarrollo sin Clerk**: si no hay publishable key, el proxy de Vite borra `Authorization` e inyecta `x-user-id`, `x-tenant-id`, `x-user-email` y `x-user-roles` (`docente_admin,superadmin`). Para que el gateway los acepte hay que arrancarlo con `DEV_TRUST_HEADERS=true` (ver `CLAUDE.md`).
- **Tenant**: el `TenantSelector` del encabezado lista `GET /api/v1/universidades/mine`, guarda la elección en `localStorage` y el interceptor la manda como `x-selected-tenant` en cada request.

`keycloak-js` sigue declarado en `package.json`, pero el panel no lo usa.

## 4. Pantallas

El ruteo **no** usa TanStack Router: es un `useState` en `src/router/Router.tsx`, con un `Sidebar` de `@platform/ui`. Las pantallas no tienen URL propia (recargar vuelve a Inicio).

| Grupo del menú | Pantalla | Archivo | Qué hace |
|---|---|---|---|
| — | Inicio | `pages/HomePage.tsx` | Resumen y estado de la plataforma (`GET /api/v1/health`). |
| Jerarquía académica | Universidades | `pages/UniversidadesPage.tsx` | CRUD de universidades. |
| | Facultades | `pages/FacultadesPage.tsx` | CRUD de facultades. |
| | Carreras | `pages/CarrerasPage.tsx` | CRUD de carreras. |
| | Planes | `pages/PlanesPage.tsx` | CRUD de planes de estudio. |
| | Materias | `pages/MateriasPage.tsx` | CRUD de materias. |
| | Comisiones | `pages/ComisionesPage.tsx` | CRUD de comisiones; al expandir una fila, gestión de docentes asignados y de inscripciones de alumnos. |
| Pedagogía | Pedagogía | `pages/PedagogiaPage.tsx` | Tablero agregado sobre los episodios de una materia o comisión. |
| | Clasificaciones N4 | `pages/ClasificacionesPage.tsx` | Distribución, evolución y coherencias de las clasificaciones de una comisión, y subgrupos. |
| Inteligencia artificial | IA · Claves de proveedor | `pages/ByokPage.tsx` | Alta, rotación, revocación y uso de claves BYOK. |
| Auditoría | Integridad CTR | `pages/AuditoriaPage.tsx` | Verifica la cadena SHA-256 de un episodio y permite exportarlo en Caliper o xAPI. |
| | Eventos de gobernanza | `pages/GovernanceEventsPage.tsx` | Lista de solo lectura de `intento_adverso_detectado` con filtros, paginación por cursor y export CSV. |
| Operacional | Periodos | `pages/PeriodosPage.tsx` | CRUD de periodos lectivos. |
| | Importación masiva | `pages/BulkImportPage.tsx` | CSV con dry-run y commit para facultades, carreras, planes, materias, periodos, comisiones e inscripciones. |

`pages/LoginPage.tsx` es la pantalla de ingreso de Clerk. Todas las páginas del menú salvo Inicio muestran ayuda con contenido de `src/utils/helpContent.tsx`; `HomePage` hoy no tiene `HelpButton`.

## 5. Endpoints que consume

Todos bajo `/api/v1`, a través del api-gateway. La mayoría están en `src/lib/api.ts`; unas pocas páginas llaman a `fetch` directo.

| Grupo | Endpoints | Servicio |
|---|---|---|
| Jerarquía | `/universidades`, `/universidades/mine`, `/facultades`, `/carreras`, `/planes`, `/materias`, `/periodos`, `/comisiones` (listar, crear, editar, borrar) | academic-service |
| Comisión | `/comisiones/{id}/docentes`, `/comisiones/{id}/inscripciones` (listar, agregar, quitar) | academic-service |
| Importación | `POST /bulk/{entidad}?dry_run=true\|false` (multipart) | academic-service |
| Pedagogía | `GET /analytics/pedagogia/scopes`, `GET /analytics/pedagogia` | analytics-service |
| Clasificaciones | `GET /classifications/aggregated`, `GET /classifications/subgrupos` | classifier-service |
| Gobernanza | `GET /analytics/governance/events` | analytics-service |
| BYOK | `/byok/keys` (listar, crear), `/byok/keys/{id}/rotate`, `/byok/keys/{id}/revoke`, `/byok/keys/{id}/usage` | ai-gateway |
| Auditoría | `GET /audit/episodes/{id}`, `POST /audit/episodes/{id}/verify` | ctr-service (alias de auditoría) |
| Export de un episodio | `GET /export/{caliper\|xapi}/{episode_id}` | analytics-service |
| Estado | `GET /health` | api-gateway |

## 6. Gotchas

- **Sin URLs por pantalla**: el router es estado en memoria. Un link profundo o una recarga vuelven a Inicio. La migración a TanStack Router quedó pendiente; el plugin no está cableado en `vite.config.ts` a propósito.
- **Auditoría usa los alias `/api/v1/audit/*`**, no `/api/v1/episodes/*` (ese prefijo pertenece al tutor-service). Verificar integridad CTR no es lo mismo que la attestation Ed25519 externa ([ADR-021](../adr/021-external-integrity-attestation.md)).
- **Tailwind v4**: `src/index.css` necesita `@source "../../../packages/ui/src/**/*.{ts,tsx}"`; sin eso los componentes de `@platform/ui` (modales incluidos) pierden estilos sin que falle el typecheck.
- **`127.0.0.1` en el proxy**: el target por defecto del proxy es `127.0.0.1:8000` y no `localhost` (ver «Gotchas de entorno» en `CLAUDE.md`).
- **Producción**: en `/api/` el Nginx pide Basic Auth cuando el request no trae `Bearer`. Con Clerk configurado el panel siempre manda el token, así que no aparece.

## 7. Cómo correrlo y testearlo

```bash
pnpm --filter @platform/web-admin dev        # Vite en :5173, abrir /admin/
pnpm --filter @platform/web-admin build      # tsc -b + vite build
pnpm --filter @platform/web-admin typecheck
pnpm --filter @platform/web-admin lint       # biome
pnpm --filter @platform/web-admin test       # vitest (jsdom)
```

Los tests viven en `apps/web-admin/tests/`. Para trabajar contra datos hace falta el api-gateway en `:8000` y los servicios del backend (ver `README.md` raíz).

## 8. Archivos clave

- `src/main.tsx`: Clerk, interceptor de fetch, Sentry, React Query.
- `src/App.tsx` y `src/router/Router.tsx`: login y menú con el switch de pantallas.
- `src/lib/api.ts`: cliente HTTP tipado.
- `src/components/TenantSelector.tsx`, `ComisionPicker.tsx`, `Breadcrumb.tsx`.
- `src/utils/helpContent.tsx`: textos de ayuda.
- `vite.config.ts`: `base`, proxy de desarrollo y headers inyectados.
