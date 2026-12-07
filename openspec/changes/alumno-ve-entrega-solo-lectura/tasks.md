# Tasks

## 0. Mockup (gate de diseño)

- [x] 0.1 Mockup HTML en `mockups/`: botón «Ver lo que hiciste» (lista de ejercicios y nota), vista de lectura con consigna + código + conversación, pestañas de intentos, estado «No encontramos ese ejercicio». Capturas 390×844 y 1440×900.
- [ ] 0.2 Aprobación de Neyén registrada en `design.md` (`Approval: approved`) antes de seguir.

## 1. Historial de intentos (evaluation-service)

- [ ] 1.1 Test de integración: reabrir un ejercicio, marcarlo con un `episode_id` nuevo y releer la entrega de la base → `episodios_anteriores == [viejo]`; volver a marcar con el mismo id no duplica.
- [ ] 1.2 `mark_ejercicio_completado`: antes de pisar `episode_id`, agregar el anterior a `episodios_anteriores` (sobre el `deepcopy`, sin duplicados).
- [ ] 1.3 Exponer `episodios_anteriores: list[UUID] = []` en el schema de salida de la entrega; test de schema con entregas sin el campo.

## 2. Vista de lectura (web-student)

- [ ] 2.1 Test de aceptación: la vista muestra consigna, código y mensajes en orden; no hay input de chat ni Ejecutar/Probar; un `fetch` espía no registra ningún `POST`/`PATCH`/`PUT`.
- [ ] 2.2 Test: episodio abierto redirige al episodio en curso; 403/404 muestra «No encontramos ese ejercicio».
- [ ] 2.3 Ruta `/episodio/$id/lectura` y componente `EpisodioLectura` (solo `GET /api/v1/episodes/{id}` y la consigna del ejercicio); quita etiquetas internas con `lib/etiquetasTutor.ts`.
- [ ] 2.4 `mostrarBarraCursos`: la vista de lectura lleva barra; el episodio en curso sigue sin barra (actualizar `Hu035bSalidaEpisodio` si hace falta).
- [ ] 2.5 Pestañas «Intento 1…N» a partir de `episodios_anteriores` + `episode_id`.

## 3. Accesos

- [ ] 3.1 «Ver lo que hiciste» en `ExerciseListView` (con `episode_id` o `episodios_anteriores`), al lado de la descarga; test.
- [ ] 3.2 «Ver lo que hiciste» en `GradeDetailView` por ejercicio; test.
- [ ] 3.3 Entrada en `helpContent` del alumno explicando la vista.

## 4. Verificación

- [ ] 4.1 Suites: evaluation-service (unit + integración), web-student vitest, tsc, biome.
- [ ] 4.2 Verificación visual contra el mockup aprobado (390 y 1440), con capturas en `mockups/verify/`.
- [ ] 4.3 Comprobar en local que abrir la vista no agrega eventos a la cadena del episodio (conteo y último `chain_hash` antes/después).
