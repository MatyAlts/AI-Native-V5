# web-teacher

Panel del docente: unidades, campus del alumno, banco de ejercicios, trabajos prácticos, correcciones (con corrección asistida por IA), errores de la plataforma, seguimiento de alumnos y, en un grupo aparte, las herramientas de investigación (cuartiles, niveles N1-N4, estudio de codificación ciega, instrumentos, export anonimizado).

Documentación completa: [`docs/servicios/web-teacher.md`](../../docs/servicios/web-teacher.md).

## Desarrollo

```bash
pnpm --filter @platform/web-teacher dev   # http://localhost:5174/teacher/
```

- `base: "/teacher/"` en `vite.config.ts` y `basepath: "/teacher"` en el router; en producción el Nginx de `frontends` lo sirve en `/teacher/`.
- El proxy de Vite reenvía `/api` al api-gateway (`VITE_API_URL`, por defecto `http://127.0.0.1:8000`).
- Autenticación con Clerk (`VITE_CLERK_PUBLISHABLE_KEY`). Sin esa variable, el proxy inyecta headers `X-*` del docente del seed y el gateway tiene que correr con `DEV_TRUST_HEADERS=true`.
- Rutas file-based de TanStack Router en `src/routes/`. Si el typecheck no encuentra `routeTree.gen.ts`, correr `pnpm exec vite build` una vez.

## Scripts

```bash
pnpm build        # tsc -b + vite build
pnpm preview
pnpm lint         # biome check src
pnpm lint:fix
pnpm typecheck    # tsc --noEmit
pnpm test         # vitest run
```

## Stack

React 19, Vite 6, TanStack Router, Query y Table, Tailwind CSS v4, Clerk, Recharts, react-markdown, `@platform/pseint`, Biome, Vitest.
