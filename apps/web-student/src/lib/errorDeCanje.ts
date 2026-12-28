/**
 * Mensaje para el alumno cuando el canje del codigo de invitacion no sale.
 *
 * El servidor distingue tres motivos ademas del codigo invalido (404): la
 * comision esta llena (409 `comision_completa`), la inscripcion ya cerro (409
 * `periodo_cerrado`) y al alumno lo dieron de baja (403 `baja_por_docente`).
 * En esos tres el codigo ES valido, asi que "codigo invalido" o "intenta de
 * nuevo" lo mandarian a reintentar algo que no va a andar.
 */

const MENSAJES: Record<string, string> = {
  comision_completa: "La comisión ya no tiene lugar. Consultá con tu docente.",
  periodo_cerrado: "La inscripción a esta comisión ya cerró. Consultá con tu docente.",
  baja_por_docente:
    "Te dieron de baja de esta comisión. Para volver, pedile a tu docente que te inscriba de nuevo.",
}

export const CODIGO_INVALIDO = "Código inválido. Pedile el código correcto a tu docente."
export const CANJE_FALLO = "No se pudo inscribir. Intenta de nuevo."

function codigoDelError(cuerpo: unknown): string | null {
  if (typeof cuerpo !== "object" || cuerpo === null) return null
  const detail = (cuerpo as { detail?: unknown }).detail
  if (typeof detail !== "object" || detail === null) return null
  const code = (detail as { code?: unknown }).code
  return typeof code === "string" ? code : null
}

/** `status` y cuerpo (ya parseado, o `null`) de la respuesta fallida del canje. */
export function mensajeDeCanjeFallido(status: number, cuerpo: unknown): string {
  if (status === 404) return CODIGO_INVALIDO
  const code = codigoDelError(cuerpo)
  return (code !== null && MENSAJES[code]) || CANJE_FALLO
}

/** Lee la respuesta fallida del canje y devuelve el mensaje para el alumno. */
export async function mensajeDeRespuestaDeCanje(r: Response): Promise<string> {
  const cuerpo: unknown = await r.json().catch(() => null)
  return mensajeDeCanjeFallido(r.status, cuerpo)
}
