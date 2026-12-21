# web-admin

Panel de administración institucional para los roles `superadmin` y `docente_admin`: jerarquía académica, comisiones (docentes e inscripciones), importación masiva por CSV, indicadores pedagógicos, claves BYOK de proveedores de IA, integridad del CTR y eventos de gobernanza.

Documentación completa: [`docs/servicios/web-admin.md`](../../docs/servicios/web-admin.md).

## Desarrollo

```bash
pnpm --filter @platform/web-admin dev   # http://localhost:5173/admin/
```

- `vite.config.ts` declara `base: "/admin/"`; en producción el Nginx de `frontends` lo sirve en `/admin/`.
- El proxy de Vite reenvía `/api` y `/health` al api-gateway (`VITE_API_URL`, por defecto `http://127.0.0.1:8000`).
- Autenticación con Clerk (`VITE_CLERK_PUBLISHABLE_KEY`). Sin esa variable, el proxy inyecta headers `X-*` de desarrollo y el gateway tiene que correr con `DEV_TRUST_HEADERS=true`.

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

React 19, Vite 6, TanStack Query y Table, Tailwind CSS v4, Clerk, Biome, Vitest. El ruteo es un estado en memoria (`src/router/Router.tsx`), no TanStack Router.
