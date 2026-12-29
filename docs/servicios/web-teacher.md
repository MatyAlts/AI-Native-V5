# web-teacher

## 1. Qué es y para quién

Panel del **docente** (y del investigador del piloto). Reúne:

- el trabajo de cursada: unidades, campus del alumno, banco de ejercicios, trabajos prácticos, correcciones (con corrección asistida por IA) y los errores de la plataforma que reportan los alumnos;
- el seguimiento de los alumnos: cómo avanza la comisión, cómo va cada alumno, uso del tutor y la cola de revisión humana de clasificaciones;
- las herramientas de investigación, plegadas en un grupo aparte: cuartiles, niveles N1-N4, el estudio de codificación ciega ([ADR-063](../adr/063-estudio-codificacion-ciega.md)), instrumentos y export académico anonimizado.

El alumno trabaja en [web-student](./web-student.md); la administración institucional está en [web-admin](./web-admin.md).

## 2. Puerto y despliegue

| Entorno | Dónde |
|---|---|
| Desarrollo | `pnpm --filter @platform/web-teacher dev` → Vite en el puerto **5174**. Con `base: "/teacher/"` y `basepath: "/teacher"` en el router, se abre en `http://localhost:5174/teacher/`. |
| Producción | Build estático servido por el Nginx del contenedor `frontends` bajo **`/teacher/`** (`infrastructure/nginx-frontends.conf`). Comparte origen con el web-student (`/`), lo que permite el «Ver como alumno». |

El proxy de desarrollo reenvía `/api` al api-gateway (`VITE_API_URL`, por defecto `http://127.0.0.1:8000`).

## 3. Autenticación y acceso

- **Clerk** (con localización al español, `src/lib/clerkEnEspanol.ts`). Sin sesión se muestra el `SignIn`, que redirige a `/teacher/` después del ingreso. El token viaja como `Bearer` por `installApiFetchInterceptor` de `@platform/auth-client/fetch`; los pedidos a `/api/v1/ejercicios/generate` tienen un timeout largo (5 minutos), el resto 25 segundos.
- Al entrar, `main.tsx` llama a `POST /api/v1/users/me/profile` (vincula la cuenta de Clerk con las comisiones asignadas por email) y después decide el modo de acceso con `src/utils/accesoPanel.ts`:
  - con comisiones como docente → **panel completo**;
  - sin comisiones pero con membresía en un estudio de codificación → **modo restringido**: solo `/entrenamiento-recalibracion` y `/interrater`, sin tour ni onboarding;
  - sin ninguna de las dos → redirige al panel de alumno (`/`).
- Con Clerk toda cuenta trae los roles `estudiante,docente`, así que el rol no distingue a un docente: lo que cuenta es la membresía en la comisión (o en el estudio), que el backend verifica.
- **Desarrollo sin Clerk**: sin `VITE_CLERK_PUBLISHABLE_KEY`, el proxy de Vite inyecta los headers `x-user-id` (el docente del seed), `x-tenant-id`, `x-user-email` y `x-user-roles: docente`, y el gateway tiene que correr con `DEV_TRUST_HEADERS=true`. El tenant elegido en el `TenantSelector` viaja como `x-selected-tenant`.

## 4. Rutas y pantallas

Ruteo **TanStack Router file-based** ([ADR-022](../adr/022-tanstack-router-migration.md)): un archivo por ruta en `src/routes/`, árbol generado en `src/routeTree.gen.ts`. El menú es `NAV_GROUPS` en `src/routes/__root.tsx`, dibujado por `components/MenuDocente.tsx`. La comisión activa es el query param `comisionId`, compartido entre rutas por `ComisionSelectorRouted`.

