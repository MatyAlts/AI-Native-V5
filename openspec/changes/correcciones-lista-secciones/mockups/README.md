# Mockups — correcciones-lista-secciones

Design system: revisión 1 (`design-system/README.md`)
Approval: approved (2026-12-01, by user)
Preview: rendered (2026-12-01; Chrome headless, 1440×1250 y 390 px de ancho dentro de un iframe)

## Pantallas

| Archivo | Qué muestra | Capturas |
|---|---|---|
| `lista-secciones.html` | Lista de Correcciones de una comisión con las 4 secciones: Pendiente a corregir y Devueltas abiertas, Corregido y En proceso cerradas | `previews/lista-secciones-1440.png`, `previews/lista-secciones-390.png` |
| `lista-secciones.html?tp=TP-04` | Filtro por TP activo: las 4 secciones, sus números y "Corregir en lote" cuentan sólo ese TP; una sección vacía dice "No hay trabajos de este TP en esta sección" | `previews/lista-secciones-filtro-tp04-1440.png`, `previews/lista-secciones-filtro-tp04-390.png` |

## Decisiones de diseño a confirmar

1. **Filas en lugar de tarjetas.** Una comisión tiene ~40 trabajos. La grilla de 3 tarjetas obliga a scrollear mucho, y `PRODUCT.md` pide lista cuando hay más de 20 elementos.
2. **Corregido y Trabajos en proceso arrancan cerradas**, porque no piden acción. Las otras dos, abiertas.
3. **Desaparece el botón "Sólo re-entregas".** Las re-entregas se ven marcadas dentro de *Pendiente a corregir*.
4. **"Corregir en lote" pasa al encabezado de Pendientes**, que es donde tiene sentido.
5. **Filtro por TP** (pedido de Neyén, 01/12). Achica la lista sin perder la vista de las 4 secciones. El backend ya filtra por `tarea_practica_id`; los totales por sección tienen que respetar ese filtro.

## Datos sin verificar

- "3 de 5 ejercicios hechos" en *Trabajos en proceso*: sale de `ejercicio_estados`, pero falta confirmar que el listado traiga el total de ejercicios del TP.
- Los cuatro totales de arriba necesitan que el backend los calcule (hoy no lo hace: `evaluation-service/routes/entregas.py:150`).

## Cómo abrirlo

Abrir `lista-secciones.html` en el navegador (doble clic). Usa `design-system/tokens.css` y no necesita servidor ni internet.
