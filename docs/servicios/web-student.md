# web-student

## 1. Qué es y para quién

Aplicación del **alumno**. Es donde ocurre el trabajo que estudia la tesis:

- el **campus** de cada curso (bienvenida, unidades con su introducción y sus trabajos prácticos);
- el **episodio**: consigna, editor de código y tutor socrático en la misma pantalla, con la traza que alimenta el CTR;
- la entrega de los TPs, las notas, el progreso propio y las reflexiones.

El docente trabaja en [web-teacher](./web-teacher.md). Un docente puede usar esta app con «Ver como alumno».

## 2. Puerto y despliegue

| Entorno | Dónde |
|---|---|
| Desarrollo | `pnpm --filter @platform/web-student dev` → Vite en el puerto **5175**, en la raíz: `http://localhost:5175/`. |
| Producción | Build estático servido por el Nginx del contenedor `frontends` en la **raíz `/`**, que además es el catch-all de cualquier ruta que no sea `/admin/`, `/teacher/`, `/landing/` o `/api/` (`infrastructure/nginx-frontends.conf`). |

El proxy de desarrollo reenvía `/api` al api-gateway (`VITE_API_URL`, por defecto `http://127.0.0.1:8000`).

## 3. Autenticación

- **Clerk** (localizado al español). Con sesión, `main.tsx` llama a `POST /api/v1/users/me/profile` (vincula la cuenta con las comisiones asignadas por email) y a `GET /api/v1/comisiones/mis`: si la cuenta es staff de alguna comisión, la manda a `/teacher/`, salvo que haya elegido «Ver como alumno» (`localStorage["modo-vista"]`, `src/utils/modoVista.ts`). Sin sesión, la barra superior ofrece ingresar con un `SignInButton` modal.
- **Identidad del alumno**: el `student_pseudonym` se deriva del id de Clerk como UUID v5 con un namespace fijo (`src/auth.ts::clerkIdToUuid`). No cambiar el namespace: cambiaría todos los pseudónimos y cortaría la continuidad de la traza por alumno.
- El interceptor `installApiFetchInterceptor` (`@platform/auth-client/fetch`) agrega el `Bearer` de Clerk, `x-selected-tenant` y `x-user-id` (el pseudónimo).
- **Desarrollo sin Clerk**: sin `VITE_CLERK_PUBLISHABLE_KEY`, la app fija el alumno `DEV_STUDENT_UUID` de `src/auth.ts` y el interceptor lo manda como `x-user-id`. El gateway tiene que correr con `DEV_TRUST_HEADERS=true`.

## 4. Rutas y pantallas

Ruteo **TanStack Router file-based** (`src/routes/`, árbol en `src/routeTree.gen.ts`). La barra izquierda «Mis cursos» (`components/BarraCursos.tsx`) la monta `components/CampusShell.tsx` desde `__root.tsx`, solo con el alumno inscripto y nunca en `/episodio/...`.

| Ruta | Pantalla | Qué hace |
|---|---|---|
| `/` | Inicio «Mis materias» (`routes/index.tsx`) | Tarjetas de los cursos del alumno (`MateriaCard`) y alta en una comisión con su código. Si hay un episodio activo en `sessionStorage`, lo reabre. |
| `/curso/$comisionId` | `views/CursoView.tsx` | Bienvenida del curso y tarjetas de unidades; pestañas a «Mis notas» y «Mi progreso»; «Salir de la comisión». |
| `/curso/$comisionId/unidad/$unidadId?pestana=introduccion\|tps` | `views/UnidadView.tsx` | Introducción de la unidad (HTML aislado) con las declaraciones «¿Estás listo para el TP?», y la lista de TPs con su estado. |
| `/materia/$id?tareaId=` | `routes/materia.$id.tsx` | Abre el TP: lista de ejercicios (`ExerciseListView`), apertura de episodio (`OpeningStage`), calificación (`GradeDetailView`) o aviso de declaración pendiente. Sin `tareaId` ni `returnToExercise`, redirige al curso. |
| `/episodio/$id` | `pages/EpisodePage.tsx` | El episodio: consigna, editor y tutor. Reconstruye el contexto del ejercicio desde el servidor si no está en `sessionStorage`. |
| `/lectura/$episodeId?intentos=` | `components/EpisodioLectura.tsx` | «Ver lo que hiciste»: un episodio cerrado en solo lectura. |
| `/mis-notas?comisionId=` | `pages/MisNotasPage.tsx` | Entregas y calificaciones propias. |
| `/progreso?comisionId=` | `pages/MiProgresoPage.tsx` | Progreso propio: trayectoria, episodios y avisos. |
| `/reflexiones` | `pages/MisReflexionesPage.tsx` | Historial de reflexiones metacognitivas ([ADR-035](../adr/035-reflexion-privacy-exclusion-classifier.md)). |
| `/instrumentos?comisionId=` | `pages/InstrumentosPage.tsx` | Cuestionarios de investigación ([ADR-053](../adr/053-marcos-interpretativos-y-protocolo.md)). Ocultos salvo que el build tenga `VITE_INSTRUMENTOS_HABILITADOS=true`; si no, la ruta redirige a `/`. |

