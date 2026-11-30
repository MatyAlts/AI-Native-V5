/**
 * Aceptación HU-056 (orquestador, antes de construir; el constructor no la
 * modifica). Criterios acordados con Juani el 29/11/2026.
 *
 * Historia: «ejecuciones paso a paso en Python». En un ejercicio de Python el
 * editor tiene el botón «Paso a paso», como PSeInt (HU-032), y muestra lo
 * mismo: avanzar de a una instrucción, la línea actual resaltada, el valor de
 * cada variable en cada paso y lo que el programa escribió hasta ahí.
 *
 * ESTE ARCHIVO: el TRAZADOR, el Python que corre en Pyodide. Es Python
 * estándar (`sys.settrace`), así que se prueba DE VERDAD con python3 local
 * (Pyodide 0.26 = Python 3.12; acá, python3 3.12). Ver `_python3.ts`.
 *
 * DISEÑO PEDIDO (el contrato que fijan estas pruebas)
 * ---------------------------------------------------
 * Módulo nuevo `apps/web-student/src/lib/pasoAPasoPython.ts`, que exporta:
 *
 *   - `TRAZADOR_PYTHON: string` — script Python AUTOCONTENIDO (no depende del
 *     watchdog, del override de `input()` ni de `__tutor_ask_input`: no usa
 *     window.prompt). Define
 *       `__tutor_trazar(codigo: str, entradas_json: str, max_pasos: int) -> str`
 *     que corre `codigo` en un namespace NUEVO (no en `globals()`: ahí vive el
 *     preludio), compilado con nombre de archivo propio, y devuelve JSON:
 *       {
 *         "pasos": [ { "linea": int, "ambito": str,
 *                      "variables": [ {"nombre": str, "valor": str} ],
 *                      "salida": str } ],
 *         "fin": { "estado": "ok" | "error" | "tope" | "pide_dato",
 *                  "linea": int | null, "mensaje": str | null, "salida": str }
 *       }
 *     · Un paso = una línea ejecutada del programa del ALUMNO (evento "line"
 *       de settrace sobre su código; nunca líneas del preludio ni del propio
 *       trazador). Un bucle cuenta un paso por vuelta.
 *     · `variables` = las del ámbito del paso DESPUÉS de ejecutarlo (como la
 *       fila de la prueba de escritorio de PSeInt), en el orden en que
 *       aparecieron. En el programa principal, sus globales; dentro de una
 *       función, sus locales. `ambito` = nombre de la función, o
 *       "programa principal". No se muestran: nombres que empiezan con "__" o
 *       "_tutor", módulos importados, funciones ni clases.
 *     · `valor` = `repr` del valor (int, float, str, bool, list, dict, tuple,
 *       None; un str se ve con comillas: 'Ana'); cualquier otro objeto, su
 *       repr. Todo repr se acorta (≤ 200 caracteres).
 *     · `salida` = lo que escribió ESE paso: `print`, y en `input()` el prompt
 *       más el eco del dato y "\n" (como la consola de Ejecutar). La salida
 *       acumulada es la concatenación; `fin.salida` es el total. El `print`
 *       del alumno NO llega al stdout real (Pyodide lo mandaría a la consola
 *       de una).
 *     · `input()` toma los datos de `entradas_json` (lista JSON) en orden. Si
 *       se acaban, el trazador para ahí: `fin.estado = "pide_dato"`,
 *       `fin.linea` = línea del `input()`, ese paso NO entra en `pasos`, y
 *       `fin.salida` incluye el prompt. Así la UI pide el dato de a uno, en el
 *       paso del input (como el `Leer` de PSeInt, HU-042) y vuelve a trazar
 *       con un dato más. Para que el re-trazado repita los pasos previos, el
 *       trazador fija la semilla de `random` al empezar.
 *     · Tope: si el programa quiere ejecutar más de `max_pasos` líneas, para:
 *       `pasos` tiene exactamente `max_pasos`, `fin.estado = "tope"`,
 *       `fin.linea` = la línea que no se ejecutó, `fin.mensaje` contiene
 *       «Se cortó en {max_pasos} pasos».
 *     · Error de Python: `fin.estado = "error"`, `fin.linea` = línea del
 *       alumno donde ocurrió, `fin.mensaje` = "NameError: name 'z' is not
 *       defined" (mismo formato que muestra Ejecutar). La línea que falló es
 *       el último paso. Un SyntaxError no tiene pasos y trae su línea.
 *   - `MAX_PASOS_PYTHON = 2000`.
 *   - `crearDepuradorPython(trazar, opciones)` — la lógica pura de recorrer
 *     los pasos (ver `hu056DepuradorPython.test.ts`).
 *
 * Criterios que cubre este archivo: C02 (variables por paso), C03 (salida en
 * su paso), C04 (input con los datos del alumno), C05 (tope), C06 (error con
 * línea), C07 (sin variables internas).
 */
import { describe, expect, it } from "vitest"
import { correrConPython3 } from "./_python3"

