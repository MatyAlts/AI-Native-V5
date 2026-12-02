/**
 * HU-056 · prueba de apoyo del constructor (no es la aceptación): el corte del
 * Paso a paso de Python no se lo puede tragar el alumno.
 *
 * `sys.settrace` se desactiva solo cuando la función de traza levanta una
 * excepción: si el alumno la atrapa con `except:` pelado o `except
 * BaseException`, el programa sigue SIN traza y un `while True` cuelga la
 * pestaña. El trazador tiene que cortar igual, con el aviso del tope o con el
 * pedido de dato. Corre con python3 local, como la aceptación.
 */
import { spawnSync } from "node:child_process"
import { describe, expect, it } from "vitest"
import { TRAZADOR_PYTHON } from "../src/lib/pasoAPasoPython"

interface Traza {
  pasos: { linea: number }[]
  fin: { estado: string; linea: number | null; mensaje: string | null; salida: string }
}

// Corre el trazador con python3 y un timeout corto: si el corte se lo traga el
// alumno, el programa no termina y eso tiene que fallar por aserción.
const DRIVER = `
import json, sys
d = json.loads(sys.stdin.read())
ns = {}
exec(d["trazador"], ns)
sys.__stdout__.write(ns["__tutor_trazar"](d["codigo"], d["entradas"], d["max"]))
`

function trazar(codigo: string, entradas: string[] = [], max = 50): Traza {
  const r = spawnSync("python3", ["-I", "-c", DRIVER], {
    input: JSON.stringify({
      trazador: TRAZADOR_PYTHON,
      codigo,
      entradas: JSON.stringify(entradas),
      max,
    }),
    encoding: "utf-8",
    timeout: 5_000,
  })
  expect(
    r.error?.message ?? null,
    "el trazador no terminó: el corte se lo tragó el alumno",
  ).toBeNull()
  expect(r.status, r.stderr).toBe(0)
  return JSON.parse(r.stdout) as Traza
}

describe("HU-056 · el tope no se lo traga un except del alumno", () => {
  it("except pelado dentro de while True", () => {
    const t = trazar("while True:\n  try:\n    x = 1\n  except:\n    pass\n")
    expect(t.fin.estado).toBe("tope")
    expect(t.pasos).toHaveLength(50)
    expect(t.fin.mensaje ?? "").toMatch(/Se cortó en 50 pasos/)
  })

  it("except BaseException con continue", () => {
    const t = trazar(
      "n = 0\nwhile True:\n  try:\n    n += 1\n  except BaseException:\n    continue\n",
    )
    expect(t.fin.estado).toBe("tope")
    expect(t.pasos).toHaveLength(50)
  })

  it("un finally con continue tampoco lo traga", () => {
    const t = trazar("while True:\n  try:\n    x = 1\n  finally:\n    continue\n")
    expect(t.fin.estado).toBe("tope")
  })

  it("el except dentro de una función, llamada en bucle", () => {
    const t = trazar(
      "def f():\n  try:\n    return 1\n  except:\n    return 0\nwhile True:\n  try:\n    f()\n  except:\n    pass\n",
    )
    expect(t.fin.estado).toBe("tope")
    expect(t.pasos).toHaveLength(50)
  })

  it("el pedido de dato tampoco se lo traga un except pelado", () => {
    const t = trazar(
      'while True:\n  try:\n    n = int(input("n: "))\n    break\n  except:\n    print("mal")\n',
    )
    expect(t.fin.estado).toBe("pide_dato")
    expect(t.fin.linea).toBe(3)
    expect(t.fin.salida).toBe("n: ")
  })

  it("un except del alumno sigue funcionando cuando no hay corte", () => {
    const t = trazar("try:\n  x = 1 / 0\nexcept:\n  x = -1\nprint(x)\n")
    expect(t.fin.estado).toBe("ok")
    expect(t.fin.salida).toBe("-1\n")
  })
})
