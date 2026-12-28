# Design

## Decisiones

- **Permiso:** `unidad:update` más `assert_comision_member`, igual que la bienvenida de la comisión. El docente no tiene `comision:update`, y dárselo habilitaría el `PATCH` de la comisión, que no mira membresía. No se agregan políticas de Casbin.
- **Unicidad:** `invite_code` es UNIQUE. El servicio comprueba que el código nuevo no esté en uso antes de asignarlo (hasta 5 intentos), para no romper la sesión con un choque.
- **Auditoría:** `comision.invite_code_rotated`, sin los códigos: el registro lo lee más gente que la que puede ver el código.
- **Respuesta:** la comisión con el código nuevo, para que la tarjeta lo muestre sin volver a pedir la lista.
- **Dónde va el botón:** en la tarjeta de la comisión, pegado al código, que es donde el docente lo lee y lo copia. Es un botón de ícono, chico: rotar es poco frecuente y no compite con «Ver cohorte» y «Corregir».
- **Confirmación:** `Modal` de `@platform/ui`, tamaño `sm`. Rotar no se puede deshacer (el código anterior no vuelve).

## UI Mockups

- Design system revision: 1
- Decision: yes (2026-12-28)
- Mockups: `openspec/changes/rotar-codigo-de-invitacion/mockups/`
  - tarjeta de la comisión con el botón nuevo al lado del código (reposo, foco, generando, código recién generado, error);
  - confirmación «¿Generar un código nuevo?».
- Approval: approved (2026-12-28, by user)
- Preview: rendered (2026-12-28, mockups/previews/desktop-1440.png y movil-390.png)
- Visual verify: passed (2026-12-28) — en navegador real, con el panel servido por Vite y la API simulada (sin backend). A 1440×900, sin diferencias con el mockup: tarjeta en reposo, botón con foco, confirmación, «Generando…», código recién generado y error. A 390×844 la confirmación coincide con el mockup. La tarjeta a 390 no se pudo comparar: el panel docente tiene la barra lateral de ancho fijo (`MenuDocente`, `w-64`) y a ese ancho la columna de contenido mide unos 76 px; es anterior a este cambio y no se tocó. Sin errores de consola (salvo el 503 simulado). Capturas en `mockups/verify/` (los `.png` no se versionan). Sin verificar contra el backend real.