| Grupo | Ruta | Vista | Qué hace |
|---|---|---|---|
| Inicio | `/` | `HomeView` | «Mis comisiones»: tarjetas por comisión con resumen del trabajo pendiente. |
| Trabajo del docente | `/unidades` | `UnidadesView` | Unidades de la comisión: crear, editar, ordenar, borrar. |
| | `/campus` | `CampusView` | Bienvenida del curso e introducción de cada unidad (HTML), fecha de apertura, declaraciones «¿Estás listo para el TP?» y plantillas de campus por materia. |
| | `/ejercicios` | `EjerciciosView` | Banco de ejercicios reusables ([ADR-047](../adr/047-ejercicio-primera-clase-reusable.md), [ADR-048](../adr/048-ejercicio-schema-pedagogico.md)): crear, editar, generar con IA, importar JSON y «Probar» la solución contra los casos. |
| | `/tareas-practicas` | `TareasPracticasView` | Trabajos prácticos de la comisión: borrador, publicación, versionado inmutable, archivo y ejercicios del TP. |
| | `/correcciones` | `CorreccionesView` | Entregas por estado, calificación, devolución, corrección con IA (individual o de todo el lote), informe de avance y planilla de estado académico (`.xlsx`). |
| | `/pedidos-ayuda` | `PedidosAyudaView` | «Errores de la plataforma» que reportan los alumnos; marcar como resueltos. |
| Mis alumnos | `/progression` | `ProgressionView` | «Cómo avanza la clase»: trayectorias de la comisión. Cada fila lleva a `/student-longitudinal`. |
| | `/student-longitudinal` | `StudentLongitudinalView` | «Cómo va cada alumno»: tendencia, avisos, evolución por unidad y TP, y veredicto por ejercicio. |
| | `/cohort-adversarial` | `CohortAdversarialView` | «Uso del tutor»: intentos adversos y uso por alumno y categoría. |
| | `/revision-cola` | `RevisionColaView` | Cola de revisión humana de clasificaciones ([ADR-062](../adr/062-regla-trivaluada-kleene-y-bump-tree-version.md)). |
| Investigación (plegado) | `/cohort-quartiles` | `CohortQuartilesView` | Distribución en cuartiles de la cohorte (requiere al menos 5 alumnos). |
| | `/episode-n-level` | `EpisodeNLevelView` | «Cómo trabajó en este ejercicio»: veredicto del episodio y distribución N1-N4. |
| | `/entrenamiento-recalibracion` | `estudio/EntrenamientoEstudioView` | Codebook vigente, ejemplos y práctica del estudio de codificación ciega. |
| | `/interrater` | `estudio/CodificacionEstudioView` | Codificación inter-jueces sobre traza ciega; el investigador ve la administración del estudio. |
| | `/instrumentos-cohorte` | `InstrumentosCohorteView` | Resúmenes de cohorte de los instrumentos de investigación ([ADR-053](../adr/053-marcos-interpretativos-y-protocolo.md)). |
| | `/export` | `ExportView` | Export académico anonimizado: encola el job, consulta el estado y descarga el JSON. |
| Sin entrada en el menú | `/episode-timeline` | `EpisodeTimelineView` | Línea de tiempo de un episodio con verificación de la cadena CTR. Se llega desde el detalle del episodio y desde «Errores de la plataforma». |
| | `/interrater-admin` | `InterraterAdminView` | Acuerdo κ histórico del piloto (docente-docente y clasificador-docente). Se llega desde el estudio de codificación. |
| | `/templates` | `TemplatesView` | Plantillas de TP por materia y periodo ([ADR-016](../adr/016-tp-template-instance.md)). Solo por URL. |
| | `/kappa` | `KappaRatingView` | Rating para κ: lote de entrenamiento sintético, o una muestra real con `?comisionId=`. Solo por URL. |

El panel tiene un solo modo: no hay interruptor Docente/Investigador. El veredicto de un episodio se nombra igual en todas las vistas con `src/utils/veredicto.ts`. El botón «Ver como alumno» (`components/BotonVerComoAlumno.tsx`) guarda `localStorage["modo-vista"] = "alumno"` y lleva a `/`.

Hay un tour de primer ingreso (`src/tour/`) y un onboarding por estado (`src/onboarding/`), que no se montan en modo restringido.

## 5. Endpoints que consume

Todos bajo `/api/v1`, vía api-gateway. Cliente principal en `src/lib/api.ts`; el estudio de codificación en `src/lib/estudioApi.ts`.

| Grupo | Endpoints | Servicio |
|---|---|---|
| Identidad y contexto | `POST /users/me/profile`, `GET /universidades/mine`, `GET /comisiones/mis`, `/comisiones`, `/facultades`, `/carreras`, `/planes`, `/materias` | academic-service |
| Campus | `/unidades` (CRUD, `/reorder`), `/unidades/{id}/declaraciones`, `/comisiones/{id}/bienvenida`, `/plantillas-campus` y `/plantillas-campus/{id}/aplicar`, `/comisiones/{id}/students/profiles` | academic-service |
| Ejercicios y TPs | `/ejercicios` (CRUD, `/generate`), `/tareas-practicas` (CRUD, `/publish`, `/archive`, `/new-version`, `/versions`, `/ejercicios`, `/generate`), `/tareas-practicas-templates` (CRUD, `/publish`, `/archive`, `/new-version`, `/versions`, `/instances`, `/prompt`) | academic-service |
| Prueba de ejercicios | `POST /executions`, `GET /executions/{id}` (Java; Python y PSeInt corren en el navegador) | execution-service |
| Entregas y correcciones | `/entregas`, `/entregas/conteos`, `/entregas/{id}`, `/entregas/{id}/calificar`, `/entregas/{id}/calificacion`, `/entregas/{id}/return`, `/entregas/{id}/artefacto`, `/entregas/{id}/devolucion-propuesta`, `/entregas/{id}/correccion-ia` (y `/{id}`, `/{id}/pdf`), `/entregas/estado-academico.xlsx` | evaluation-service |
| Errores de la plataforma | `GET /pedidos-ayuda`, `POST /pedidos-ayuda/{id}/resolver` | evaluation-service |
| Analítica | `/analytics/cohort/{id}/progression`, `/adversarial-events`, `/cii-quartiles`, `/alerts-summary`, `/integrity-events`, `/episodes/resumen`; `/analytics/student/{id}/episodes`, `/alerts`, `/cii-evolution-longitudinal`; `/analytics/episode/{id}/n-level-distribution`; `/analytics/kappa`, `/analytics/kappa/sample`, `/analytics/interrater/aggregate`; `/analytics/cohort/export` (`/status`, `/download`) | analytics-service |
| Clasificaciones | `GET /classifications/{episode_id}`, `GET /classifications/review-queue`, `POST /classifications/{episode_id}/review` | classifier-service |
| Estudio de codificación | `/interrater/estudios/*`, `/interrater/sample`, `/interrater/ratings`, `/interrater/my-progress` | classifier-service |
| Instrumentos | `/instrumentos/{pretest-autoeficacia,cuestionario-ia,transferencia}/{comision}/summary` | academic-service |
| Auditoría | `GET /audit/episodes/{id}`, `POST /audit/episodes/{id}/verify` | ctr-service (alias) |

