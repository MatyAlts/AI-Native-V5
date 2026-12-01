// Contenido en espanol SIN tildes para evitar problemas de encoding en Windows/cp1252.
import { describe, expect, it } from "vitest"
import { NOTA_APROBACION, estaAprobada } from "../src/utils/aprobacion"

describe("estaAprobada (change aviso-devolver-aprobada)", () => {
  it("el umbral es 6", () => expect(NOTA_APROBACION).toBe(6))
  it("6 aprueba (inclusivo)", () => expect(estaAprobada(6)).toBe(true))
  it("5.99 no aprueba", () => expect(estaAprobada(5.99)).toBe(false))
  it("10 aprueba", () => expect(estaAprobada(10)).toBe(true))
  it("sin nota no aprueba", () => {
    expect(estaAprobada(null)).toBe(false)
    expect(estaAprobada(undefined)).toBe(false)
    expect(estaAprobada(Number.NaN)).toBe(false)
  })
})
