# Proposal

## Why

La lista de Correcciones del web-teacher no responde la pregunta que el docente se hace al entrar: **¿qué tengo que hacer yo?**

- Los rótulos son del sistema y no del docente: "Enviada" significa *pendiente de corregir* y "Devuelta" significa *la tiene el alumno*.
- "Todos" mezcla lo accionable con lo que no lo es.
- Los contadores de los filtros cuentan sólo lo que está cargado en pantalla. El filtro por estado es server-side, así que al elegir uno los demás contadores bajan a 0 (`CorreccionesView.tsx:266`).
- Todas las tarjetas se ven iguales y una calificada no muestra la nota.

Lo pidió Neyén el 01/12/2026, junto con la corrección con IA de toda una entrega, que va en un cambio aparte y se apoya en esta lista.

## What Changes

- **La lista se ordena en 4 secciones por lo que el docente tiene que hacer**, cada una con su color, su contador y un texto corto que explica qué significa:
  - *Pendiente a corregir* (`submitted`, con las re-entregas marcadas; la más vieja primero), con la marca como color.
  - *Correcciones devueltas para mejoras* (`returned`), en ámbar.
  - *Corregido* (`graded`, con la nota en la fila), en verde.
  - *Trabajos en proceso* (`draft`, con "x de y ejercicios hechos"), en gris.
- **Totales reales por sección**, calculados en el servidor y no sobre lo cargado. Nuevo endpoint `GET /api/v1/entregas/conteos`.
- **Filtro por trabajo práctico**: las 4 secciones, los totales y "Corregir en lote" cuentan sólo ese TP.
- **Filas compactas en lugar de la grilla de tarjetas.** Corregido y Trabajos en proceso arrancan cerradas. Cada sección muestra las primeras filas y el resto se carga a pedido.
- **"Corregir en lote" pasa al encabezado de Pendientes.**
- **Se quitan** los chips de filtro por estado ("Todos / En progreso / Enviada / Calificada / Devuelta") y el botón "Sólo re-entregas": las secciones los reemplazan, y las re-entregas se ven marcadas dentro de Pendientes. No es **BREAKING** para la API: el parámetro `reentrega` del listado se mantiene.

Mockup aprobado: `mockups/lista-secciones.html` (ver `mockups/README.md`).

## Capabilities

### New Capabilities

(ninguna)

### Modified Capabilities

- `correccion-grading`:
  - Se modifica el requisito *Grading view in web-teacher*: la lista pasa a 4 secciones, con totales reales y filtro por TP.
  - Se agrega el requisito de los totales por estado de las entregas que el docente puede ver.

## Impact

- **Backend:** `apps/evaluation-service/src/evaluation_service/routes/entregas.py`. Lleva un endpoint nuevo, de lectura, y el armado de las condiciones de alcance (tenant, comisiones del docente, `deleted_at`) pasa a una función compartida con `list_entregas`, para que los totales y el listado no puedan divergir. No hay migración ni evento CTR.
- **API gateway:** no cambia. `/api/v1/entregas` ya está en el `ROUTE_MAP`.
- **Frontend:**
  - `apps/web-teacher/src/views/CorreccionesView.tsx`: el componente de la lista.
  - `apps/web-teacher/src/lib/api.ts`: el cliente de los totales.
  - `apps/web-teacher/src/utils/helpContent.tsx`: el texto de ayuda de la página.
- **Tour de onboarding:** hoy apunta a `data-tour="correcciones:filtros"`, que desaparece. Hay que reubicarlo.
- **Sin impacto** en el CTR, el classifier, la reproducibilidad, ni en la vista del alumno.
