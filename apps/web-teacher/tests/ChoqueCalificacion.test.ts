import { describe, expect, it } from "vitest"
import {
  choqueDe,
  esNotaViejaDeReentrega,
  haceCuanto,
  quienCalifico,
} from "../src/utils/choqueCalificacion"

const vigente = {
  nota_final: 7,
  version: 2,
  graded_by_email: "ana.perez@frm.utn.edu.ar",
  graded_at: "2026-12-14T21:00:00Z",
  updated_at: null,
}

const error409 = (detail: unknown) => Object.assign(new Error("409"), { status: 409, detail })

describe("choqueDe", () => {
  it("lee el 409 con la calificacion vigente", () => {
    const c = choqueDe(
      error409({ code: "calificacion_modificada", message: "x", calificacion: vigente }),
    )
    expect(c).toEqual({ code: "calificacion_modificada", calificacion: vigente })
  })

  it("un 409 de un back viejo (detail string) es un choque sin datos", () => {
    expect(choqueDe(error409("Esta entrega ya tiene una calificacion"))).toEqual({
      code: "calificacion_existente",
      calificacion: null,
    })
  })

  it("otro 409 con objeto (otro dominio) no es un choque de calificacion", () => {
    expect(choqueDe(error409({ code: "otra_cosa" }))).toBeNull()
  })

  it("un error que no es 409 no es un choque", () => {
    expect(choqueDe(Object.assign(new Error("422"), { status: 422, detail: "x" }))).toBeNull()
    expect(choqueDe("boom")).toBeNull()
  })
})

describe("esNotaViejaDeReentrega", () => {
  it("nota anterior a la ultima entrega: es la vieja de una re-entrega", () => {
    expect(esNotaViejaDeReentrega(vigente, "2026-12-14T22:00:00Z")).toBe(true)
  })

  it("nota posterior a la ultima entrega: otro docente corrigio esta version", () => {
    expect(esNotaViejaDeReentrega(vigente, "2026-12-14T20:00:00Z")).toBe(false)
  })

  it("usa updated_at cuando la nota se re-califico", () => {
    expect(
      esNotaViejaDeReentrega(
        { graded_at: "2026-12-10T10:00:00Z", updated_at: "2026-12-14T21:00:00Z" },
        "2026-12-14T20:00:00Z",
      ),
    ).toBe(false)
  })

  it("sin fecha de entrega no se puede saber: se pregunta", () => {
    expect(esNotaViejaDeReentrega(vigente, null)).toBe(false)
  })
})

describe("textos", () => {
  it("nombra por email, o 'Otro docente' si la nota es anterior al cambio", () => {
    expect(quienCalifico(vigente)).toBe("ana.perez@frm.utn.edu.ar")
    expect(quienCalifico({ graded_by_email: null })).toBe("Otro docente")
  })

  it("dice hace cuanto se publico", () => {
    const ahora = new Date(2026, 11, 14, 18, 42)
    expect(haceCuanto(new Date(2026, 11, 14, 18, 42).toISOString(), ahora)).toBe("hace un momento")
    expect(haceCuanto(new Date(2026, 11, 14, 18, 40).toISOString(), ahora)).toBe("hace 2 minutos")
    expect(haceCuanto(new Date(2026, 11, 14, 9, 5).toISOString(), ahora)).toBe("hoy a las 09:05")
    expect(haceCuanto(new Date(2026, 11, 12, 18, 40).toISOString(), ahora)).toBe(
      "el 12/12 a las 18:40",
    )
  })
})
