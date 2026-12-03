# Marca

| Elemento | Valor | Fuente |
|---|---|---|
| Nombre del producto | "Plataforma AI-Native N4" **(TBD)**. En la pestaña del docente dice "Plataforma — Docente", y la corrección con IA se muestra siempre como "Active-IA" (decisión de producto del 24/09/2026). | `DESIGN.md` (frontmatter), `apps/web-teacher/index.html:8`, `CorreccionIAPanel.tsx` |
| Logo | Ícono "stack" de 3 capas en Stack Blue `#185FA5`. | `apps/*/public/favicon.svg` → copiado a `assets/logo.svg` |
| Tono visual | "Cuaderno de laboratorio doctoral": papel cálido, tinta casi negra, un solo acento de marca. Riguroso, transparente, pedagógico. | `PRODUCT.md`, `packages/ui/src/tokens/theme.css` |
| Imágenes | No se usan fotos ni ilustraciones. Íconos de `lucide-react`. | Código de los frontends |

## Reglas de uso

- **Un solo acento operativo:** `--color-accent-brand`. Los colores verde, ámbar y rojo son **semánticos** (estado), no decoración.
- **Color + forma:** un estado nunca se distingue sólo por color. Siempre va con un rótulo de texto o un ícono (WCAG 2.1 AA, `PRODUCT.md`).
- **Nada de** gradientes en texto, glassmorphism, confetti ni badges de gamificación (`PRODUCT.md`, anti-referencias).