### El episodio

- **Layout**: tres paneles redimensionables en escritorio (`react-resizable-panels`): consigna en Markdown, editor y tutor con notas. Encabezado con tiempo, plazo, ayuda, «Errores de la plataforma» (`PedirAyudaModal`), «Seguir después» y «Cerrar episodio». Es la única página sin `PageContainer`: usa `HelpButton` directo.
- **Editor** (`components/CodeEditor.tsx`, Monaco) en tres lenguajes:
  - **Python**: se ejecuta en el navegador con Pyodide, que se descarga de un CDN público en el primer uso.
  - **PSeInt**: se ejecuta en el navegador con el intérprete de `packages/pseint` y el perfil de la plataforma (ver [`packages/pseint/PERFIL.md`](../../packages/pseint/PERFIL.md)), con paso a paso y diagrama de flujo.
  - **Java**: se ejecuta en el servidor por `POST /api/v1/executions` ([execution-service](./execution-service.md)).
- **Tutor**: `POST /api/v1/episodes/{id}/message` con respuesta en streaming SSE.
- **Traza**: el editor y la página emiten eventos (`edicion_codigo`, `codigo_ejecutado`, `anotacion_creada`, `lectura_enunciado`, copia y pegado, pérdida y recuperación de foco de la pestaña) y `run-tests` al probar.
- **Cierre**: `POST /episodes/{id}/close`, después `POST /classify_episode/{id}` con reintentos (`lib/clasificacionConReintentos.ts`), y una reflexión opcional (`ReflectionModal`). Cerrar con pruebas en rojo, o sin haber probado, pide confirmación (Python y PSeInt).
- **Abandono**: `beforeunload` llama a `POST /episodes/{id}/abandoned` ([ADR-025](../adr/025-episodio-abandonado-beforeunload-timeout.md)).

## 5. Endpoints que consume

Todos bajo `/api/v1`, vía api-gateway. Cliente principal en `src/lib/api.ts`.

| Grupo | Endpoints | Servicio |
|---|---|---|
| Identidad y cursos | `POST /users/me/profile`, `GET /universidades/mine`, `GET /comisiones/mis`, `GET /materias/mias`, `POST /comisiones/join`, `DELETE /comisiones/{id}/inscripcion`, `GET /comisiones/{id}/bienvenida`, `GET /comisiones/{id}/config-hashes` | academic-service |
| Campus | `GET /unidades`, `POST /unidades/{id}/declaracion`, `GET /tareas-practicas`, `GET /tareas-practicas/{id}`, `GET /tareas-practicas/{id}/ejercicios` | academic-service |
| Episodio | `POST /episodes`, `GET /episodes/{id}`, `/episodes/{id}/message` (SSE), `/close`, `/resume`, `/abandoned`, `/reflection`, `/run-tests`, `/events/{tipo}` | tutor-service |
| Ejecución | `POST /executions`, `GET /executions/{id}` (solo Java) | execution-service |
| Clasificación | `POST /classify_episode/{id}`, `GET /classifications/{id}` | classifier-service |
| Entregas | `/entregas`, `/entregas/{id}`, `/entregas/{id}/ejercicio/{orden}`, `/entregas/{id}/submit`, `/entregas/{id}/calificacion`, `/entregas/{id}/artefacto` | evaluation-service |
| Errores de la plataforma | `POST /pedidos-ayuda`, `GET /pedidos-ayuda/mios` | evaluation-service |
| Progreso | `/analytics/student/me/episodes`, `/analytics/student/me/alerts`, `/analytics/student/me/cii-evolution-longitudinal`, `/analytics/student/me/reflections` | analytics-service |
| Auditoría | `POST /audit/episodes/{id}/verify` | ctr-service (alias) |
| Instrumentos | `/instrumentos/{pretest-autoeficacia,cuestionario-ia,transferencia}` (`/catalogo`, `/me`) | academic-service |

