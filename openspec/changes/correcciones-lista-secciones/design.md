# Design

## Context

Ver `proposal.md` (Why). Estado actual de `main` (`f6a88ca`), que es la base de este cambio:

- **El listado** (`GET /api/v1/entregas`, `evaluation-service/routes/entregas.py:150`) pagina por cursor sobre `id` ASC, con `limit` 50 por defecto y 200 como tope. Filtra por `estado`, `tarea_practica_id`, `reentrega` y `comision_id`. Además aísla por las comisiones del docente (`usuarios_comision`) y **esconde los `draft` cuando no se pide un estado**: por eso hoy, en "Todos", "En progreso" cuenta 0.
- **La vista** (`web-teacher/src/views/CorreccionesView.tsx`, `EntregasListView`) hace **una sola** `useInfiniteQuery` con el filtro de estado elegido, y cuenta los chips sobre lo cargado (`:308`).
- **El filtro por TP ya existe** (HU-012, #144): es server-side, se descarta al cambiar de comisión y la cola de "Corregir en lote" lo hereda. Este cambio lo **reusa**: le cambia el estilo y hace que los totales lo respeten.
- **El borrador nace con un estado por cada ejercicio del TP** (`entregas.py:101`), así que `ejercicio_estados` alcanza para "x de y hechos".
- **Nada invalida la caché al volver de calificar.** La lista se vuelve a montar y TanStack Query refresca porque el dato está *stale* (`staleTime` 0 por defecto).

## Goals / Non-Goals

**Goals:**
- Que los totales sean **exactamente** los del listado: mismo alcance y mismos filtros, por construcción y no por disciplina.
- No pedir datos de secciones que el docente no abrió.

**Non-Goals:**
- Búsqueda por alumno en el servidor. Sigue siendo client-side sobre lo cargado, como hoy (FR-5).
- Orden por `submitted_at` en el servidor (ver D4).
- La corrección con IA de toda una entrega: es el cambio siguiente.
- Actualizar `DESIGN.md`: queda anotado en `design-system/README.md`.

## Decisions

### D1. Los totales salen de un endpoint nuevo que comparte el alcance con el listado

`GET /api/v1/entregas/conteos?comision_id&tarea_practica_id` devuelve `{draft, submitted, graded, returned, reentregas}` en **una** consulta `GROUP BY estado`, más un `COUNT` de re-entregas con la misma expresión `es_reentrega` del listado.

Las condiciones de alcance se arman hoy dentro de `list_entregas`: degradación del rol sin comisiones, `IN` de comisiones, rama del alumno y `deleted_at`. Esas condiciones **se extraen a una función** que usan los dos endpoints. El alcance es la parte sensible: si se copia, el día que alguien endurezca una rama, la otra queda contando entregas que el listado ya no muestra. Ese es el caso del 02/10, documentado en el propio archivo.

- **Alternativa descartada: agregar `meta.totales` al listado.** Mezcla una respuesta paginada con un agregado de toda la comisión, y obligaría a pedir una página para conocer los totales.
- **Alternativa descartada: contar en el cliente cargando todo.** Son 4 consultas de hasta 200 filas cada una sólo para mostrar números, y con más de 200 vuelve a mentir.

**La ruta se declara antes de `/{entrega_id}`.** Si no, FastAPI intenta parsear `conteos` como UUID y responde 422.

**El conteo de `draft` no lleva la regla "ocultar borradores".** Esa regla sólo aplica al listado sin estado. Acá se cuenta cada estado como si se lo hubiera pedido explícitamente, que es justo lo que hace la sección "Trabajos en proceso".

### D2. Una consulta por sección, y las secciones cerradas no piden nada

Cuatro `useInfiniteQuery`, cada una con su `estado` fijo, el `tarea_practica_id` y una clave propia (`["entregas-docente", comisionId, estado, tpFilter]`). Las de Corregido y En proceso llevan `enabled: abierta`: no consultan hasta que el docente las abre. La de los totales es una `useQuery` con clave `["entregas-conteos", comisionId, tpFilter]`.

- **Alternativa descartada: una sola consulta sin estado, partida en el cliente.** El listado sin estado esconde los `draft`, y la paginación por `id` mezcla estados: una página podría traer 50 corregidas y ninguna pendiente.

### D3. Mostrar 5 filas y cargar el resto a pedido

Cada sección muestra las primeras 5 filas cargadas. "Ver las N restantes" (con N = total − filas mostradas) primero muestra todas las ya cargadas y, si faltan, pide la página siguiente. El total sale siempre de D1, nunca de las filas.

### D4. Pendientes: hasta 200 por página, ordenadas en el cliente

La sección Pendientes pide con `limit=200` y ordena por `submitted_at` ascendente en el cliente, igual que la cola de hoy (`:338`). La cola de "Corregir en lote" sale de esas filas y respeta el TP y la búsqueda.

- **Alternativa descartada: ordenar en el servidor por `submitted_at`.** Exige pasar el cursor a uno compuesto `(submitted_at, id)` y cambia un contrato que hoy usan el alumno y el docente. No se justifica mientras una comisión no tenga más de 200 trabajos pendientes a la vez.

### D5. Se quitan los chips de estado y "Sólo re-entregas" de la UI, no de la API

Los parámetros `estado` y `reentrega` del listado se quedan: los usa D2, y `reentrega` puede usarlo cualquier cliente. La marca de re-entrega ya viene en cada fila (`es_reentrega`, `ejercicio_estados`; #129).

### D6. El tour se reubica

El paso anclado a `correcciones:filtros` (`tour/vistas.tsx:316`) pasa a anclarse al resumen de las 4 secciones (`correcciones:secciones`), con un texto nuevo. `correcciones:lista` y `correcciones:lote` se mantienen sobre el contenedor de las secciones y el botón del encabezado de Pendientes.

### D7. Colores y textos

- **Colores:** salen de los tokens existentes (`--color-accent-brand*`, `--color-warning*`, `--color-success*`, `--color-neutral`). No se agregan tokens.
- **Color más forma:** cada sección lleva un ícono además del color (regla *Color-Plus-Form* de `DESIGN.md`).
- **Textos de ayuda:** son los del mockup aprobado y van en el código del componente, no en `helpContent.tsx`, porque son rótulos visibles y no el modal de ayuda. El modal `helpContent.correcciones` se actualiza para describir las secciones.

## Risks / Trade-offs

- [Una comisión con más de 200 pendientes a la vez] → El orden "de la más vieja a la más nueva" vale dentro de lo cargado y "Ver las N restantes" agrega al final. Queda escrito en el código. Si pasa, se resuelve con el cursor compuesto de D4.
- [La búsqueda sólo alcanza lo cargado: con 22 corregidas y 5 cargadas, buscar "Pérez" puede no encontrarla] → Mientras haya una búsqueda activa, las secciones abiertas cargan todas sus páginas (con tope de 200 por sección) antes de filtrar, y el texto aclara el alcance, como hoy. Las cerradas no se tocan.
- [Los totales y las filas se piden por separado, así que se puede calificar algo entre una consulta y la otra] → Al volver a la lista se refrescan las dos consultas (*stale* al montar). La diferencia dura hasta el próximo refresco y no afecta ninguna nota.
- [Cuatro consultas en vez de una] → Las dos secciones cerradas no consultan hasta abrirse, y los totales son un `GROUP BY` sobre una tabla con índice por comisión.

## Migration Plan

No hay migración de datos. El backend se puede deployar antes que el frontend: el endpoint es nuevo y no cambia el listado. Para volver atrás alcanza con revertir el frontend.

## UI Mockups

- Design system revision: 1
- Decision: yes (2026-12-01)
- Mockups: `openspec/changes/correcciones-lista-secciones/mockups/` (`lista-secciones.html`, `README.md`)
- Approval: approved (2026-12-01, by user)
- Preview: rendered (2026-12-01; `mockups/previews/lista-secciones-1440.png`, `-390.png`, `-filtro-tp04-1440.png`, `-filtro-tp04-390.png`)
- Visual verify: differences (2026-12-01; `mockups/verify/`). Solo quedan diferencias menores.

### Verificación visual (2026-12-01)

App real en local: gateway, academic-service, evaluation-service y web-teacher, sobre Postgres con una comisión con entregas en los 4 estados y en 3 TPs. Capturas a 1440 y 390 en `mockups/verify/`: `lista`, `lista-abiertas`, `lista-filtro-tp`, `tour-paso-1..4` y `ayuda`. Pantallas revisadas: la lista con Pendientes y Devueltas abiertas, la lista con las cuatro abiertas, el filtro por un TP, el tour y el modal de ayuda.

- **Totales contra la base:** la pantalla muestra 5, 2, 1 y 5, igual que `SELECT estado, count(*)`. Con el filtro SMK-J4EED, la pantalla da 2, 0, 0 y 0, y el SQL da `submitted|2`.
- **Consola y red:** 0 errores de consola y 0 pedidos fallidos a `/api/`, en los dos tamaños.
- **Tour:** recorre los 4 pasos. Las anclas `correcciones:secciones`, `correcciones:lista` y `correcciones:lote` existen, y `correcciones:filtros` ya no.
- **Diferencias corregidas durante la verificación:**
  - **major:** el tinte del encabezado de cada sección y los botones "Corregir" y "Ver" con su estilo;
  - **major, en 390:** el lote aplastaba el título;
  - **minor:** la hora pasó a 24 h y el selector de TP se desbordaba.
- **Diferencias que quedan, todas minor:**
  - Las devueltas no dicen "devuelta 27/11": el servidor no guarda la fecha de devolución, y `updated_at` no sirve porque cambia cuando el alumno edita.
  - Los anchos de columna son levemente distintos.
  - "rehízo" lleva tilde; el texto del mockup decía "rehizo".
- **Fuera de este cambio, y ya existía:** en 390 px el marco del panel no se adapta. La barra lateral no colapsa sola y la barra superior lleva el documento a 705–733 px; pasa igual en Trabajos Prácticos. Las capturas de 390 se tomaron con la barra colapsada a mano.
