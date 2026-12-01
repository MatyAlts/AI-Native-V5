# Tasks — corregir-todo-ia

## 1. Mockup y aprobación

- [x] 1.1 Mockup de la entrega: el botón, la vista previa consolidada y el resumen con el estado por ejercicio, a 1440 y 390.
- [x] 1.2 Mockup del lote: el interruptor, la vista previa de la cola y el aviso de cuota.
- [x] 1.3 Aprobación de Neyén registrada en `design.md`.

## 2. Cola de disparos (hook)

- [x] 2.1 `useColaCorreccionIA`: encolar (entrega, ejercicios), como máximo 3 en vuelo, consulta cada 3 s con espera creciente y aviso al recibir 429.
- [x] 2.2 Tests: el tope de 3, el aviso ante un 429 y que el seguimiento se apague cuando todo termina.

## 3. Entrega

- [x] 3.1 Botón "Corregir todo con IA", vista previa consolidada (los tres estados por ejercicio, el costo y la cuota) y "Corregir los primeros K".
- [x] 3.2 El resumen muestra el estado por ejercicio y se actualiza con la cola.
- [x] 3.3 Tests de los escenarios del spec, incluido que no salga ningún pedido confirmado antes de Confirmar.

## 4. Lote

- [x] 4.1 Interruptor con vista previa de la cola, una entrega por delante y apagado ante un 429.
- [x] 4.2 Tests de los escenarios del lote.

## 5. Ayuda, verificación y cierre

- [x] 5.1 `helpContent.correcciones` y `correccionSugerida`: Corregir todo y el lote.
- [x] 5.2 Verificación visual contra el mockup en la app real, a 1440 y 390.
- [x] 5.3 vitest, tsc y biome del web-teacher.
