/**
 * Perfil del intérprete (HU-059 + HU-061): las opciones de PSeInt oficial que
 * cambian qué programas son válidos. Ver `PERFIL.md`.
 *
 * - `forzarDefinir`: usar una variable sin `Definir` antes es un error de
 *   ejecución, en la línea donde se usa (`force_define_vars` del oficial).
 * - `igualAsigna`: `=` asigna (`x = 5`, `Para i = 1 Hasta n`, igual que `<-`)
 *   y se compara SOLO con `==` (HU-099, decisión de Juani del 08/12/2026, la
 *   regla de Python). Un `=` dentro de una expresión (`Si x = 5`) es error de
 *   sintaxis: «Para comparar se usa ==, no =». Parte de `overload_equal` del
 *   oficial, que ahí sigue comparando con `=`; en esto la plataforma es más
 *   estricta que el oficial.
 */
export interface PerfilPseint {
  forzarDefinir: boolean
  igualAsigna: boolean
}

/** Perfil por defecto de PSeInt oficial 20250314 (`pseint` sin `--profile`). */
export const PERFIL_OFICIAL: PerfilPseint = Object.freeze({
  forzarDefinir: false,
  igualAsigna: false,
})

/**
 * Perfil de la plataforma (decisión de Juani, 29/11/2026): el oficial con
 * `--force_define_vars=1 --overload_equal=1`, como el perfil UTN-FRM, y desde
 * HU-099 (08/12/2026, versión 1.4.0) se compara solo con `==`. Es el que usan
 * el alumno, el docente y el servidor.
 */
export const PERFIL_PLATAFORMA: PerfilPseint = Object.freeze({
  forzarDefinir: true,
  igualAsigna: true,
})
