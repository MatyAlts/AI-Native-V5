# Tasks

Cada prueba se escribe primero y se ve fallar.

## 1. Marco para los recuadros

- [x] 1.1 Pruebas del marco: acepta un solo documento, solo de su página, y nada si se abre directamente
- [x] 1.2 Archivo del marco en `packages/ui`
- [x] 1.3 Pruebas de `HtmlAislado` y de `interpreteAislado` con el marco y con `srcdoc`, incluido el cambio de contenido en la vista previa del docente
- [x] 1.4 Los dos componentes usan el marco en la app construida y `srcdoc` en desarrollo

## 2. Modo de la política

- [x] 2.1 Pruebas: las dos variantes tienen las mismas reglas; arranque sin valor, con cada modo y con un valor desconocido
- [x] 2.2 `generar-csp.sh` escribe las dos variantes, fuera del `include` actual para que no se carguen juntas, y suma el origen de `VITE_API_URL` a `connect-src`
- [x] 2.3 Script de arranque que deja activa la de `CSP_MODO`, con permiso de ejecución dado en el Dockerfile y la de reporte activa desde el build. Variable en `docker-compose.prod.yml`

## 3. nginx

- [x] 3.1 Pruebas de la ruta del marco y de HSTS en las páginas, `/pyodide/` y `/aislado/`
- [x] 3.2 Ruta `/aislado/` con sus encabezados (repite `nosniff`, `no-cache` y HSTS) y 404 si el archivo no existe, y copia del marco en la imagen
- [x] 3.3 HSTS, y corregir los comentarios que dicen que no hay CSP ni HSTS

## 4. Documentación

- [x] 4.1 `docs/EASYPANEL-DEPLOY.md`: `CSP_MODO`, cómo activar, qué comprobar, qué avisos son esperados y cómo volver
- [x] 4.2 `CLAUDE.md`: los recuadros usan el marco y por qué no `srcdoc` en producción

## 5. Prueba completa en local

- [x] 5.1 Imagen real en los dos modos, en Chromium, Firefox y WebKit: Python, contenido del docente, ningún aviso propio, sin acceso a la sesión ni a la página, y el marco incluido desde otro sitio
- [x] 5.2 Editor de código, PSeInt y descargas de archivos en los dos modos
- [ ] 5.3 Inicio de sesión con una clave de Clerk de prueba en los dos modos. Si no hay clave, dejarlo dicho en el PR
- [x] 5.4 Cambiar de modo creando de nuevo el contenedor, sin reconstruir la imagen
- [x] 5.5 Suites de infraestructura, `packages/ui`, `web-student` y `web-teacher`, linters y tipos
