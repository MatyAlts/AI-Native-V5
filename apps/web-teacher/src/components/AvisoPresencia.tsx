/**
 * Cartel "X también está corrigiendo esta entrega" (mockup aprobado 14/12/2026,
 * change concurrencia-correcciones-docentes). Informativo, en el azul de la
 * marca: no frena nada. Si alguien publica antes, el aviso de choque se encarga.
 */
import { Eye } from "lucide-react"
import type { PresenciaOtro } from "../lib/api"

function nombres(otros: PresenciaOtro[]) {
  return otros.map((o, i) => (
    <span key={o.email}>
      {i > 0 && (i === otros.length - 1 ? " y " : ", ")}
      <strong className="font-semibold [overflow-wrap:anywhere]">{o.email}</strong>
    </span>
  ))
}

export function AvisoPresencia({ otros }: { otros: PresenciaOtro[] }) {
  if (otros.length === 0) return null
  return (
    <div
      aria-live="polite"
      data-testid="aviso-presencia"
      className="flex items-start gap-3 rounded-xl border border-accent-brand/30 bg-accent-brand-soft/45 px-4 py-3 text-accent-brand-deep"
    >
      <Eye className="mt-0.5 h-[18px] w-[18px] shrink-0" aria-hidden="true" />
      <div className="min-w-0">
        <p className="text-sm">
          <span
            aria-hidden="true"
            className="mr-1.5 inline-block h-2 w-2 rounded-full bg-success align-[1px]"
          />
          {nombres(otros)}{" "}
          {otros.length === 1
            ? "también está corrigiendo esta entrega."
            : "también están corrigiendo esta entrega."}
        </p>
        <p className="mt-0.5 text-xs text-body">
          Podés seguir. Si alguien publica la nota antes que vos, te vamos a avisar antes de
          reemplazarla.
        </p>
      </div>
    </div>
  )
}
