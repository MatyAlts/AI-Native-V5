# Proposal

## Why

La política de contenido (CSP) de los frontends está en modo solo reporte: avisa, pero no bloquea. Hoy no se puede pasar a bloqueante con solo cambiar el encabezado, porque dejaría a los alumnos sin Python en el navegador («Ejecutar» y «Probar») y rompería el JavaScript del contenido del docente en el campus. Además, nginx no manda HSTS.

## What Changes

- El modo de la política lo decide una variable del servicio `frontends`, `CSP_MODO`: `reporte` (por defecto) o `bloqueo`. Se lee al arrancar el contenedor: cambiarla o volver atrás no exige reconstruir la imagen.
- Los dos recuadros aislados (el del HTML del docente y el del intérprete de Python) se cargan desde un archivo propio servido por nginx, el «marco». Así dejan de heredar la política de la página.
- nginx manda HSTS.
- La política queda en modo reporte. Bloquear lo decide y lo hace Matías, después de dos semanas de avisos revisados.

## Capabilities

### New Capabilities
- `politica-de-contenido-de-los-frontends`: modos de la política, recuadros aislados que funcionan en los dos y HSTS.

### Modified Capabilities
<!-- Ninguna. -->

## Impact

- `packages/ui`: `HtmlAislado`, `interpreteAislado` y el archivo del marco. Los usan `web-student` y `web-teacher`.
- `scripts/generar-csp.sh`, `infrastructure/nginx-frontends.conf`, `infrastructure/frontends.Dockerfile`, `infrastructure/docker-compose.prod.yml`, un script de arranque nuevo.
- Pruebas y documentación (`docs/EASYPANEL-DEPLOY.md`, `CLAUDE.md`).
- Despliegue: solo `frontends`. Sin migraciones. En modo reporte no cambia nada en pantalla; el modo bloqueo corta además los enlaces externos del contenido del docente y las imágenes externas de los enunciados.
- Depende de `avisos-csp-sin-datos-del-alumno`: se implementa cuando esté en `main`.
