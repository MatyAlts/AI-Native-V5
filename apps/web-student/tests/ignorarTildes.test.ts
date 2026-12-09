/**
 * ignorar-tildes-en-tests · el camino del alumno.
 *
 * La tabla compartida prueba el corrector suelto. Esto prueba lo que el alumno
 * ve: que la opcion del caso cambie el verde de Probar (y con el el conteo que
 * viaja al CTR), y que el aviso "coincide salvo por las tildes" aparezca solo
 * cuando corresponde y nunca cambie el veredicto.
 */
import { describe, expect, it } from "vitest"
import {
  difiereSoloEnTildes,
  explicarDiferencia,
  explicarDiferenciaSinTildes,
  muestraAvisoSoloTildes,
} from "../src/lib/primeraDiferencia"
import {
  type TestCaseResult,
  contarTests,
  resolverVeredictosPython,
} from "../src/lib/veredictoTests"

const ESPERADO = "Ingrese el número: El doble es 14"
const SIN_TILDE = "Ingrese el numero: El doble es 14"

function caso(comparacion: string, extra: Partial<TestCaseResult> = {}): TestCaseResult {
  return {
    id: "t1",
    name: "Pide el número",
    type: "stdin_stdout",
    passed: false,
    expected: ESPERADO,
    actual: comparacion,
    comparacion,
    stdin: "7",
    error: null,
    ...extra,
  }
}

describe("veredicto de Probar (Python)", () => {
  it("con la opcion prendida, la salida sin tildes pasa y cuenta como pasada", () => {
    const r = resolverVeredictosPython([caso(SIN_TILDE, { ignorar_tildes: true })])
    expect(r[0]?.passed).toBe(true)
    expect(contarTests(r)).toMatchObject({ total: 1, passed: 1, failed: 0 })
  })

  it("con la opcion apagada (o ausente), falla como siempre", () => {
    expect(resolverVeredictosPython([caso(SIN_TILDE)])[0]?.passed).toBe(false)
    expect(resolverVeredictosPython([caso(SIN_TILDE, { ignorar_tildes: false })])[0]?.passed).toBe(
      false,
    )
  })
})

describe("difiereSoloEnTildes", () => {
  it.each([
    ["falta tilde", ESPERADO, SIN_TILDE, true],
    ["ñ como n", "Ingrese el año", "Ingrese el ano", true],
    ["iguales no es 'solo tildes'", ESPERADO, ESPERADO, false],
    ["falta una palabra", ESPERADO, "Ingrese numero: El doble es 14", false],
    ["mayuscula distinta", "Área", "area", false],
  ])("%s", (_n, esperado, obtenido, sale) => {
    expect(difiereSoloEnTildes(esperado, obtenido)).toBe(sale)
  })
})

describe("muestraAvisoSoloTildes", () => {
  it("caso fallado solo por tildes con la opcion apagada: muestra el aviso", () => {
    expect(muestraAvisoSoloTildes(caso(SIN_TILDE))).toBe(true)
  })

  it("falla por otra cosa: no hay aviso", () => {
    expect(muestraAvisoSoloTildes(caso("Ingrese numero: El doble es 14"))).toBe(false)
  })

  it("el programa termino con error: la salida esta truncada, no hay aviso", () => {
    expect(muestraAvisoSoloTildes(caso(SIN_TILDE, { error: "EOFError" }))).toBe(false)
  })

  it("caso que pasa: no hay aviso", () => {
    expect(muestraAvisoSoloTildes(caso(ESPERADO, { passed: true }))).toBe(false)
  })

  it("con la opcion prendida nunca es 'solo tildes'", () => {
    expect(muestraAvisoSoloTildes(caso(SIN_TILDE, { ignorar_tildes: true }))).toBe(false)
  })

  it("un caso con assert no lleva el aviso", () => {
    expect(muestraAvisoSoloTildes(caso(SIN_TILDE, { type: "pytest_assert" }))).toBe(false)
  })

  it("el aviso no cambia el veredicto ni los conteos", () => {
    const r = resolverVeredictosPython([caso(SIN_TILDE)])
    expect(muestraAvisoSoloTildes(r[0] as TestCaseResult)).toBe(true)
    expect(contarTests(r)).toMatchObject({ total: 1, passed: 0, failed: 1 })
  })
})

describe("explicarDiferenciaSinTildes", () => {
  it("con la opcion prendida no señala una tilde que se perdona", () => {
    const obtenido = "Ingrese numero: El doble es 14"
    expect(explicarDiferencia(ESPERADO, obtenido)).not.toBeNull()
    const sinTildes = explicarDiferenciaSinTildes(ESPERADO, obtenido) ?? ""
    expect(sinTildes).not.toMatch(/tilde/i)
    expect(sinTildes).not.toBe("")
  })
})
