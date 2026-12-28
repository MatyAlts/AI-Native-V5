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
- Approval: pending
- Preview: rendered (2026-12-28, mockups/previews/desktop-1440.png y movil-390.png)
