/**
 * ignorar-tildes-en-tests · "Probar" del docente en PSeInt respeta la opcion del caso.
 *
 * Python lo cubre la tabla compartida via `evaluateCase`; PSeInt tiene su propio
 * runner (`runTestCasesPseint`) y si no le pasara la opcion, el docente veria
 * rojo un ejercicio que la cohorte pasa en verde.
 */
import { describe, expect, it } from "vitest"
import type { TestCaseEjercicio } from "../src/lib/api"
import { runTestCasesPseint } from "../src/lib/pseintRunner"

const FUENTE = 'Algoritmo saludo\n\tEscribir "Ingrese el numero"\nFinAlgoritmo\n'

function casos(ignorarTildes?: boolean): TestCaseEjercicio[] {
  return [
    {
      id: "c1",
      name: "caso 1",
      type: "stdin_stdout",
      code: "",
      expected: "Ingrese el número",
      is_public: true,
      weight: 1,
      ...(ignorarTildes === undefined ? {} : { ignorar_tildes: ignorarTildes }),
    },
  ]
}

describe("Probar PSeInt con ignorar_tildes", () => {
  it("prendida: la salida sin tilde pasa", async () => {
    const [r] = await runTestCasesPseint(FUENTE, casos(true))
    expect(r?.status).toBe("pass")
  })

  it("apagada o ausente: falla como siempre", async () => {
    const [a] = await runTestCasesPseint(FUENTE, casos(false))
    const [b] = await runTestCasesPseint(FUENTE, casos())
    expect(a?.status).toBe("fail")
    expect(b?.status).toBe("fail")
  })
})