## 6. Gotchas

- **El `x-user-id` del `vite.config.ts` no es el que se usa**: el interceptor siempre manda `x-user-id` y el proxy solo completa los headers que faltan. La identidad de desarrollo es `DEV_STUDENT_UUID` en `src/auth.ts`; para probar con otro alumno del seed, se cambia ahí.
- **El `<Outlet/>` de `__root.tsx` no puede cambiar de lugar según la ruta**: si lo hace, la página que se va se vuelve a montar (el episodio reescribía `active-episode-id` y la home lo reabría en bucle). Lo fija `tests/Hu035bSalidaEpisodio.test.tsx`.
- **Fechas del campus**: las fechas `YYYY-MM-DD` se comparan y formatean como texto (`lib/fechaCampus.ts`), nunca con `new Date`, que las corre un día.
- **HTML del docente**: bienvenida e introducciones se muestran con `HtmlAislado` de `@platform/ui`. En la app construida el recuadro carga `/aislado/marco.html`, que tiene su propia política de contenido. Nunca `dangerouslySetInnerHTML`.
- **Estado de un TP** (`lib/estadoTp.ts`): sale solo de la entrega. Abrir un episodio sin completar nada no lo pone «En curso».
- **Comparación de salidas**: el veredicto de cada caso sale de `packages/contracts/src/comparacionSalida.ts` y tiene que coincidir con el corrector del servidor (`tests/fixtures/paridad-salida.json`).
- **Pyodide depende de la red**: sin acceso al CDN no se puede ejecutar Python.
- **Tailwind v4** necesita el `@source` a `packages/ui` en `src/index.css`.
- **Tests y Monaco**: Vitest reemplaza `monaco-editor` por `tests/_monacoMock.ts`.

## 7. Cómo correrlo y testearlo

```bash
pnpm --filter @platform/web-student dev        # Vite en :5175
pnpm --filter @platform/web-student build
pnpm --filter @platform/web-student typecheck
pnpm --filter @platform/web-student lint
pnpm --filter @platform/web-student test       # vitest
# un archivo:
cd apps/web-student && pnpm test -- tests/Hu035Campus.test.tsx
```

Para datos de demo, ver los seeds en `CLAUDE.md` («Seeds para demos»).

## 8. Archivos clave

- `src/main.tsx` y `src/auth.ts`: Clerk, pseudónimo, interceptor, redirección del docente.
- `src/routes/__root.tsx` y `src/components/CampusShell.tsx`: layout y barra de cursos.
- `src/views/CursoView.tsx`, `src/views/UnidadView.tsx`, `src/routes/materia.$id.tsx`: campus y TP.
- `src/pages/EpisodePage.tsx`: el episodio.
- `src/components/CodeEditor.tsx`: editor, ejecución local y remota, pruebas.
- `src/lib/api.ts`: cliente HTTP.
- `src/lib/contextoEjercicio.ts`, `src/lib/entregaAlSalir.ts`, `src/lib/estadoTp.ts`, `src/lib/declaracionUnidad.ts`: reglas de navegación y estado.
- `src/utils/helpContent.tsx`: textos de ayuda.
