# Mockups — concurrencia de correcciones

Approval: approved (2026-12-14, by user)
Design system revision: 1

## Pantallas

Un solo archivo, `correccion-concurrencia.html`, con cuatro estados (barra oscura arriba, que no es parte de la app):

| Estado | Qué muestra |
|---|---|
| `?estado=presencia` | Cartel azul debajo de la cabecera de la entrega: otro docente la está corrigiendo. |
| `?estado=varios` | El mismo cartel con dos docentes. |
| `?estado=choque` | Diálogo al publicar cuando otro docente ya publicó: su nota contra la tuya, su devolución, y "Dejar su nota" / "Reemplazar con mi nota". |
| `?estado=choque-sin-email` | El mismo diálogo para una nota puesta antes de este cambio: dice "Otro docente" y la hora. |

`movil.html?estado=...` muestra lo mismo dentro de un iframe de 390 px (Chrome headless no baja de cierto ancho de ventana).

## Fuentes

- Formulario de corrección real: `apps/web-teacher/src/views/CorreccionesView.tsx` (cabecera de la entrega, pasos, "Publicás la nota", botón "Publicar nota").
- Tokens: `design-system/tokens.css` (revisión 1). Datos de ejemplo inventados (Martina Gómez, ana.perez@…).

## Cómo verlo

Abrir `correccion-concurrencia.html` en el navegador y usar la barra de arriba. Capturas en `previews/` (`<estado>-1440.png` y `<estado>-390.png`).

## Decisiones visuales a aprobar

- El cartel es informativo (azul de la marca), no de alerta: no frena nada.
- El diálogo usa el tono de advertencia (ámbar) en el ícono, y la acción principal es "Reemplazar con mi nota". En celular los botones se apilan con la principal arriba.
