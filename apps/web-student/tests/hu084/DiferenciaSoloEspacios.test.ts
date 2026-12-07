/**
 * Cuando la salida solo difiere en los espacios, el mensaje lo dice.
 *
 * Caso real (revisión de la comisión Test del Pre, 07/12/2026): el alumno
 * escribió `Escribir consumo, "kWh "` en vez de `Escribir consumo, " kWh"`. La
 * salida era «250kWh » y se esperaba «250 kWh». La fila «Diferencia» decía
 * «Se esperaba «250» y salió «250kWh»», que no dice que el problema es un
 * espacio: el alumno miraba el número.
 *
 * C01  Espacio corrido de lugar: dice que falta un espacio y nombra al lado de qué.
 * C02  Si el espacio está corrido (falta en un lugar y sobra en otro), dice
 *      las dos cosas y avisa que las pruebas comparan los espacios tal cual.
 * C03  Un espacio de más en el medio de un texto largo: dice que sobra.
 * N01  Si cambian letras, NO dice que es un problema de espacios.
 */
import { describe, expect, it } from "vitest"
import { explicarDiferencia } from "../../src/lib/primeraDiferencia"

describe("la diferencia que es solo de espacios se nombra como tal", () => {
  it("C01 · el espacio corrido de «kWh»: dice que falta un espacio después de «250»", () => {
    const t = explicarDiferencia("Consumo: 250 kWh\n", "Consumo: 250kWh \n")
    expect(t).toMatch(/te falta un espacio después de «250»/i)
    expect(t).not.toMatch(/se esperaba «250» y salió/i)
  })

  it("C02 · en el espacio corrido dice también dónde sobra y que los espacios cuentan", () => {
    const t = explicarDiferencia("Consumo: 250 kWh", "Consumo: 250kWh ")
    // El espacio final lo perdona la comparación: sin él es solo «falta».
    const corrido = explicarDiferencia("Total: 250 kWh.", "Total: 250kWh .")
    expect(corrido).toMatch(/te falta un espacio después de «250»/i)
    expect(corrido).toMatch(/te sobra un espacio después de «250kWh»/i)
    expect(corrido).toMatch(/espacios tal cual/i)
    expect(t).toMatch(/te falta un espacio/i)
  })

  it("C03 · un espacio de más en el medio", () => {
    const t = explicarDiferencia("El precio final es 300 pesos", "El precio  final es 300 pesos")
    expect(t).toMatch(/te sobra un espacio/i)
  })

  it("N01 · si cambian letras no lo atribuye a los espacios", () => {
    const t = explicarDiferencia("Total 250 kWh", "Total 250 kwh")
    expect(t).not.toMatch(/espacios tal cual/i)
  })
})
