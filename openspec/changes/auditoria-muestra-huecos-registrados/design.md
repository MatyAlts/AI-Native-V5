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
- Approval: pending
- Preview: rendered (2026-12-28, mockups/previews/desktop-1440.png y movil-390.png)
