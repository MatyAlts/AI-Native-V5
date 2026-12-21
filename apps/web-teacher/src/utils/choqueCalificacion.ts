/**
 * Choque entre dos docentes que califican la misma entrega
 * (change concurrencia-correcciones-docentes, design D4 y D5).
 *
 * El back responde 409 con la calificacion vigente en dos casos:
 * `calificacion_existente` (POST /calificar sobre una entrega ya calificada) y
 * `calificacion_modificada` (PATCH con una `expected_version` vieja). Este
 * modulo lee ese 409 y decide si es un choque de verdad o la nota vieja de una
 * re-entrega, que se actualiza sin preguntar.
 */

/** La calificacion vigente que viaja dentro del 409. */
export interface CalificacionVigente {
  nota_final: number
  version: number
  graded_by_email: string | null
  graded_at: string
  updated_at: string | null
  feedback_general?: string | null
}

export type CodigoChoque = "calificacion_existente" | "calificacion_modificada"

export interface Choque {
  code: CodigoChoque
  /** Ausente si respondio un back viejo (409 con `detail` string). */
  calificacion: CalificacionVigente | null
}

function esCalificacionVigente(v: unknown): v is CalificacionVigente {
  if (!v || typeof v !== "object") return false
  const c = v as Record<string, unknown>
  return (
    typeof c.nota_final === "number" &&
    typeof c.version === "number" &&
    typeof c.graded_at === "string"
  )
}

/**
 * Si `e` es el 409 de una calificacion, lo devuelve como `Choque`; si no, null.
 * Un 409 de un back viejo (sin objeto) cuenta como `calificacion_existente`
 * sin datos: quien llama la busca con GET.
 */
export function choqueDe(e: unknown): Choque | null {
  if (!e || typeof e !== "object") return null
  const err = e as { status?: number; detail?: unknown }
  if (err.status !== 409) return null
  const d = err.detail
  if (d && typeof d === "object" && !Array.isArray(d)) {
    const detalle = d as Record<string, unknown>
    if (detalle.code === "calificacion_existente" || detalle.code === "calificacion_modificada") {
      return {
        code: detalle.code,
        calificacion: esCalificacionVigente(detalle.calificacion) ? detalle.calificacion : null,
      }
    }
    return null
  }
  return { code: "calificacion_existente", calificacion: null }
}

/** Cuando se escribio por ultima vez la nota vigente. */
export function fechaDeLaNota(c: Pick<CalificacionVigente, "graded_at" | "updated_at">): string {
  return c.updated_at ?? c.graded_at
}

/**
 * La nota se escribio ANTES de la ultima entrega del alumno: es la nota vieja
 * de una re-entrega, no la de otro docente corrigiendo esta version. Compara
 * dos fechas del servidor, nunca la hora local. Sin `submitted_at` no se puede
 * saber, y se pregunta (false).
 */
export function esNotaViejaDeReentrega(
  c: Pick<CalificacionVigente, "graded_at" | "updated_at">,
  submittedAt: string | null,
): boolean {
  if (!submittedAt) return false
  const nota = Date.parse(fechaDeLaNota(c))
  const entrega = Date.parse(submittedAt)
  if (Number.isNaN(nota) || Number.isNaN(entrega)) return false
  return nota < entrega
}

/** Quien puso la nota: el email, o "Otro docente" para las notas anteriores al cambio. */
export function quienCalifico(c: Pick<CalificacionVigente, "graded_by_email">): string {
  return c.graded_by_email?.trim() || "Otro docente"
}

const dosDigitos = (n: number) => String(n).padStart(2, "0")

/**
 * "hace un momento" / "hace 2 minutos" / "hoy a las 18:40" / "el 12/12 a las 18:40".
 * Es solo texto para el docente: el reloj local puede diferir del servidor.
 */
export function haceCuanto(iso: string, ahora: Date = new Date()): string {
  const fecha = new Date(iso)
  if (Number.isNaN(fecha.getTime())) return ""
  const minutos = Math.floor((ahora.getTime() - fecha.getTime()) / 60_000)
  if (minutos < 1) return "hace un momento"
  if (minutos === 1) return "hace 1 minuto"
  if (minutos < 60) return `hace ${minutos} minutos`
  const hora = `${dosDigitos(fecha.getHours())}:${dosDigitos(fecha.getMinutes())}`
  const mismoDia =
    fecha.getFullYear() === ahora.getFullYear() &&
    fecha.getMonth() === ahora.getMonth() &&
    fecha.getDate() === ahora.getDate()
  if (mismoDia) return `hoy a las ${hora}`
  return `el ${dosDigitos(fecha.getDate())}/${dosDigitos(fecha.getMonth() + 1)} a las ${hora}`
}
