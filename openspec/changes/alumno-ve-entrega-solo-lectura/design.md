# Design

## Context

Ver `proposal.md` (Why) y `specs/student-episode-review/spec.md` (requisitos). Lo que condiciona el enfoque:

- `GET /api/v1/episodes/{id}` del tutor-service ya devuelve, al dueño y en su tenant, el estado reconstruido de un episodio cerrado: `estado`, `last_code_snapshot`, `messages`, `ejercicio_id`, `ejercicio_orden`. No emite eventos CTR (lo dice su docstring: «Si el episodio está `closed` igual se devuelve, en modo lectura»).
- `EpisodeView` (`pages/EpisodePage.tsx`, más de 1000 líneas) expulsa con `onExit` cuando el estado es `closed`, y además dispara efectos con escritura: `beforeunload` → `POST /abandoned`, latidos de lectura, ediciones. Reusarlo en modo lectura obliga a apagar cada uno de esos efectos.
- `ejercicio_estados` de la entrega es JSONB sin `MutableList`: toda mutación tiene que ir sobre un `deepcopy` (la trampa ya está documentada en `mark_ejercicio_completado`).
- La consigna del ejercicio sale del banco de ejercicios (`ejercicio_id`), que el web-student ya lee para abrir un ejercicio.

## Goals / Non-Goals

**Goals:**
- Una vista nueva y chica, sin efectos de escritura por construcción.
- Recuperar la referencia a los intentos anteriores desde la entrega, sin migración.

**Non-Goals:**
- Que el tutor «recuerde» la conversación vieja en un episodio nuevo. Le cambia el contexto al modelo y contamina la medición N4: es una decisión de tesis, no de interfaz.
- Recuperar los intentos que ya se pisaron antes de este cambio.
- Vista docente del episodio (ya existe en el panel docente).
- Mostrar notas personales, la clasificación N1–N4 o el veredicto al alumno.

## Decisions

1. **Vista nueva en vez de un «modo lectura» de `EpisodeView`.** Ruta `/episodio/$id/lectura` con un componente propio (`EpisodioLectura`) que solo hace `GET`.
   - *Alternativa:* agregar un `readOnly` a `EpisodeView`. Se descarta: hay que apagar a mano el `beforeunload` que emite `episodio_abandonado`, los latidos y el editor, y un efecto olvidado escribe en el CTR. En la vista nueva no hay nada que apagar.
   - La ruta queda bajo `/episodio`, así que hereda «sin barra de cursos». Para la vista de lectura se quiere la barra: `mostrarBarraCursos` se ajusta para dejar `/episodio/$id/lectura` con barra.
2. **Código en un bloque de solo lectura, sin Monaco.** `<pre>` con el resaltado que ya usa el chat para bloques de código. Monaco pesa y trae el portapapeles interno y los listeners de edición, que acá sobran.
3. **Historial en `ejercicio_estados[].episodios_anteriores`.** En `mark_ejercicio_completado`, si el `episode_id` nuevo es distinto del guardado y el guardado no es nulo, el guardado se agrega al final de `episodios_anteriores` (sin duplicados) antes de pisarlo. JSONB, sin migración, y el schema de salida lo expone como `list[UUID]` con default `[]`.
   - *Alternativa:* endpoint nuevo en analytics que liste los episodios del alumno por `(tarea_practica_id, ejercicio_id)`. Se descarta para este change: hoy `student/me/episodes` no trae `ejercicio_id`, implica tocar analytics y leer el CTR por alumno, y recupera también intentos pre-cambio. Queda anotado como mejora si hace falta.
4. **Consigna desde el ejercicio del banco**, con `ejercicio_id` que devuelve el estado del episodio. Para TP monolíticas (sin `ejercicio_id`), el enunciado de la TP.
5. **Acceso:** «Ver lo que hiciste» en `ExerciseListView` (al lado de la descarga, visible cuando el ejercicio tiene `episode_id` o `episodios_anteriores`) y en `GradeDetailView`. Con más de un intento, la vista muestra pestañas «Intento 1…N» (los anteriores en orden y el actual al final).

> **Ajuste durante la implementación (07/12/2026):** la ruta quedó como `/lectura/$episodeId?intentos=a,b,c` y no como `/episodio/$id/lectura`. Con TanStack file-based, `episodio.$id.lectura` sería hija de `/episodio/$id`, que no tiene `<Outlet/>`. Fuera de `/episodio`, la vista lleva la barra «Mis cursos» sin tocar `mostrarBarraCursos`. Los botones son `<a href>` con un callback opcional (`onVerIntentos`) para no exigirles un router a las vistas, que se testean sin él.

## Risks / Trade-offs

- [Un efecto de escritura se cuela en la vista] → La vista no importa `EpisodeView` ni los hooks del episodio. Un test de aceptación monta la vista con un `fetch` espía y falla si sale cualquier `POST`, `PATCH` o `PUT`.
- [`deepcopy` olvidado en el historial: el UPDATE no se emite y el intento se pierde en silencio] → Test de integración del evaluation-service que reabre, vuelve a marcar y relee la entrega de la base.
- [Episodio ajeno por URL] → El gate dueño + tenant ya está en el tutor-service. El front muestra «No encontramos ese ejercicio» ante 403/404 sin distinguir entre los dos.
- [Entregas viejas sin historial] → Se ve el último intento. Está declarado en la spec.

## Migration Plan

- Sin migraciones. Deploy de evaluation-service (historial) y web-student (vista). El orden da igual: sin el campo, el front muestra solo el último intento.
- Rollback: revertir el web-student esconde la vista. El campo `episodios_anteriores` queda en el JSONB sin que nadie lo lea, y no molesta.

## UI Mockups

- Design system revision: 1
- Decision: yes (2026-12-07)
- Mockups: `mockups/index.html`. Cubre el botón «Ver lo que hiciste» en la lista de ejercicios, la vista de lectura con dos intentos y «No encontramos ese ejercicio».
- Approval: approved (2026-12-07, by user)
- Preview: rendered (2026-12-07, `mockups/previews/escritorio-1440.png`, `mockups/previews/movil-390.png`)
