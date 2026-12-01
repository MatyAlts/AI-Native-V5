# Design — aviso-devolver-aprobada

## Decisions

### D1 — Umbral 6, constante del frontend

`NOTA_APROBACION = 6` vive en `web-teacher/src/utils/` con un comentario que cita la decisión del 01/12/2026. En el sistema no existe un umbral de aprobación de TPs: el único "aprobado" es el estado de la cursada, en `inscripciones`.

**Alternativa descartada:** un campo por TP. Pedía migración y un campo más al crear la TP para una regla que hoy es única.

### D2 — Avisa y no bloquea

Decisión explícita de Neyén. Por eso el backend no rechaza: una regla que el servidor no hace cumplir no se escribe en el servidor.

### D3 — "Aprobada" es `nota_final >= 6`

La comparación es inclusiva: un 6 aprueba. La nota que se usa es la de la calificación vigente que muestra el formulario; si no hay nota, no hay aviso.

## UI Mockups

- Design system revision: 1
- Decision: yes (2026-12-01)
- Mockups: `../corregir-todo-ia/mockups/corregir-todo-ia.html`, pantalla 4. Comparte archivo con el change `corregir-todo-ia`.
- Approval: approved (2026-12-01, by user)
- Preview: rendered (2026-12-01, ../corregir-todo-ia/mockups/previews/)
- Visual verify: passed (2026-12-01; `../corregir-todo-ia/mockups/verify/pedir-aprobada-{1440,390}.png`). Con una entrega real de nota 9 el modal muestra "Este trabajo está aprobado (nota 9). Pedir corrección lo vuelve a dejar pendiente para el alumno." y el botón dice "Pedir corrección igual". No hay errores de consola ni pedidos fallidos.
