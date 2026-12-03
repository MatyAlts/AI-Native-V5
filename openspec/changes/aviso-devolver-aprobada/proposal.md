# Proposal — aviso-devolver-aprobada

## Why

"Pedir corrección" devuelve el trabajo al alumno para que rehaga ejercicios. Neyén definió el 01/12/2026 que sólo tiene sentido con una nota desaprobada. Pedírsela a alguien que aprobó suele ser un error de clic, y le cambia al alumno un trabajo cerrado por uno pendiente.

## What Changes

- La nota de aprobación es **6 sobre 10**, fija para todas las TPs. Es una constante del web-teacher; no se configura por TP.
- Si la entrega tiene nota de 6 o más, el modal "Pedir corrección" muestra un aviso: "Este trabajo está aprobado (nota N). Pedir corrección lo vuelve a dejar pendiente para el alumno." El botón pasa a decir "Pedir corrección igual".
- **No bloquea.** Decisión de Neyén: se avisa, pero se puede devolver igual. El backend no cambia.
- Con nota menor que 6, o sin nota, el modal queda como está.

## Capabilities

### New Capabilities

Ninguna.

### Modified Capabilities

- `correccion-grading`: se agrega el requisito del aviso al pedir corrección de un trabajo aprobado.

## Impact

Sólo `web-teacher/src/views/CorreccionesView.tsx`, en el modal "Pedir corrección", más su test. No cambia ni la API ni la base.
