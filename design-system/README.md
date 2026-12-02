# Design system

Mode: system-and-mockups
Revision: 1
Approval: approved (2026-12-01, by user)

Decisión de política: Neyén, 01/12/2026, en el primer cambio visual que pasa por este flujo (`correcciones-lista-secciones`). Cada cambio visual trae un mockup que se aprueba antes de implementar.

## Qué es

Una copia **portable** de la identidad visual que la app ya usa en producción, para que los mockups HTML de cada cambio se vean como la app real. **No es un rediseño.**

| Archivo | Para qué |
|---|---|
| `tokens.css` | Colores, tipografía, espaciado, radios, sombras, foco y movimiento (con `prefers-reduced-motion`). |
| `brand.md` | Nombre, logo, tono y reglas de uso, con fuente. |
| `brand.js` | Nombre visible en los mockups (`[data-brand-name]`). |
| `components.html` | Referencia de componentes y estados, que importa `tokens.css`. |
| `assets/logo.svg` | Logo (copia del favicon). |
| `previews/` | Capturas a 390×844 y 1440×900. |

## Fuentes

- `packages/ui/src/tokens/theme.css` y `motion.css`: **la fuente de verdad del código**. `tokens.css` los copia tal cual.
- `PRODUCT.md`: usuarios, principios y anti-referencias.
- `apps/*/public/favicon.svg`: el logo.

## Decisiones abiertas

- **`DESIGN.md` está desactualizado.** Describe la paleta vieja (`blue-600`, slate, sidebar oscuro), pero `theme.css` ya usa papel cálido, Stack Blue en OKLCH y sidebar claro. Hasta que se actualice, manda `theme.css`. (TBD: actualizar `DESIGN.md` en un cambio aparte.)
- **Nombre del producto (TBD):** "Plataforma AI-Native N4", "Plataforma — Docente" y "Active-IA" conviven hoy.
- **Tipografía:** la app declara Inter y JetBrains Mono, pero no las carga desde ningún servidor. Si no están instaladas, el navegador usa la fuente del sistema. Los mockups hacen lo mismo.

## Cómo reemplazar algo

- **Nombre:** editar `BRAND_NAME` en `brand.js`.
- **Logo:** reemplazar `assets/logo.svg`, manteniendo el nombre del archivo.
- **Un color u otro valor:** editarlo en `packages/ui/src/tokens/theme.css` (la app) **y** en `tokens.css` (los mockups). Después subir `Revision:`, volver `Approval:` a `pending` y revisar los mockups afectados.