interface Variable {
  nombre: string
  valor: string
}
interface Paso {
  linea: number
  ambito: string
  variables: Variable[]
  salida: string
}
interface Traza {
  pasos: Paso[]
  fin: {
    estado: "ok" | "error" | "tope" | "pide_dato"
    linea: number | null
    mensaje: string | null
    salida: string
  }
}

/** El módulo se importa en tiempo de ejecución: si falta, falla por aserción. */
async function moduloPasoAPaso(): Promise<Record<string, unknown>> {
  const ruta = "../src/lib/pasoAPasoPython"
  const m = (await import(/* @vite-ignore */ ruta).catch((e: unknown) => ({
    __falta: String(e),
  }))) as Record<string, unknown>
  expect(m.__falta, "falta src/lib/pasoAPasoPython.ts").toBeUndefined()
  return m
}

async function trazador(): Promise<string> {
  const m = await moduloPasoAPaso()
  expect(typeof m.TRAZADOR_PYTHON, "TRAZADOR_PYTHON tiene que ser un string").toBe("string")
  return m.TRAZADOR_PYTHON as string
}

async function trazarCrudo(codigo: string, entradas: string[] = [], maxPasos = 2000) {
  const script = await trazador()
  const r = correrConPython3(
    script,
    { __t_codigo: codigo, __t_entradas: JSON.stringify(entradas), __t_max: maxPasos },
    "__tutor_trazar(__t_codigo, __t_entradas, __t_max)",
  )
  expect(typeof r.valor, "__tutor_trazar devuelve un string JSON").toBe("string")
  return { traza: JSON.parse(r.valor as string) as Traza, stdoutCrudo: r.stdoutCrudo }
}

async function trazar(codigo: string, entradas: string[] = [], maxPasos = 2000): Promise<Traza> {
  return (await trazarCrudo(codigo, entradas, maxPasos)).traza
}

const valores = (p: Paso | undefined): Record<string, string> =>
  Object.fromEntries((p?.variables ?? []).map((v) => [v.nombre, v.valor]))

describe("HU-056 · el módulo existe", () => {
  it("exporta TRAZADOR_PYTHON (con __tutor_trazar) y MAX_PASOS_PYTHON = 2000", async () => {
    const m = await moduloPasoAPaso()
    expect(String(m.TRAZADOR_PYTHON)).toContain("def __tutor_trazar(")
    expect(m.MAX_PASOS_PYTHON).toBe(2000)
  })
})

describe("C02 · un paso por línea, con las variables después de ejecutarla", () => {
  it("x = 3 en el paso 1, y = 6 después de y = x * 2", async () => {
    const t = await trazar("x = 3\ny = x * 2\n")
    expect(t.pasos.map((p) => p.linea)).toEqual([1, 2])
    expect(valores(t.pasos[0])).toEqual({ x: "3" })
    expect(valores(t.pasos[1])).toEqual({ x: "3", y: "6" })
    expect(t.fin.estado).toBe("ok")
    expect(t.fin.linea).toBeNull()
  })

  it("los valores son repr: un str con comillas, listas y None tal cual", async () => {
    const t = await trazar("nombre = 'Ana'\nl = [1, 2]\nn = None\nok = True\nr = 2.5\n")
    expect(valores(t.pasos.at(-1))).toEqual({
      nombre: "'Ana'",
      l: "[1, 2]",
      n: "None",
      ok: "True",
      r: "2.5",
    })
  })

  it("un bucle da un paso por vuelta (cabecera y cuerpo)", async () => {
    const t = await trazar("s = 0\nfor i in range(3):\n    s = s + i\n")
    expect(t.pasos.map((p) => p.linea)).toEqual([1, 2, 3, 2, 3, 2, 3, 2])
    expect(valores(t.pasos.at(-1))).toEqual({ s: "3", i: "2" })
  })

  it("dentro de una función muestra sus locales y su nombre como ámbito", async () => {
    const codigo = "def doble(n):\n    r = n * 2\n    return r\nx = doble(4)\nprint(x)\n"
    const t = await trazar(codigo)
    const enFuncion = t.pasos.filter((p) => p.ambito === "doble")
    expect(enFuncion.map((p) => p.linea)).toEqual([2, 3])
    expect(valores(enFuncion[0])).toEqual({ n: "4", r: "8" })
    const ultimo = t.pasos.at(-1)!
    expect(ultimo.linea).toBe(5)
    expect(ultimo.ambito).toBe("programa principal")
    expect(valores(ultimo)).toEqual({ x: "8" })
  })
})

describe("C03 · la salida de print aparece en el paso en que se ejecuta", () => {
  it("cada paso trae solo lo que escribió él", async () => {
    const t = await trazar('x = 3\nprint("hola")\nprint("x vale", x)\n')
    expect(t.pasos.map((p) => p.salida)).toEqual(["", "hola\n", "x vale 3\n"])
    expect(t.fin.salida).toBe("hola\nx vale 3\n")
  })

  it("el print del alumno no se escapa al stdout real", async () => {
    const { stdoutCrudo } = await trazarCrudo('print("se escapa")\n')
    expect(stdoutCrudo).not.toContain("se escapa")
  })
})

