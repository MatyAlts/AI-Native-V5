/**
 * Aceptación HU-059 + HU-061 (orquestador, antes de construir; el constructor
 * no la modifica). Criterios acordados con Juani el 29/11/2026.
 *
 * C01/C02  El "Probar ejercicio" del docente corre PSeInt con el perfil de la
 *          plataforma, igual que el alumno: `x = 5` asigna y una variable sin
 *          Definir es un error con el mensaje claro.
 */
import { describe, expect, it } from "vitest"
import type { TestCaseEjercicio } from "../src/lib/api"
import { runTestCasesPseint } from "../src/lib/pseintRunner"

const CASO: TestCaseEjercicio[] = [
  {
    id: "c1",
    name: "caso 1",
    type: "stdin_stdout",
    code: "3",
    expected: "6",
    is_public: true,
    weight: 1,
  },
]

describe("Probar del docente con el perfil de la plataforma", () => {
  it("`=` asigna", async () => {
    const fuente =
      "Algoritmo doble\n\tDefinir n Como Entero\n\tLeer n\n\tn = n * 2\n\tEscribir n\nFinAlgoritmo\n"
    const [r] = await runTestCasesPseint(fuente, CASO)
    expect(r!.status).toBe("pass")
  })

  it("una variable sin Definir es error, con el mensaje claro y la línea", async () => {
    const fuente = "Algoritmo doble\n\tLeer n\n\tEscribir n * 2\nFinAlgoritmo\n"
    const [r] = await runTestCasesPseint(fuente, CASO)
    expect(r!.status).toBe("error")
    expect(r!.error).toContain("Línea 2")
    expect(r!.error).toContain("La variable n se usa sin definir")
  })
})
