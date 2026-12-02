/**
 * El veredicto del juez como chip de color (HU-075 D02). Un solo dibujo para
 * todas las listas: el alumno, cada ejercicio de «Corregir entrega» y el
 * resumen de cómo le fue. El nombre y el color salen siempre de
 * `utils/veredicto.ts`; nunca de la etiqueta del subgrupo.
 */
import type { Veredicto } from "../utils/veredicto"

export function ChipVeredicto({
  v,
  tamano = "md",
  conMotivo = false,
  prefijo,
}: {
  v: Veredicto
  /** `sm` para encabezados densos (el ejercicio en Corregir entrega). */
  tamano?: "sm" | "md"
  /** Muestra debajo el motivo de «Sin poder evaluar». */
  conMotivo?: boolean
  /** Texto antes del nombre, por ejemplo una cantidad («3 Reflexiva»). */
  prefijo?: string
}) {
  const motivo =
    conMotivo && v.caso === "sin_poder_evaluar"
      ? v.motivo === "el juez no pudo decidir"
        ? "sin veredicto del juez"
        : v.motivo
      : null
  const chip = (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full font-semibold text-ink ring-1 ring-inset ${
        tamano === "sm" ? "px-2 py-0.5 text-[11px]" : "px-2.5 py-1 text-xs"
      }`}
      style={{
        backgroundColor: `color-mix(in oklch, ${v.color} 16%, white)`,
        // El borde del mismo color, apenas marcado: separa el chip del fondo
        // sin sumar un color nuevo.
        ["--tw-ring-color" as string]: `color-mix(in oklch, ${v.color} 35%, transparent)`,
      }}
      title={v.frase}
    >
      <span
        aria-hidden="true"
        className={`inline-block rounded-full ${tamano === "sm" ? "h-1.5 w-1.5" : "h-2 w-2"}`}
        style={{ backgroundColor: v.color }}
      />
      {prefijo ? `${prefijo} ` : ""}
      {v.nombre}
    </span>
  )
  if (!motivo) return chip
  return (
    <span className="inline-flex shrink-0 flex-col items-end">
      {chip}
      <span className="mt-0.5 text-[11px] text-muted">{motivo}</span>
    </span>
  )
}
