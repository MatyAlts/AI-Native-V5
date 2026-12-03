/**
 * HU-085: «¿Estás listo para el TP?».
 *
 * El docente escribe en la unidad una lista de «sé hacer X»
 * (`Unidad.declaraciones`). El alumno las marca al pie de la Introduccion y,
 * al confirmar, se habilitan los TP de la unidad. Lo unico obligatorio es la
 * declaracion: no se registra lectura.
 *
 * Quien ya empezo un TP (tiene entrega propia de ese TP) no se traba: la
 * declaracion se agrega a mitad de cursada y no puede cortar un TP en curso.
 *
 * El bloqueo es de la interfaz del campus: el backend no impide abrir un TP
 * por `/materia/<id>?tareaId=`. Es un empujon pedagogico, no un control de
 * seguridad.
 */
export interface EntradaTpHabilitado {
  /** Las declaraciones de la unidad; null o vacia = no hay nada que declarar. */
  declaraciones: string[] | null | undefined
  /** El alumno ya confirmo la declaracion de la unidad. */
  declarada: boolean
  /** El alumno tiene entrega propia de ese TP (ya lo empezo). */
  tieneEntrega: boolean
}

export function tieneDeclaraciones(declaraciones: string[] | null | undefined): boolean {
  return (declaraciones ?? []).some((d) => d.trim() !== "")
}

export function tpHabilitado({
  declaraciones,
  declarada,
  tieneEntrega,
}: EntradaTpHabilitado): boolean {
  return !tieneDeclaraciones(declaraciones) || declarada || tieneEntrega
}
