# Proposal

## Why

La política de contenido de los frontends hace que el navegador avise a Sentry cada vez que una página intenta cargar algo no permitido. El aviso lo arma el navegador y lleva la dirección completa de la página. En `/teacher/student-longitudinal?studentId=…` eso manda el identificador del alumno a un tercero. El filtro de `packages/ui/src/sentry.ts` no lo ve, porque el aviso no pasa por el SDK.

## What Changes

- Los avisos dejan de ir directo a Sentry: van a una ruta propia, `POST /api/v1/avisos-csp`, en el api-gateway.
- El gateway arma un aviso nuevo solo con los campos permitidos, sin query, fragmento ni identificadores, y lo reenvía a Sentry.
- nginx deja pasar esa única ruta sin Basic Auth y no la anota en su log de accesos.
- La política sigue en modo solo reporte. Pasarla a bloqueante es la tarea U4.

## Capabilities

### New Capabilities
- `avisos-de-politica-de-contenido`: cómo se reciben, limpian y reenvían los avisos de la política de contenido de los frontends.

### Modified Capabilities
<!-- Ninguna. -->

## Impact

- `apps/api-gateway`: ruta nueva, excepción para `POST` a esa ruta exacta en el control de sesión, dos variables nuevas, tests y documentación.
- `scripts/generar-csp.sh`, `infrastructure/nginx-frontends.conf`, `infrastructure/docker-compose.prod.yml`.
- Despliegue: `api-gateway` primero, `frontends` después.
- Sin migraciones ni cambios visibles en pantalla.
