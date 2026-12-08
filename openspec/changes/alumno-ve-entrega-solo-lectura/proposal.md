# Proposal

## Why

Cuando el alumno cierra un ejercicio, entrega el TP o el docente le reabre un ejercicio, ya no tiene forma de volver a ver lo que hizo: ni la consigna, ni su código, ni la conversación con el tutor. Lo único que puede hacer es bajar el archivo (`.psc`/`.py`/`.java`, change `alumno-descarga-episodio`), y solo mientras el ejercicio figura completado. Lo marcó la revisión de la comisión Test del Pre (07/12/2026, P5) y ya lo había pedido un alumno el 08/10/2026 («que no se borre la conversación cuando se reabre un ejercicio»). El hueco es de interfaz, no de datos:

- El tutor-service ya devuelve un episodio cerrado a su dueño, en modo lectura (`GET /api/v1/episodes/{id}`, sin emitir eventos). Lo que lo impide es el front: `EpisodePage` expulsa al alumno cuando el episodio está `closed`.
- Al reabrir el ejercicio y abrir un episodio nuevo, `ejercicio_estados[].episode_id` se pisa y el episodio anterior queda sin ninguna referencia desde la entrega.

## What Changes

- **Vista de solo lectura de un episodio cerrado propio** en el web-student: la consigna del ejercicio, el último código y la conversación con el tutor, en una ruta nueva (`/episodio/$id/lectura`). No reabre el episodio, no escribe en el CTR, no le cambia el contexto al tutor y no toca el clasificador. Sin editor editable, sin chat, sin Ejecutar ni Probar.
- **Botón «Ver lo que hiciste»** en cada ejercicio con al menos un episodio cerrado:
  - en la lista de ejercicios del TP (`ExerciseListView`), al lado de la descarga;
  - en el detalle de la nota (`GradeDetailView`), una vez entregado o calificado.
- **Historial de intentos en la entrega**: cuando `mark_ejercicio_completado` pisa el `episode_id` de un ejercicio, el anterior pasa a `ejercicio_estados[].episodios_anteriores` (lista, en orden). JSONB, sin migración. Con eso, el alumno ve también los intentos de antes de una reapertura («Intento 1», «Intento 2»).
- La descarga del change `alumno-descarga-episodio` queda como está.

## Capabilities

### New Capabilities
- `student-episode-review`: el alumno puede mirar, en solo lectura, sus episodios cerrados (consigna, código final y conversación), también los de intentos anteriores a una reapertura, sin efectos sobre el CTR, el tutor ni la clasificación.

### Modified Capabilities
<!-- Ninguna: `student-exercise-flow` no cambia de requisitos (el ejercicio completado sigue sin poder reabrirse desde el alumno); la vista es aparte. -->

## Impact

- **web-student**: ruta nueva `routes/episodio.$id.lectura.tsx` y una vista de lectura; botones en `components/ExerciseListView.tsx` y `components/GradeDetailView.tsx`; `lib/api.ts` (tipo de `ejercicio_estados` con `episodios_anteriores`).
- **evaluation-service**: `routes/entregas.py::mark_ejercicio_completado` guarda el `episode_id` anterior en `episodios_anteriores` antes de pisarlo; el schema de salida de la entrega lo expone. Sin migración (JSONB).
- **tutor-service**: sin cambios de código; se usa `GET /api/v1/episodes/{id}` tal cual (gate dueño + tenant).
- **CTR, classifier, governance, prompt del tutor**: sin cambios. La vista solo lee.
- **Datos viejos**: las entregas anteriores a este change no tienen `episodios_anteriores`; para ellas solo se ve el último intento. Los intentos ya pisados no se recuperan (fuera de alcance).
