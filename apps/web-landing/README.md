# web-landing

Landing pública y comercial de la plataforma: una sola página con scroll que explica qué hace el producto para alumnos, docentes e instituciones. Sin login y sin llamadas al backend.

Documentación completa: [`docs/servicios/web-landing.md`](../../docs/servicios/web-landing.md).

## Desarrollo

```bash
pnpm --filter @platform/web-landing dev   # http://localhost:5172/landing/
```

- `vite.config.ts` declara `base: "/landing/"`; en producción el Nginx de `frontends` la sirve en `/landing/` (la raíz es del web-student).
- Las secciones están en `src/sections/` y se ordenan en `src/App.tsx`.

## Scripts

```bash
pnpm build        # tsc -b + vite build
pnpm preview
pnpm lint         # biome check src
pnpm lint:fix
pnpm typecheck    # tsc --noEmit
```

No tiene tests; en CI solo se verifica el build.

## Stack

React 19, Vite 6, Tailwind CSS v4, framer-motion, lucide-react, Biome.
