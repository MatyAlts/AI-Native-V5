# Proposal — corregir-todo-ia

## Why

Para corregir una entrega con IA, hoy el docente despliega cada ejercicio, aprieta "Corregir con IA", lee la vista previa y confirma, una vez por ejercicio. En un TP de 5 ejercicios son 10 clics y 5 desplegables, y el resumen con la nota sugerida no se actualiza hasta que todos esos paneles estuvieron abiertos. En el lote se repite lo mismo en cada entrega. Neyén pidió el 01/12/2026 un botón que corrija todos los ejercicios de una entrega y, si se puede, que funcione en lote.

## What Changes

- **"Corregir todo con IA" en la entrega.** Un solo botón arriba del resumen de la IA. Abre **una** vista previa con todos los ejercicios:
  - cuáles se van a corregir;
  - cuáles ya están corregidos con el mismo código y la misma rúbrica, que se omiten y no se pagan;
  - cuáles no se pueden corregir y por qué;
  - cuántas correcciones gasta y cuántas quedan en la cuota del día.

  Con **un** "Confirmar" se disparan.
- **Resultados a la vista.** El resumen muestra el estado de cada ejercicio (en cola, corrigiendo, listo, falló) y se actualiza solo, sin desplegar los ejercicios.
- **Lote "una entrega por delante".** En "Corregir en lote" se agrega la opción "Corregir con IA cada entrega", con una vista previa del costo de toda la cola. Con la opción prendida, la IA corrige la entrega que está en pantalla. Cuando ésta ya no tiene correcciones por salir, corrige la siguiente mientras el docente revisa. **Nunca se lanza la cola entera de una vez.**
- **Sin cambios de backend.** Cada ejercicio sigue siendo un `POST /entregas/{id}/correccion-ia` con `ejercicio_orden` obligatorio y `confirmado: true`, con la misma idempotencia y la misma cuota.

### Qué cambia respecto de `correccion-activeia`

El spec de ese change dice: *"A teacher who wants to correct every exercise makes N requests and sees N previews."* Los N pedidos se mantienen. Lo que cambia es que las N vistas previas se muestran juntas en una sola, con el costo sumado, y se confirman con una sola acción explícita. Sigue sin existir un "corregir todo" por defecto en la API.

## Capabilities

### New Capabilities

- `correccion-asistida-por-entrega`: disparo y seguimiento de la corrección con IA de todos los ejercicios de una entrega, y su uso dentro del lote.

### Modified Capabilities

Ninguna. `activeia-correccion` todavía no está archivada en `openspec/specs/`, y su contrato de API no cambia.

## Impact

- **web-teacher:**
  - `views/CorreccionesView.tsx`, en `GradingFormView` y `BatchGradingView`;
  - `components/ResumenCorreccionIA.tsx`;
  - un hook nuevo para la cola de disparos.
- **Backend:** ninguno. No cambia `evaluation-service` ni el gateway.
- **Costo:** igual por ejercicio. El lote puede gastar más cuota que antes porque se usa más fácil; por eso la vista previa de la cola muestra el total y lo que queda.
