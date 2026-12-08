import type { EjercicioEstado } from "./api"

/**
 * Episodios de un ejercicio que el alumno puede volver a ver, del primer intento
 * al último (change `alumno-ve-entrega-solo-lectura`, P5 de la revisión de la
 * comisión Test del Pre). Los anteriores salen de `episodios_anteriores` (los
 * guarda el evaluation-service al reabrir); el actual es `episode_id`. Sin
 * duplicados. Vacío si el ejercicio todavía no tiene ningún episodio cerrado.
 */
export function intentosDelEjercicio(
  estado: Pick<EjercicioEstado, "episode_id" | "episodios_anteriores"> | undefined,
): string[] {
  if (!estado) return []
  const todos = [...(estado.episodios_anteriores ?? []), estado.episode_id]
  const vistos = new Set<string>()
  const out: string[] = []
  for (const id of todos) {
    if (id && !vistos.has(id)) {
      vistos.add(id)
      out.push(id)
    }
  }
  return out
}

/** `?intentos=` de la vista de lectura: ids separados por coma. */
export function leerIntentos(valor: unknown): string[] {
  if (typeof valor !== "string") return []
  return valor
    .split(",")
    .map((s) => s.trim())
    .filter((s) => s.length > 0)
}

/** Link a la vista de lectura del último intento, con las pestañas de todos. */
export function urlLectura(intentos: string[]): string {
  const ultimo = intentos[intentos.length - 1] ?? ""
  const base = `/lectura/${encodeURIComponent(ultimo)}`
  return intentos.length > 1
    ? `${base}?intentos=${intentos.map(encodeURIComponent).join(",")}`
    : base
}
