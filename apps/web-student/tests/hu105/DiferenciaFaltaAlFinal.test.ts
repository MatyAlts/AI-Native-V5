/**
 * Aceptación HU-105 · Probar dice qué falta cuando al alumno le falta texto al
 * final de una palabra (orquestador, antes de construir).
 *
 * Piloto 08/12/2026: cuando faltaba texto al final, la diferencia mostraba las
 * dos palabras («se esperaba «nombre:» y salió «nombre»») y no lo que faltaba.
 * Al alumno que no lee le pasó en cuatro ejercicios y en uno «corrigió» para el
 * lado equivocado. Reproducido con `explicarDiferencia`.
 *
 * C01  Si la salida es el comienzo de lo esperado y lo que falta empieza pegado
 *      a la última palabra, el mensaje nombra exactamente lo que falta
 *      («: Ana», «: 300») y no habla de «se esperaba … y salió …».
 * N01  Si falta una palabra entera, sigue diciendo «falta «Ana»».
 * N02  Si la salida trae de MÁS, no dice que falta.
 */
import { describe, expect, it } from "vitest"
import { explicarDiferencia } from "../../src/lib/primeraDiferencia"

describe("HU-105 · Probar cuando falta texto al final", () => {
  it("C01: nombra lo que falta, pegado a la última palabra", () => {
    const a = explicarDiferencia("Ingresá tu nombre: Ana", "Ingresá tu nombre") ?? ""
    expect(a).toContain("«: Ana»")
    expect(a).not.toMatch(/se esperaba/i)
    const b = explicarDiferencia("El vuelto es: 300", "El vuelto es") ?? ""
    expect(b).toContain("«: 300»")
    expect(b).not.toMatch(/se esperaba/i)
  })

  it("N01: una palabra entera que falta se sigue nombrando", () => {
    expect(explicarDiferencia("Hola Ana", "Hola")).toContain("«Ana»")
  })

  it("N02: si sobra, no dice que falta", () => {
    const m = explicarDiferencia("Nombre", "Nombre:") ?? ""
    expect(m).not.toMatch(/falta/i)
    expect(m).toContain(":")
  })
})
