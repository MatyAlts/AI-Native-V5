# Sentry: estado del backend y diseño del frontend

Estado: **decisiones respondidas por @JuaniSarmiento** (sección 5); falta
@Nesheen. El frontend va en una PR aparte contra `sentry`.

## 1. Backend (implementado en esta PR)

Problema: los servicios dependen de `platform-observability` sin el extra
`full`, así que `sentry-sdk` no se instalaba. Con `SENTRY_DSN` configurado,
un `except ImportError: pass` descartaba todo en silencio.

Cambios:

- `sentry-sdk>=2.15` pasa a dependencia base (entra en las imágenes de todos
  los servicios que usan el package).
- Warning si hay DSN y falta el SDK.
- `send_default_pii=False` y `max_request_body_size="never"`.
- Tag `service` en cada evento.
- `traces_sample_rate=0.0` se mantiene (los traces van por OTel, ADR-013).
- `scripts/sentry-smoke.py` manda un error de prueba.

Límites conocidos:

- No se probó contra un proyecto real de Sentry.
- El mensaje y las variables locales de un stack trace pueden contener datos
  del alumno (código, prompts). `send_default_pii=False` no lo cubre.
  Ver decisión D4.
- 12 tests de `packages/observability/tests/unit/test_health.py` fallan al
  correrlos solo con el package (falta `sqlalchemy` en ese entorno).

Cómo probar:

```bash
SENTRY_DSN=<dsn> uv run --package platform-observability \
    python scripts/sentry-smoke.py --service tutor-service --environment smoke-test
```

## 2. Frontend (diseño, sin código)

Hoy ninguna app tiene Sentry. `packages/ui/src/components/ErrorBoundary.tsx`
envuelve las 4 apps y solo escribe en consola.

| Pieza | Dónde |
|---|---|
| `initSentry({ app })`, no-op sin DSN | módulo nuevo en `packages/ui` |
| `captureException` en `componentDidCatch` | `ErrorBoundary.tsx` |
| `window.onerror` / `unhandledrejection` | dentro de `initSentry` |
| Llamada antes de `createRoot` | `main.tsx` de cada app |
| Dependencia `@sentry/react` | `packages/ui` |

Solo errores: sin traces, sin Session Replay, sin profiling.

Privacidad propuesta: sin `setUser` ni ids de Clerk/email/pseudonym; descartar
breadcrumbs de consola, clicks con texto y red; quitar query strings y headers
en `beforeSend`.

Despliegue: `VITE_SENTRY_DSN`, `VITE_SENTRY_ENVIRONMENT` y
`VITE_SENTRY_RELEASE` como Build Args en `infrastructure/frontends.Dockerfile`
y documentados en `docs/EASYPANEL-DEPLOY.md`.

Sin verificar: la API actual de `@sentry/react` y `@sentry/vite-plugin`, y si
el interceptor de `auth-client` o los hooks de fetch se tragan errores.

## 3. Hallazgo aparte: sourcemaps públicos

Los 4 `vite.config.ts` tienen `sourcemap: true` y el Dockerfile copia todo
`dist/` a nginx, así que los `.map` se sirven públicamente hoy, con o sin
Sentry.

## 4. Decisiones (las toman los revisores)

| # | Decisión | Opciones | Sugerencia |
|---|---|---|---|
| D1 | Sourcemaps del front | a) subirlos a Sentry y borrarlos del `dist` (requiere `SENTRY_AUTH_TOKEN` de build) / b) no subirlos | a |
| D2 | Proyectos en Sentry | a) uno de front (tag `app`) y uno de back / b) uno por app / c) uno solo | a |
| D3 | `release` | a) hash del commit / b) otra versión | a |
| D4 | Privacidad | ¿Alcanza lo propuesto? ¿Desactivar variables locales en backend (`include_local_variables=False`) y recortar mensajes? ¿Lo valida alguien de la tesis/UTN? | desactivar variables locales |
| D5 | `sentry-sdk` como dependencia base | a) base / b) solo en los servicios que se elijan | a |
| D6 | Nota en ADR-013 sobre privacidad | sí / no | sí |
| D7 | CI en la rama `sentry`: `ci.yml` y `e2e-smoke.yml` solo corren en PRs y pushes a `main` | a) agregar `sentry` a sus `branches` / b) correr chequeos a mano | a |

## 5. Resoluciones (@JuaniSarmiento, 2026-12-16)

- D1: a (subir sourcemaps a Sentry y borrarlos del `dist`). Confirmó que hoy
  los `.map` se sirven públicos en producción.
- D2: a. D3: a. D5: a. D6: sí. D7: a.
- D4: lo propuesto más `include_local_variables=False` en backend. La
  validación de la tesis la ven con Alberto.
- Cuenta, proyectos, DSN y `SENTRY_AUTH_TOKEN`: los gestionan ellos y se
  cargan en EasyPanel.

Aplicado en la PR del backend: D4, D6, D7. D1, D2 y D3 van en la PR del front.
Pendiente: respuesta de @Nesheen.

## 6. Frontend implementado

- `packages/ui/src/sentry.ts` (`initSentry`), captura en `ErrorBoundary`, y
  `packages/ui/sentry.vite.ts` para sourcemaps. SDK `@sentry/react` 11.
- Diferencia con el diseño: los handlers globales son los del SDK, y se
  descartan todos los breadcrumbs.
- El SDK queda en el bundle aunque no haya DSN; sin DSN no hace requests.
- Sin verificar: envío a un Sentry real, subida de sourcemaps y build Docker.
- Límite conocido: el mensaje de una excepción puede contener texto del usuario.
