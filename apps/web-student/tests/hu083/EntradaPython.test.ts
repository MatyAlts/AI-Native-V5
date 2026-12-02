/**
 * Aceptación HU-083 · parte Python (orquestador, antes de construir; el
 * constructor no la modifica).
 *
 * Corrida 07: en Python, `input()` abre `window.prompt`, un cuadro nativo que
 * congela la pestaña (a un agente se la trabó unos 3 minutos). PSeInt ya pide
 * el dato en un campo de la consola (HU-042) porque su intérprete es
 * asíncrono; Pyodide no lo es.
 *
 * DISEÑO PEDIDO: «volver a correr con los datos». El programa corre con una
 * lista de datos ya escritos. Si pide uno más de los que hay, la corrida se
 * detiene y avisa qué pidió; el editor muestra un campo en la consola, el
 * alumno escribe el dato y el programa se vuelve a correr desde el principio
 * con un dato más. Para que la repetición muestre lo mismo, `random` arranca
 * con la misma semilla en cada pasada.
 *
 * Módulo nuevo `apps/web-student/src/lib/entradaPython.ts`, que exporta
 *   - `ENTRADA_PYTHON: string`, Python estándar que define
 *       `__tutor_correr_con_entradas(codigo, entradas_json, semilla, max_segundos) -> str`
 *     y devuelve JSON:
 *       { "estado": "ok" | "error" | "pide_dato",
 *         "salida": str,          # lo que el programa mostró, con el eco
 *                                  # de cada dato usado: prompt + valor + "\n"
 *         "prompt": str | null,   # en "pide_dato": el texto del input() pendiente
 *         "mensaje": str | null } # en "error": tipo y texto de la excepción
 *     · `input()` toma los datos de `entradas_json` (lista JSON) en orden.
 *     · Al llamar `random` lo hace con `random.seed(semilla)` aplicado antes
 *       de correr.
 *     · Si pasa `max_segundos`, termina con "error" y un mensaje que dice
 *       «tiempo».
 *     · Corre en un namespace nuevo; lo que el programa imprime va a `salida`,
 *       no al stdout real.
 *
 * Se prueba con python3 real (`tests/_python3.ts`), como HU-056.
 *
 * C01  Pide los datos de a uno, con su prompt, y con todos termina bien.
 * C02  Con la misma semilla, `random` da lo mismo en cada pasada.
 * N01  Un bucle infinito termina por tiempo, con mensaje.
 * N02  Una excepción del alumno sale como error con su tipo y la salida previa.
 * N03  Lo que imprime el programa no sale por el stdout real.
 */
import { describe, expect, it } from "vitest"
import { correrConPython3 } from "../_python3"

async function script(): Promise<string> {
  const ruta = "../../src/lib/entradaPython"
  const m = (await import(/* @vite-ignore */ ruta).catch((e: unknown) => ({
    __falta: String(e),
  }))) as Record<string, unknown>
  expect(m.__falta, "falta src/lib/entradaPython.ts").toBeUndefined()
  expect(typeof m.ENTRADA_PYTHON, "ENTRADA_PYTHON tiene que ser un string").toBe("string")
  return m.ENTRADA_PYTHON as string
}

interface Corrida {
  estado: string
  salida: string
  prompt: string | null
  mensaje: string | null
}

async function correr(codigo: string, entradas: string[], semilla = 7, maxSeg = 3) {
  const r = correrConPython3(
    await script(),
    { __t_c: codigo, __t_e: JSON.stringify(entradas), __t_s: semilla, __t_m: maxSeg },
    "__tutor_correr_con_entradas(__t_c, __t_e, __t_s, __t_m)",
  )
  return { corrida: JSON.parse(r.valor as string) as Corrida, stdout: r.stdoutCrudo }
}

const SUMA = `a = int(input("Ingresá a: "))
b = int(input("Ingresá b: "))
print("La suma es", a + b)
`

describe("HU-083 · input() de Python con los datos ya escritos", () => {
  it("C01 · pide de a un dato, con su prompt, y con todos termina", async () => {
    const r0 = (await correr(SUMA, [])).corrida
    expect(r0.estado).toBe("pide_dato")
    expect(r0.prompt).toBe("Ingresá a: ")

    const r1 = (await correr(SUMA, ["3"])).corrida
    expect(r1.estado).toBe("pide_dato")
    expect(r1.prompt).toBe("Ingresá b: ")
    expect(r1.salida).toContain("Ingresá a: 3\n")

    const r2 = (await correr(SUMA, ["3", "4"])).corrida
    expect(r2.estado).toBe("ok")
    expect(r2.salida).toContain("Ingresá a: 3\n")
    expect(r2.salida).toContain("Ingresá b: 4\n")
    expect(r2.salida).toContain("La suma es 7")
  })

  it("C02 · con la misma semilla random da lo mismo en cada pasada", async () => {
    const codigo = `import random
secreto = random.randint(1, 1000000)
print("secreto", secreto)
x = input("Adiviná: ")
`
    const a = (await correr(codigo, [], 42)).corrida
    const b = (await correr(codigo, ["5"], 42)).corrida
    const linea = (s: string) => s.split("\n").find((l) => l.startsWith("secreto")) ?? "?"
    expect(linea(a.salida)).not.toBe("?")
    expect(linea(a.salida)).toBe(linea(b.salida))
  })

  it("N01 · un bucle infinito termina por tiempo", async () => {
    const r = (await correr("while True:\n    pass\n", [], 7, 1)).corrida
    expect(r.estado).toBe("error")
    expect(r.mensaje ?? "").toMatch(/tiempo/i)
  })

  it("N02 · una excepción sale como error con su tipo y lo que se mostró antes", async () => {
    const r = (await correr('print("antes")\nn = int(input("Número: "))\n', ["hola"])).corrida
    expect(r.estado).toBe("error")
    expect(r.mensaje ?? "").toContain("ValueError")
    expect(r.salida).toContain("antes")
  })

  it("N03 · lo que imprime el programa no sale por el stdout real", async () => {
    const { corrida, stdout } = await correr('print("hola mundo")\n', [])
    expect(corrida.estado).toBe("ok")
    expect(corrida.salida).toContain("hola mundo")
    expect(stdout).not.toContain("hola mundo")
  })
})
