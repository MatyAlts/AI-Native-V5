# Mockups · ignorar-tildes-en-tests

- Pantallas:
  - formulario del ejercicio (web-teacher, «Tests y prerequisitos»): la casilla «Ignorar tildes en la salida» apagada, prendida y mezclada, más el JSON resultante;
  - panel «Probar» del alumno (web-student): un caso que falla sólo por tildes (con el aviso nuevo) y el mismo caso con la opción prendida.
- Design system: revisión 1 (`design-system/tokens.css` y `brand.js`, importados por ruta relativa).
- El panel del alumno usa los colores del tema oscuro del editor, aproximados con rgba sobre `#1b1d22`. El código usa clases de Tailwind (`danger`, `emerald`, `amber`); el azul del aviso es nuevo y se mapea a `accent-brand`. (TBD: confirmar el tono en la implementación.)
- Preview: abrir `index.html`. Capturas en `previews/` (1440×900, y 390×844 en iframe).
- Approval: approved (2026-12-09, by user)
