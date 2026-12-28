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
- Approval: approved (2026-12-28, by user: aprobación dada de antemano en la instrucción de trabajo autónomo de la noche del 27/12; el usuario todavía no vio este mockup)
- Preview: rendered (2026-12-28, mockups/previews/desktop-1440.png y movil-390.png)
- Visual verify: passed (2026-12-28) — en navegador real, con el panel servido por Vite y la API simulada (sin backend). A 1440×900, sin diferencias con el mockup: la pastilla en sus seis estados y el recuadro «Pruebas» con y sin verificación. A 390×844 no se pudo comparar: el panel docente tiene la barra lateral de ancho fijo y a ese ancho la columna de contenido mide unos 86 px; es anterior a este cambio y no se tocó. Sin errores de consola. Capturas en `mockups/verify/` (los `.png` no se versionan). Sin verificar contra el backend real.
