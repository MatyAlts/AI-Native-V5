# web-student

Aplicación del alumno: campus de cada curso (bienvenida, unidades, trabajos prácticos), el episodio con consigna, editor de código (Python y PSeInt en el navegador, Java en el servidor) y tutor socrático, entregas, notas, progreso y reflexiones.

Documentación completa: [`docs/servicios/web-student.md`](../../docs/servicios/web-student.md).

## Desarrollo

```bash
pnpm --filter @platform/web-student dev   # http://localhost:5175/
```

- Se sirve en la raíz: en producción el Nginx de `frontends` lo publica en `/` como catch-all.
- El proxy de Vite reenvía `/api` al api-gateway (`VITE_API_URL`, por defecto `http://127.0.0.1:8000`).
- Autenticación con Clerk (`VITE_CLERK_PUBLISHABLE_KEY`). Sin esa variable, la app usa el alumno `DEV_STUDENT_UUID` de `src/auth.ts` y el gateway tiene que correr con `DEV_TRUST_HEADERS=true`.
- Los cuestionarios de investigación solo aparecen si el build tiene `VITE_INSTRUMENTOS_HABILITADOS=true`.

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

React 19, Vite 6, TanStack Router y Query, Tailwind CSS v4, Clerk, Monaco, Pyodide (CDN), `@platform/pseint`, react-markdown, react-resizable-panels, Biome, Vitest.