Para saber qué servicio atiende cada prefijo, la fuente es el `ROUTE_MAP` del api-gateway (`apps/api-gateway/src/api_gateway/routes/proxy.py`).

## 6. Gotchas

- **`routeTree.gen.ts` lo genera el plugin** `TanStackRouterVite`, registrado **antes** de `react()` en `vite.config.ts`. Si el typecheck no lo encuentra, correr `pnpm exec vite build` una vez.
- **Search params con zod** en cada ruta, leídos con `Route.useSearch()`. Por `exactOptionalPropertyTypes`, las props opcionales se pasan con spread condicional (`{...(x ? { prop: x } : {})}`).
- **Hooks con `fetchFn`**: si una función de fetch termina como dependencia de un `useEffect`, envolverla en `useCallback`. Un closure inline genera un loop de requests (caso real en `AcademicContextSelector.tsx`, que terminó en 429).
- **Ayuda in-app obligatoria**: cada vista usa `HelpButton` o `PageContainer` con `helpContent`, y el contenido vive en `src/utils/helpContent.tsx` (ver `.claude/skills/help-system-content/SKILL.md`). Buscar solo el import de `HelpButton` da falsos negativos.
- **HTML del docente**: la bienvenida y las introducciones se muestran con `HtmlAislado` de `@platform/ui` (iframe sandbox sin `allow-same-origin`). En la app construida el recuadro carga `/aislado/marco.html`, que tiene su propia política de contenido. Las imágenes son solo del propio sitio o `data:`; las enlazadas desde otros sitios no se ven. Nunca `dangerouslySetInnerHTML`.
- **Comparación de salidas**: «Probar» usa `packages/contracts/src/comparacionSalida.ts`, que tiene que dar el mismo veredicto que el corrector del execution-service (tabla `tests/fixtures/paridad-salida.json`).
- **Tailwind v4** necesita el `@source` a `packages/ui` en `src/index.css`.
- **Seed y UUID del proxy**: el `x-user-id` que inyecta `vite.config.ts` es el docente de `seed-3-comisiones.py`; con otro seed, ajustarlo.

## 7. Cómo correrlo y testearlo

```bash
pnpm --filter @platform/web-teacher dev        # Vite en :5174, abrir /teacher/
pnpm --filter @platform/web-teacher build
pnpm --filter @platform/web-teacher typecheck
pnpm --filter @platform/web-teacher lint
pnpm --filter @platform/web-teacher test       # vitest
# un archivo:
cd apps/web-teacher && pnpm test -- tests/CorreccionesView.test.tsx
```

Los tests están en `apps/web-teacher/tests/` y usan `setupFetchMock` de `tests/_mocks.tsx` para simular el backend por prefijo de path.

## 8. Archivos clave

- `src/main.tsx`: Clerk, interceptor de fetch, vinculación de perfil y modo de acceso.
- `src/routes/__root.tsx`: layout, menú (`NAV_GROUPS`), modo restringido, selector de comisión.
- `src/lib/api.ts` y `src/lib/estudioApi.ts`: clientes HTTP.
- `src/lib/pyodideRunner.ts` y `src/lib/pseintRunner.ts`: «Probar» en el navegador.
- `src/utils/accesoPanel.ts`, `src/utils/veredicto.ts`, `src/utils/helpContent.tsx`.
- `src/views/`: una vista por pantalla; `src/views/estudio/` para el estudio de codificación.
- `vite.config.ts`: plugin del router, `base`, proxy de desarrollo.
