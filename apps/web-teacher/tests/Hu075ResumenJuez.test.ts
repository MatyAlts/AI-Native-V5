/**
 * HU-075 (ajuste de la verificación en navegador, 01/12): el párrafo «En
 * resumen» del juez mostraba los códigos internos de su codebook — «(P7)»,
 * «(mensaje 12, P2)» — que al docente no le dicen nada. Se sacan las
 * referencias entre paréntesis que llevan un código Pn; el texto crudo sigue
 * entero en «Ver el detalle técnico».
 */
import { describe, expect, it } from "vitest"
import { sinCodigosInternos } from "../src/utils/veredicto"

describe("sinCodigosInternos", () => {
  it("saca las referencias entre paréntesis con códigos Pn", () => {
    const crudo =
      "Hay eventos de código (P7) y las respuestas del tutor se producen también (P8). Propone las 4 variables (mensaje 1, P2), pide ayuda (mensaje 12, P2) y verifica (P4, P5)."
    expect(sinCodigosInternos(crudo)).toBe(
      "Hay eventos de código y las respuestas del tutor se producen también. Propone las 4 variables, pide ayuda y verifica.",
    )
  })

  it("no toca paréntesis sin códigos ni palabras que empiezan con P", () => {
    const texto = "Usa Python (en PSeInt también) y prueba con P10 casos."
    expect(sinCodigosInternos(texto)).toBe(texto)
  })
})
