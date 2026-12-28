# Design

## Decisiones

- **Qué número manda:** `pruebas_vigentes` de la API. El panel no recalcula la regla (qué conteo gana la decide `origen_pruebas.con_origen` en el servidor).
- **Sin verificación no hay verde ni rojo:** el número declarado no se pinta como resultado. Pastilla neutra con borde punteado y la leyenda «sin verificar».
- **Que los dos números difieran no es una alerta:** el alumno prueba con los casos públicos y el servidor corre también los ocultos. El recuadro muestra los dos con su explicación, sin marcar la diferencia como problema.
- **Motivos:** los ocho motivos de `sin_verificar` se agrupan en cuatro textos (tabla del mockup). Ninguno se muestra como prueba fallada.
- **Entregas sin `pruebas_vigentes`** (respuestas viejas en caché, tests): se comportan como hoy, con el conteo declarado y la pastilla neutra.
- **Funciones puras** en `utils/estadoEjercicio.ts` (qué pastilla, qué texto), con sus tests; la vista solo dibuja.

## UI Mockups

- Design system revision: 1
- Decision: yes (2026-12-28)
- Mockups: `openspec/changes/correccion-muestra-pruebas-verificadas/mockups/`
  - la pastilla en sus seis estados (verificado con todas, verificado con fallas, no compila, sin verificar, verificando, sin conteo);
  - el recuadro «Pruebas» con el ejercicio abierto, con y sin verificación;
  - la tabla de textos por motivo.
- Approval: pending
- Preview: rendered (2026-12-28, mockups/previews/desktop-1440.png y movil-390.png)
