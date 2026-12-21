# web-landing

## 1. Qué es y para quién

Landing pública y comercial de la plataforma, para quien todavía no la usa (instituciones, docentes, alumnos). Explica en lenguaje simple qué hace el producto y para quién. Es una página estática de una sola pantalla con scroll: **no** tiene login, **no** llama al backend y no forma parte del piloto.

## 2. Puerto y despliegue

| Entorno | Dónde |
|---|---|
| Desarrollo | `pnpm --filter @platform/web-landing dev` → Vite en el puerto **5172**. Con `base: "/landing/"`, se abre en `http://localhost:5172/landing/`. |
| Producción | Build estático servido por el Nginx del contenedor `frontends` bajo **`/landing/`** (`infrastructure/nginx-frontends.conf`, `infrastructure/frontends.Dockerfile`). |

Vive en `/landing/` y no en `/` a propósito: la raíz es el catch-all del [web-student](./web-student.md), y moverla rompería las URLs de los alumnos. Llevar la landing a la raíz implicaría mudar el web-student a otra ruta y cambiar su `base`.

## 3. Autenticación

Ninguna. No usa Clerk ni `@platform/auth-client`, y no tiene proxy de `/api`.

## 4. Secciones

No hay ruteo: `src/App.tsx` arma la página con secciones de `src/sections/`, enlazadas por anclas desde el menú (`Nav.tsx`) y el pie (`Footer.tsx`).

| Ancla | Sección | Contenido |
|---|---|---|
| `#top` | `Hero.tsx` | Qué hace el producto, en una frase, con los llamados a la acción. |
| `#producto` | `QueEs.tsx` | Qué es y cómo funciona en tres pasos. |
| `#alumno` | `Alumno.tsx` | Funcionalidades para el alumno. |
| `#docente` | `Tutor.tsx` | Funcionalidades para el docente. |
| `#institucion` | `Admin.tsx` | Funcionalidades para la institución. |
| `#beneficios` | `Beneficios.tsx` | Por qué elegirla. |
| `#demo` | `CTAFinal.tsx` | Llamado final («Pedí una demo»). |
| — | `Footer.tsx` | Pie con enlaces a las secciones. |

Los botones de llamado a la acción apuntan a anclas internas; no hay formulario ni envío de datos.

## 5. Endpoints que consume

Ninguno.

## 6. Gotchas

- **Tailwind v4**: `src/index.css` incluye `@source "../../../packages/ui/src/**/*.{ts,tsx}"` porque usa el `ErrorBoundary` de `@platform/ui`. Los tokens visuales de la landing (`@theme`) son propios y no los de `DESIGN.md`.
- **Animaciones** con `framer-motion` (`src/components/Reveal.tsx`, `src/lib/motion.ts`).
- **Sentry**: `main.tsx` llama a `initSentry`; sin `VITE_SENTRY_DSN` no envía nada.
- **Sin tests**: el paquete no tiene script `test`. En CI solo se verifica que compile (`pnpm --filter @platform/web-landing build`).

## 7. Cómo correrlo

```bash
pnpm --filter @platform/web-landing dev        # Vite en :5172, abrir /landing/
pnpm --filter @platform/web-landing build      # tsc -b + vite build
pnpm --filter @platform/web-landing typecheck
pnpm --filter @platform/web-landing lint       # biome
```

## 8. Archivos clave

- `src/App.tsx`: orden de las secciones.
- `src/sections/`: una sección por archivo.
- `src/components/RoleSection.tsx`, `src/components/primitives.tsx`, `src/components/Reveal.tsx`: piezas reutilizadas.
- `src/index.css`: paleta y tokens propios.
- `vite.config.ts`: `base: "/landing/"` y puerto.
