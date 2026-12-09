/**
 * HU-113: en cuántos ejercicios cerrados usó el tutor el alumno.
 *
 * Reemplaza al «veredicto del último ejercicio» en las listas de alumnos: el
 * que preguntó al tutor en nueve ejercicios salía «Autónomo» porque no
 * preguntó en el décimo. Esto resume todos los ejercicios cerrados.
 *
 * Cuenta como uso del tutor un ejercicio clasificado como Delegación pasiva
 * (también la pasiva por sobreuso, que sigue siendo `delegacion_pasiva`),
 * Superficial o Reflexiva. `autonomo` (no lo usó) y `sin_clasificar` (no se
 * pudo medir) no cuentan como uso. El total es la cantidad de ejercicios
 * cerrados con clasificación, o sea todos los puntos de la trayectoria.
 *
 * No cambia qué mide la tendencia (Mejorando / Estable / En riesgo).
 */
import type { TrajectoryPoint } from "../lib/api"

const USA_EL_TUTOR: ReadonlySet<string> = new Set([
  "delegacion_pasiva",
  "apropiacion_superficial",
  "apropiacion_reflexiva",
])

export interface UsoDelTutor {
  /** Ejercicios en los que usó el tutor. */
  usados: number
  /** Ejercicios cerrados. */
  total: number
}

export function usoDelTutor(
  points: ReadonlyArray<Pick<TrajectoryPoint, "appropriation">>,
): UsoDelTutor {
  let usados = 0
  for (const p of points) if (USA_EL_TUTOR.has(p.appropriation)) usados += 1
  return { usados, total: points.length }
}

/** «10 ejercicios cerrados», «1 ejercicio cerrado». */
export function textoEjerciciosCerrados(n: number): string {
  return `${n} ${n === 1 ? "ejercicio cerrado" : "ejercicios cerrados"}`
}

/** «usó el tutor en 9 de 10». */
export function textoUsoDelTutor({ usados, total }: UsoDelTutor): string {
  return `usó el tutor en ${usados} de ${total}`
}

/**
 * La línea de resumen de un alumno: «10 ejercicios cerrados · usó el tutor en
 * 9 de 10», o «Sin ejercicios cerrados todavía» (nunca «0 de 0»).
 */
export function resumenEjerciciosYTutor(
  points: ReadonlyArray<Pick<TrajectoryPoint, "appropriation">>,
): string {
  const uso = usoDelTutor(points)
  if (uso.total === 0) return "Sin ejercicios cerrados todavía"
  return `${textoEjerciciosCerrados(uso.total)} · ${textoUsoDelTutor(uso)}`
}
