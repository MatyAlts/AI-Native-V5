/**
 * Revisión de la comisión Test del Pre (07/12/2026), mockup aprobado el mismo día.
 *
 * P4  Una unidad es «completa» recién con todos sus TP calificados. Con todo
 *     entregado y alguno sin nota es «entregada» («Entregada · falta corrección»).
 * P8  Los cuestionarios de investigación se ven solo con
 *     VITE_INSTRUMENTOS_HABILITADOS=true.
 */
import { describe, expect, it } from "vitest"
import { estadoUnidad } from "../src/lib/avanceCampus"
import { instrumentosHabilitados } from "../src/lib/instrumentosHabilitados"

const HOY = "2026-12-07"

describe("P4 · estado de la unidad", () => {
  it("todo calificado: completa", () => {
    expect(estadoUnidad("2026-11-01", HOY, 2, 2, 2)).toBe("completa")
  })
  it("todo entregado y alguno sin nota: entregada, no completa", () => {
    expect(estadoUnidad("2026-11-01", HOY, 2, 2, 1)).toBe("entregada")
    expect(estadoUnidad("2026-11-01", HOY, 1, 1, 0)).toBe("entregada")
  })
  it("falta entregar: en curso", () => {
    expect(estadoUnidad("2026-11-01", HOY, 2, 1, 1)).toBe("en_curso")
  })
  it("todavía no abrió: próxima, aunque tenga entregas", () => {
    expect(estadoUnidad("2026-12-20", HOY, 1, 1, 1)).toBe("proxima")
  })
  it("una unidad sin TP no se marca completa", () => {
    expect(estadoUnidad("2026-11-01", HOY, 0, 0, 0)).toBe("en_curso")
  })
})

describe("P8 · cuestionarios de investigación", () => {
  it("solo con «true» se habilitan", () => {
    expect(instrumentosHabilitados("true")).toBe(true)
    expect(instrumentosHabilitados(undefined)).toBe(false)
    expect(instrumentosHabilitados("false")).toBe(false)
    expect(instrumentosHabilitados("1")).toBe(false)
  })
})
