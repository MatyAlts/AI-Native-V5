/**
 * Perfil del intérprete (HU-059 + HU-061): las opciones de PSeInt oficial que
 * cambian qué programas son válidos. Ver `PERFIL.md`.
 *
 * - `forzarDefinir`: usar una variable sin `Definir` antes es un error de
 *   ejecución, en la línea donde se usa (`force_define_vars` del oficial).
 * - `igualAsigna`: `=` también asigna a nivel instrucción (`x = 5`, `Para i = 1
 *   Hasta n`); dentro de una expresión sigue comparando (`overload_equal` del
 *   oficial).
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
 * `--force_define_vars=1 --overload_equal=1`, como el perfil UTN-FRM. Es el
 * que usan el alumno, el docente y el servidor.
 */
export const PERFIL_PLATAFORMA: PerfilPseint = Object.freeze({
  forzarDefinir: true,
  igualAsigna: true,
})
