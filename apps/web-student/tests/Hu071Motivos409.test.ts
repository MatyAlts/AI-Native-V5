/**
 * HU-071 (revisión del PR #182): el PATCH de marcado responde 409 por tres
 * motivos y solo uno es "el TP ya fue entregado". Los otros dos (TP borrada,
 * devolución parcial que no reabrió ese ejercicio) no pueden decirle al alumno
 * que el TP ya fue entregado.
 */
import { describe, expect, it } from "vitest"
import { ApiError } from "../src/lib/api"
import { esTpYaEntregado } from "../src/pages/EpisodePage"

const op = "mark ejercicio completed"

describe("HU-071 · solo el 409 por estado es TP ya entregado", () => {
  it("entrega submitted o graded: ya entregado", () => {
    for (const estado of ["submitted", "graded"]) {
      const e = new ApiError(op, 409, `No se puede modificar ejercicios en estado '${estado}'`)
      expect(esTpYaEntregado(e)).toBe(true)
    }
  })

  it("TP borrada: no es ya entregado", () => {
    const e = new ApiError(
      op,
      409,
      "El trabajo practico ya no esta disponible. Consulta con tu docente antes de seguir.",
    )
    expect(esTpYaEntregado(e)).toBe(false)
  })

  it("devolución parcial sin ese ejercicio: no es ya entregado", () => {
    const e = new ApiError(op, 409, "Tu docente no pidió corregir este ejercicio")
    expect(esTpYaEntregado(e)).toBe(false)
  })

  it("otro status o error que no es de la API: no es ya entregado", () => {
    expect(
      esTpYaEntregado(new ApiError(op, 500, "No se puede modificar ejercicios en estado 'x'")),
    ).toBe(false)
    expect(esTpYaEntregado(new Error("red"))).toBe(false)
  })
})
