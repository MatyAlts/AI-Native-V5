# Proposal

## Why

En la corrección, cada ejercicio muestra «x de y pruebas». Ese número es el que informó el navegador del alumno al cerrar el ejercicio. Desde el ADR-066 el servidor vuelve a correr el código entregado contra todos los casos y la API ya devuelve cuál de los dos conteos vale (`pruebas_vigentes`, con su origen). La pantalla del docente todavía muestra el declarado, sin decir de dónde sale.

## What Changes

- La pastilla de pruebas de cada ejercicio muestra el conteo vigente. Con verificación del servidor lleva un tilde y los colores de siempre; sin verificación queda neutra y dice «sin verificar» (o «verificando» mientras el servidor no terminó).
- Con el ejercicio abierto, un recuadro «Pruebas» muestra los dos números (servidor y navegador del alumno) y, si no hubo verificación, el motivo en lenguaje llano.
- Sin cambios de backend ni de contrato: los datos ya llegan en `EntregaOut`.

## Capabilities

### New Capabilities
- `origen-del-conteo-de-pruebas`: cómo muestra el panel docente el conteo de pruebas de un ejercicio entregado según su origen.

### Modified Capabilities
<!-- Ninguna. -->

## Impact

- `apps/web-teacher`: `views/CorreccionesView.tsx`, `utils/estadoEjercicio.ts`, `lib/api.ts` (tipos), `utils/helpContent.tsx` (ayuda de Correcciones), tests.
- Sin migración, sin cambios en evaluation-service.
