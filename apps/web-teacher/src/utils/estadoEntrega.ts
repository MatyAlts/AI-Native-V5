/**
 * HU-075 (C09): el estado de una entrega con nombre y color propios, igual en
 * la lista de Correcciones y en el detalle. Sale de lo que la API ya da
 * (`estado` y `es_reentrega`), sin inventar estados.
 */
import type { EntregaDocente } from "../lib/api"

export interface EstadoEntrega {
  nombre: string
  /** Clases de la pastilla. */
  clases: string
}

export function estadoEntrega(e: Pick<EntregaDocente, "estado" | "es_reentrega">): EstadoEntrega {
  switch (e.estado) {
    case "draft":
      return { nombre: "En progreso", clases: "bg-surface-alt text-muted" }
    case "submitted":
      return e.es_reentrega
        ? { nombre: "Reentregado", clases: "bg-accent-brand-soft text-accent-brand-deep" }
        : { nombre: "Sin corregir", clases: "bg-accent-brand-soft text-accent-brand-deep" }
    case "graded":
      return { nombre: "Corregido", clases: "bg-success-soft text-success" }
    case "returned":
      return { nombre: "Devuelto para rehacer", clases: "bg-warning-soft text-warning" }
    default:
      return { nombre: String(e.estado), clases: "bg-surface-alt text-muted" }
  }
}
