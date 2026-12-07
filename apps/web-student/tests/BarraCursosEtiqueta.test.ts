/**
 * La barra «Mis cursos» distingue dos cursos con el mismo nombre.
 *
 * Revisión de la comisión Test del Pre (07/12/2026): un alumno inscripto en la
 * comisión real y en la de prueba veía dos filas «Pre Universitario» iguales.
 * La barra muestra el nombre de la materia; cuando se repite le suma la
 * comisión.
 */
import { describe, expect, it } from "vitest"
import { etiquetaCurso } from "../src/components/BarraCursos"

const real = {
  comision_id: "c1",
  materia_id: "m1",
  nombre: "Pre Universitario",
  comision_nombre: "Comisión 1",
  comision_codigo: "C1",
}
const test = {
  comision_id: "c2",
  materia_id: "m2",
  nombre: "Pre Universitario",
  comision_nombre: "TEST",
  comision_codigo: "T",
}
const otra = { comision_id: "c3", materia_id: "m3", nombre: "Programación I" }

describe("etiqueta de cada curso en la barra", () => {
  it("con el nombre repetido le suma la comisión", () => {
    const cursos = [real, test, otra]
    expect(etiquetaCurso(real, cursos)).toBe("Pre Universitario · Comisión 1")
    expect(etiquetaCurso(test, cursos)).toBe("Pre Universitario · TEST")
  })

  it("sin nombre de comisión usa el código", () => {
    const sinNombre = { ...test, comision_nombre: null }
    expect(etiquetaCurso(sinNombre, [real, sinNombre])).toBe("Pre Universitario · T")
  })

  it("un nombre que no se repite queda como estaba", () => {
    expect(etiquetaCurso(otra, [real, test, otra])).toBe("Programación I")
  })
})
