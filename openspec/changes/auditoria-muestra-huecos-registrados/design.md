# Design

## Decisiones

- **Manda `estado_cadena`**, no `valid`. Una respuesta sin `estado_cadena` (servicio viejo) se trata como hoy: `valid` verdadero es íntegra y falso es inválida.
- **Ámbar, no rojo:** con huecos registrados los eventos guardados encadenan bien; lo que falta está explicado. No es el mismo hecho que una cadena inválida y no lleva el mismo color.
- **La causa se muestra tal cual la devuelve la API** (el rótulo corto). El texto interno del error no llega al navegador.
- **Aclaración fija:** la traza está incompleta por una falla de la plataforma, no hay adulteración, y un episodio así se cierra sin constancia externa.
- **Lista acotada:** la API ya limita los seq listados; si faltan más de los que vienen detallados, la tarjeta dice cuántos faltan en total.
- **Panel de administración sin tildes**, como el resto de esa página. El panel docente va con tildes.

## UI Mockups

- Design system revision: 1
- Decision: yes (2026-12-28)
- Mockups: `openspec/changes/auditoria-muestra-huecos-registrados/mockups/`
  - tarjeta de resultado de Auditoría en los tres estados;
  - línea de verificación de la línea de tiempo del episodio en los tres estados.
- Approval: approved (2026-12-28, by user: aprobación dada de antemano en la instrucción de trabajo autónomo de la noche del 27/12; el usuario todavía no vio este mockup)
- Preview: rendered (2026-12-28, mockups/previews/desktop-1440.png y movil-390.png)
- Visual verify: passed (2026-12-28) — en navegador real, con los dos paneles servidos por Vite y la API simulada (sin backend). A 1440×900, sin diferencias con el mockup: tarjeta de Auditoría en los tres estados y línea de verificación del docente con huecos registrados (está dentro de «Datos técnicos», como el botón). Los estados íntegra e inválida conservan además las filas «Cadena valida» e «integrity_compromised» que ya tenían. A 390×844 no se pudo comparar: los dos paneles tienen la barra lateral de ancho fijo y el contenido queda en una columna de pocos píxeles; es anterior a este cambio y no se tocó. Sin errores de página. Capturas en `mockups/verify/` (los `.png` no se versionan). Sin verificar contra el backend real.
