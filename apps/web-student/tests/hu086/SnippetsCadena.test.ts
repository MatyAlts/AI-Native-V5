/**
 * Aceptación HU-086, editor del alumno (orquestador, antes de construir; el
 * constructor no la modifica). Ver el docstring de
 * `packages/pseint/tests/hu086-cadena.test.ts`.
 *
 * C11  El autocompletado de `Definir` ofrece Cadena (no Caracter) y su ayuda
 *      dice Cadena.
 * N03  `Caracter` sigue resaltado como palabra del lenguaje (anda igual).
 */
import { describe, expect, it } from "vitest"
import { PSEINT_MONARCH, PSEINT_SNIPPETS } from "../../src/lib/pseintSnippets"

describe("HU-086 · el editor sugiere Cadena", () => {
  it("C11 · el snippet de Definir ofrece Cadena", () => {
    const definir = PSEINT_SNIPPETS.find((s) => s.label === "Definir")
    expect(definir).toBeDefined()
    const texto = JSON.stringify(definir)
    expect(texto).toContain("Cadena")
    expect(texto).not.toContain("Caracter")
  })

  it("N03 · Caracter sigue siendo palabra del lenguaje", () => {
    expect(JSON.stringify(PSEINT_MONARCH)).toContain("Caracter")
  })
})
