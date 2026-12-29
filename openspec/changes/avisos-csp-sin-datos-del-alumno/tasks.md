# Tasks

## 1. Limpieza del aviso
- [x] 1.1 Pruebas de la función de limpieza con los avisos medidos en Chromium, incluido el del recuadro del docente, y con direcciones `blob:`, `data:` e inválidas
- [x] 1.2 Función pura que arma el aviso con los campos permitidos

## 2. Ruta en el api-gateway
- [x] 2.1 Pruebas de la ruta: sin sesión, cuerpo inválido, cuerpo grande, avisos repetidos, tope, Redis caído, Sentry caído, ruta parecida y otros métodos con 401, sin contenido en logs ni errores, y sin cookies ni `Referer` en el reenvío
- [x] 2.2 Variables `CSP_AVISOS_SENTRY_DSN` y `CSP_AVISOS_MAX_POR_MINUTO`
- [x] 2.3 Ruta `POST /api/v1/avisos-csp`, registrada antes del proxy
- [x] 2.4 Excepción solo para `POST` a la ruta exacta en el control de sesión y en los dos límites que cuentan por conexión

## 3. Frontends
- [x] 3.1 Actualizar `tests/infrastructure/test_csp_frontends.py`: destino propio y sin clave de Sentry
- [x] 3.2 Cambiar el destino en `scripts/generar-csp.sh`
- [x] 3.3 `location` exacta en `infrastructure/nginx-frontends.conf`

## 4. Configuración y documentación
- [x] 4.1 `infrastructure/docker-compose.prod.yml` y `docs/EASYPANEL-DEPLOY.md`
- [x] 4.2 `docs/servicios/api-gateway.md`

## 5. Verificación
- [x] 5.1 Prueba completa en local: navegador, nginx con la configuración real, gateway y Relay (el receptor de Sentry). Forzar la violación en una página con `studentId` y comprobar que lo recibido no lo trae
- [x] 5.2 La misma prueba en `main`, para ver que ahí sí lo trae
- [x] 5.3 `ruff`, `mypy` y pruebas del gateway
