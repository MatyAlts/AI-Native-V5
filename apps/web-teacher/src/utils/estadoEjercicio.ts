import type { EjercicioEstado } from "../lib/api"

/**
 * Etiqueta del estado de un ejercicio en la corrección (HU-063 C05).
 *
 * Cerrar con pruebas en rojo completa el ejercicio (decisión C de Juani,
 * 30/11/2026), así que «completado» ya no quiere decir «resuelto». El conteo
 * del último Probar es lo que los distingue: «Completado · 1/3 pruebas». Con
 * todas en verde, o sin conteo (entregas viejas, cierre sin haber probado),
 * dice «Completado» a secas.
 */
export function etiquetaEstadoEjercicio(estado: EjercicioEstado): string {
  if (!estado.completado) return "Pendiente"
  const pasadas = estado.pruebas_pasadas
  const total = estado.pruebas_total
  if (pasadas != null && total != null && pasadas < total) {
    return `Completado · ${pasadas}/${total} pruebas`
  }
  return "Completado"
}
