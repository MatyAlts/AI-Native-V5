/**
 * Aceptación HU-086, prompt para generar ejercicios PSeInt (orquestador, antes
 * de construir; el constructor no la modifica). Ver el docstring de
 * `packages/pseint/tests/hu086-cadena.test.ts`.
 *
 * C12  La regla de `Definir` del prompt PSeInt enumera Cadena y no Caracter.
 * N04  `caracter` sigue en la lista de nombres prohibidos para variables.
 */
import { describe, expect, it } from "vitest"
import { PROMPT_EJERCICIO_PSEINT } from "../../src/utils/promptsEjercicios"

describe("HU-086 · el prompt de ejercicios PSeInt usa Cadena", () => {
  it("C12 · los tipos son Entero, Real, Cadena, Logico", () => {
    const tipos = PROMPT_EJERCICIO_PSEINT.split("\n").find((l) => l.includes("Tipos:")) ?? ""
    expect(tipos).toContain("Cadena")
    expect(tipos).not.toContain("Caracter")
  })

  it("N04 · caracter sigue prohibido como nombre de variable", () => {
    expect(PROMPT_EJERCICIO_PSEINT).toMatch(/`caracter`/)
  })
})
