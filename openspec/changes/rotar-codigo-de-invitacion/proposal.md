# Proposal

## Why

El código de invitación de una comisión se genera al crearla y no se puede cambiar. Si un código circula más de lo debido (un grupo que no corresponde, una captura de pantalla), sigue sirviendo para inscribirse: el docente no tiene cómo cortarlo.

## What Changes

- Ruta nueva `POST /api/v1/comisiones/{id}/invite-code/rotate`: genera un código nuevo y el anterior deja de servir. La pueden usar el staff de esa comisión y la supervisión. Queda en el registro de auditoría, sin los códigos.
- En la tarjeta de cada comisión del panel docente (Inicio), al lado del código, un botón para generar uno nuevo, con confirmación.
- Los alumnos ya inscriptos no se ven afectados.

## Capabilities

### New Capabilities
- `codigo-de-invitacion`: quién puede cambiar el código de invitación de una comisión y qué pasa con el anterior.

### Modified Capabilities
<!-- Ninguna. -->

## Impact

- `apps/academic-service`: `ComisionService.rotar_invite_code`, ruta en `routes/comisiones.py`, test de arquitectura de rutas.
- `apps/web-teacher`: `components/ComisionDelDocenteCard.tsx`, `views/HomeView.tsx`, `lib/api.ts`, `utils/helpContent.tsx`.
- Sin migración ni políticas de Casbin nuevas (usa `unidad:update`, como la bienvenida de la comisión).
