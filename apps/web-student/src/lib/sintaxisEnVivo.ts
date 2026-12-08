import { type ErrorPseint, PERFIL_PLATAFORMA, verificarSintaxis } from "@platform/pseint"

/**
 * Revisión de sintaxis de PSeInt mientras el alumno escribe (P10 de la revisión
 * de la comisión Test del Pre, 07/12/2026; mockup aprobado ese día en
 * `mockups/2026-12-07-sintaxis-en-vivo/`).
 *
 * Usa el MISMO intérprete y el MISMO perfil que Ejecutar (`PERFIL_PLATAFORMA`),
 * así que el mensaje es el que daría la corrida. Devuelve el primer error, o
 * `null` si no hay nada que marcar.
 *
 * No se marca nada con el editor vacío ni con el código inicial sin tocar: el
 * alumno no escribió nada todavía, y un ejercicio puede arrancar a propósito
 * con código a completar.
 *
 * Es local: no emite eventos al CTR ni le avisa al tutor.
 */
export const SINTAXIS_EN_VIVO_DEBOUNCE_MS = 800

export function errorDeSintaxisEnVivo(codigo: string, plantilla: string): ErrorPseint | null {
  if (codigo.trim() === "") return null
  if (codigo === plantilla) return null
  const errores = verificarSintaxis(codigo, PERFIL_PLATAFORMA)
  return errores[0] ?? null
}
