/**
 * Nota de aprobacion de una TP (change aviso-devolver-aprobada).
 *
 * 6 sobre 10, fija para todas las TPs: lo decidio Neyen el 2026-12-01. En el
 * sistema no existe otro umbral de aprobacion de TPs (el unico "aprobado" es el
 * estado de la cursada, en `inscripciones`). Se usa para AVISAR, no para
 * bloquear: por eso vive en el frontend y el backend no la conoce.
 */
export const NOTA_APROBACION = 6

/** `true` si la nota aprueba. Inclusivo: un 6 aprueba. Sin nota, `false`. */
export function estaAprobada(nota: number | null | undefined): boolean {
  return typeof nota === "number" && Number.isFinite(nota) && nota >= NOTA_APROBACION
}
