/**
 * HU-089: el servidor rechazó empezar el TP (crear la entrega o abrir el
 * episodio) porque al alumno le falta la declaración «¿Estás listo para el
 * TP?» de la unidad (HU-085). Pasa cuando se entra por la URL directa del TP
 * sin pasar por el campus. Se le dice qué hacer y se lo lleva a la
 * Introducción de la unidad, donde está la declaración.
 */
import { Link } from "@tanstack/react-router"

export const MENSAJE_DECLARACION_PENDIENTE =
  "Antes de empezar, completá «¿Estás listo para el TP?» en la Introducción de la unidad."

export function AvisoDeclaracionPendiente({
  comisionId,
  unidadId,
}: {
  comisionId: string
  unidadId: string
}) {
  return (
    <div className="flex-1 flex items-center justify-center px-4" data-testid="aviso-declaracion">
      <div className="max-w-md text-center">
        <p className="text-sm font-medium text-body mb-4">{MENSAJE_DECLARACION_PENDIENTE}</p>
        <Link
          to="/curso/$comisionId/unidad/$unidadId"
          params={{ comisionId, unidadId }}
          search={{ pestana: "introduccion" }}
          className="text-sm underline text-body"
        >
          Ir a la Introducción de la unidad
        </Link>
      </div>
    </div>
  )
}