describe("C04 · input() usa los datos que da el alumno", () => {
  const PIDE = 'n = int(input("Numero: "))\nprint("doble", n * 2)\n'

  it("sin datos, para en la línea del input con el prompt escrito", async () => {
    const t = await trazar(PIDE, [])
    expect(t.pasos).toEqual([])
    expect(t.fin.estado).toBe("pide_dato")
    expect(t.fin.linea).toBe(1)
    expect(t.fin.salida).toBe("Numero: ")
  })

  it("con el dato, lo usa y hace eco como la consola", async () => {
    const t = await trazar(PIDE, ["21"])
    expect(t.fin.estado).toBe("ok")
    expect(valores(t.pasos[0])).toEqual({ n: "21" })
    expect(t.pasos[0]!.salida).toBe("Numero: 21\n")
    expect(t.pasos[1]!.salida).toBe("doble 42\n")
  })

  it("con datos de menos, para en el input que falta", async () => {
    const t = await trazar('a = input("a: ")\nb = input("b: ")\nprint(a + b)\n', ["x"])
    expect(t.fin.estado).toBe("pide_dato")
    expect(t.fin.linea).toBe(2)
    expect(t.pasos.map((p) => p.linea)).toEqual([1])
  })

  it("re-trazar con un dato más repite los pasos previos (aun con random)", async () => {
    const codigo = "import random\nn = random.randint(1, 10**9)\nx = input()\n"
    const a = await trazar(codigo, [])
    const b = await trazar(codigo, ["listo"])
    expect(a.fin.estado).toBe("pide_dato")
    expect(b.pasos.slice(0, a.pasos.length)).toEqual(a.pasos)
    expect(valores(b.pasos.at(-1)).x).toBe("'listo'")
  })
})

describe("C05 · un bucle infinito se corta en el tope, sin colgar", () => {
  it("para en max_pasos con el aviso", async () => {
    const t = await trazar("i = 0\nwhile True:\n    i += 1\n", [], 50)
    expect(t.pasos).toHaveLength(50)
    expect(t.fin.estado).toBe("tope")
    expect([2, 3]).toContain(t.fin.linea)
    expect(t.fin.mensaje ?? "").toMatch(/Se cortó en 50 pasos/)
  })

  it("también un bucle de una sola línea", async () => {
    const t = await trazar("while True: pass\n", [], 30)
    expect(t.fin.estado).toBe("tope")
    expect(t.pasos).toHaveLength(30)
  })
})

describe("C06 · un error de Python se muestra en el paso donde ocurre, con la línea", () => {
  it("NameError en la línea 2", async () => {
    const t = await trazar("x = 1\nprint(z)\nprint('nunca')\n")
    expect(t.fin.estado).toBe("error")
    expect(t.fin.linea).toBe(2)
    expect(t.fin.mensaje).toBe("NameError: name 'z' is not defined")
    expect(t.pasos.map((p) => p.linea)).toEqual([1, 2])
    expect(t.fin.salida).not.toContain("nunca")
  })

  it("un error dentro de una función trae la línea del alumno donde ocurrió", async () => {
    const t = await trazar("def f(a):\n    return a / 0\nf(1)\n")
    expect(t.fin.estado).toBe("error")
    expect(t.fin.linea).toBe(2)
    expect(t.fin.mensaje).toMatch(/^ZeroDivisionError: /)
  })

  it("un SyntaxError no tiene pasos y trae su línea", async () => {
    const t = await trazar("x = 1\nprint('hola'\n")
    expect(t.pasos).toEqual([])
    expect(t.fin.estado).toBe("error")
    expect(t.fin.linea).toBeGreaterThanOrEqual(2)
    expect(t.fin.mensaje ?? "").toMatch(/^SyntaxError/)
  })
})

describe("C07 · no muestra variables internas del preludio ni del trazador", () => {
  it("solo las variables del alumno, aunque el preludio tenga globales", async () => {
    const script = await trazador()
    // Un preludio con globales, como el bootstrap real de Pyodide.
    const preludio = `_tutor_watchdog = {"deadline": None}\n__tutor_algo = 1\nimport sys as _tutor_sys\n${script}`
    const r = correrConPython3(
      preludio,
      { __t_codigo: "x = 3\ny = x * 2\n", __t_entradas: "[]", __t_max: 2000 },
      "__tutor_trazar(__t_codigo, __t_entradas, __t_max)",
    )
    const t = JSON.parse(r.valor as string) as Traza
    for (const p of t.pasos) {
      for (const v of p.variables) {
        expect(v.nombre, `variable interna visible: ${v.nombre}`).toMatch(/^[a-zA-Z]\w*$/)
      }
    }
    expect(t.pasos.at(-1)!.variables.map((v) => v.nombre)).toEqual(["x", "y"])
  })

  it("no muestra módulos importados ni funciones", async () => {
    const t = await trazar(
      "import math\ndef doble(n):\n    return n * 2\nr = doble(math.floor(2.7))\nprint(r)\n",
    )
    expect(t.fin.estado).toBe("ok")
    expect(t.pasos.at(-1)!.variables.map((v) => v.nombre)).toEqual(["r"])
  })
})
