# Tasks

Criterio de aceptación visual: el mockup aprobado `mockups/lista-secciones.html` y sus capturas en `mockups/previews/` (design system revisión 1).

## 1. Backend: alcance compartido y totales por estado

- [x] 1.1 Extraer de `list_entregas` (`evaluation-service/routes/entregas.py`) una función que arme las condiciones de alcance: degradación sin comisiones, `IN` de comisiones, rama del alumno y `deleted_at`. `list_entregas` la usa sin cambiar su comportamiento. Verificación: los tests existentes del listado (`tests/integration/test_listado_reentregas_db.py` y los unit de entregas) siguen en verde sin tocarlos.
- [x] 1.2 Agregar `GET /api/v1/entregas/conteos?comision_id&tarea_practica_id`, declarado antes de `/{entrega_id}`, que devuelva `{draft, submitted, graded, returned, reentregas}` con un `GROUP BY` sobre la función de 1.1 y la misma expresión `es_reentrega`. Verificación: tests de integración contra Postgres real con los 4 escenarios de la spec (totales de la comisión propia, filtro por TP, comisión ajena en 0, borradas no cuentan).
- [x] 1.3 Test de equivalencia: para una comisión sembrada con entregas en los 4 estados, cada total de `/conteos` es igual al largo de `GET /entregas?estado=X` (pidiendo todas las páginas). Verificación: el test falla si se cambia una condición en una sola de las dos rutas (probarlo una vez a mano y dejarlo escrito en el docstring).
- [x] 1.4 Documentar el endpoint en `docs/servicios/evaluation-service.md`. Verificación: el `curl` documentado responde en local con el gateway levantado.

## 2. Frontend: datos de la lista

- [x] 2.1 Agregar `entregasDocenteApi.conteos(...)` y su tipo en `web-teacher/src/lib/api.ts`. Verificación: test unitario con fetch mockeado que afirma la URL y el parseo.
- [x] 2.2 En `EntregasListView`, reemplazar la consulta única por una por sección (D2): Corregido y En proceso con `enabled` atado a si están abiertas, Pendientes con `limit=200` y la de totales con `["entregas-conteos", comisionId, tpFilter]`. Verificación: test de la vista que afirma que, al cargar, no sale ningún pedido de `estado=graded` ni de `estado=draft`, y que sí salen al abrir esas secciones.

## 3. Frontend: secciones según el mockup

- [x] 3.1 Armar las 4 secciones con su color, ícono, total y texto de ayuda, y Corregido y En proceso cerradas al inicio, como en el mockup. Verificación: test que afirma el orden, los 4 textos de ayuda literales de la spec y qué secciones arrancan abiertas.
- [x] 3.2 Armar las filas por sección: fecha de entrega y marca de re-entrega en Pendientes (de la más vieja a la más nueva), ejercicios a rehacer y nota anterior en Devueltas, nota en Corregido y "x de y ejercicios hechos" en En proceso. Verificación: tests con los 3 escenarios de *Contenido de cada sección*.
- [x] 3.3 Mostrar 5 filas por sección y "Ver las N restantes" con N calculado del total (D3). Verificación: test con un total de 60 y 5 filas cargadas que muestra "Ver las 55 restantes" y pide la página siguiente.
- [x] 3.4 Agregar el resumen de arriba con los 4 totales, que llevan a su sección y la abren. Verificación: test que toca "Corregido" y afirma que la sección queda abierta.
- [x] 3.5 Restyle del selector de TP (HU-012) según el mockup, con el aviso "Mostrando sólo…" y "Ver todos los TPs", el texto vacío por sección y los totales respetando el TP. Verificación: tests con los 2 escenarios de *Filtro por trabajo práctico*. El test existente de HU-012 sigue en verde.
- [x] 3.6 Mover "Corregir en lote" al encabezado de Pendientes, con su cola desde la sección y oculto sin pendientes. Verificación: el test existente de la cola sigue en verde, más uno nuevo sin pendientes.
- [x] 3.7 Quitar los chips de estado y el botón "Sólo re-entregas". Ajustar o eliminar los tests que los ejercitaban (`CorreccionesReentregas.test.tsx`, `CorreccionesView.test.tsx`), justificando cada uno en el commit. Verificación: `pnpm test` del web-teacher en verde.
- [x] 3.8 Búsqueda por alumno: mientras hay texto, las secciones abiertas cargan todas sus páginas (tope de 200) y filtran, con el texto de alcance (Risks de `design.md`). Verificación: test que busca un alumno que está en la página 2 de Corregido y lo encuentra.

## 4. Frontend: ayuda y tour

- [x] 4.1 Actualizar `helpContent.correcciones` para describir las 4 secciones, los totales y el filtro por TP, sin tildes según la regla del archivo. Verificación: revisión del texto renderizado en el modal.
- [x] 4.2 Reubicar el paso del tour de `correcciones:filtros` a `correcciones:secciones` en `tour/vistas.tsx` y mantener `correcciones:lista` y `correcciones:lote`. Verificación: el test del tour (si existe) en verde, y recorrido manual en el navegador sin pasos huérfanos.

## 5. Verificación de punta a punta

- [x] 5.1 Levantar el stack en local (receta de `levantar-pr-en-worktree`) con una comisión que tenga entregas en los 4 estados y en 2 TPs. Capturar a 390 y 1440 px en `mockups/verify/` y compararlas con el mockup aprobado. Las diferencias se reportan como blocker, major o minor. Verificación: capturas guardadas y `Visual verify:` registrado en `design.md`.
- [x] 5.2 Revisar en el navegador los totales contra la base: los 4 números iguales a un `SELECT estado, count(*)` de la comisión, con y sin filtro por TP. Sin errores en consola ni pedidos fallidos. Verificación: salida del SQL y capturas anotadas en el handoff.
- [x] 5.3 Suites: `uv run pytest apps/evaluation-service` y `pnpm test` del web-teacher, más `ruff`, `biome` y `tsc`. Verificación: salida en verde. Si hay rojos ambientales, se distinguen contra `origin/main` (memoria `rojos-python-ambientales`).

## Workflow follow-up

- Abrir el PR contra `main` desde `feat/correcciones-lista-secciones`. El merge lo hace Neyén.
- Deploy manual por EasyPanel: primero evaluation-service y después web-teacher.
- Archivar el change una vez verificado en prod.
- Siguiente cambio: "Corregir todo con IA" en la vista de una entrega.
