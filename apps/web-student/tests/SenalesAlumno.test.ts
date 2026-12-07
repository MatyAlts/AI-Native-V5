/**
 * Las señales de «Mi progreso» le hablan al alumno, no al docente
 * (revisión del Pre, 07/12/2026).
 *
 * El backend manda el texto del panel docente («vale la pena conversar con el
 * estudiante», «está entre el 25% de la comisión…»). `señalesParaAlumno`
 * traduce cada código a una versión en segunda persona y sin ranking.
 */
import { describe, expect, it } from "vitest"
import { señalesParaAlumno } from "../src/lib/senalesAlumno"

describe("señalesParaAlumno", () => {
  it("traduce el cuartil bajo a un texto para el alumno, sin comparar con la comisión", () => {
    const [s, ...resto] = señalesParaAlumno([{ code: "bottom_quartile", severity: "low" }])
    expect(resto).toHaveLength(0)
    expect(s?.title).toBe("Tomate tu tiempo, y pedí ayuda si la necesitás")
    expect(s?.detail).toContain("cada uno tiene su ritmo")
    expect(s?.severity).toBe("low")
    // Nada del texto docente ni de la comparación con la cohorte.
    const texto = `${s?.title} ${s?.detail}`
    expect(texto).not.toMatch(/25%|la mayoría|el estudiante|comisión/i)
  })

  it("las dos alertas de cohorte se muestran una sola vez, con la severidad más alta", () => {
    const señales = señalesParaAlumno([
      { code: "bottom_quartile", severity: "low" },
      { code: "regresion_vs_cohorte", severity: "high" },
    ])
    expect(señales).toHaveLength(1)
    expect(señales[0]?.key).toBe("ritmo")
    expect(señales[0]?.severity).toBe("high")
  })

  it("la pendiente negativa tiene su propio texto", () => {
    const señales = señalesParaAlumno([
      { code: "bottom_quartile", severity: "low" },
      { code: "slope_negativo_significativo", severity: "medium" },
    ])
    expect(señales.map((s) => s.key)).toEqual(["ritmo", "reflexion"])
    expect(señales[1]?.title).toBe("En tus últimos ejercicios pensaste menos con el tutor")
  })

  it("un código desconocido no se muestra", () => {
    const señales = señalesParaAlumno([
      { code: "alerta_nueva_del_backend", severity: "high" },
      { code: "slope_negativo_significativo", severity: "low" },
    ])
    expect(señales.map((s) => s.key)).toEqual(["reflexion"])
  })
})
