/**
 * Aceptación HU-056 (orquestador, antes de construir; el constructor no la
 * modifica). Criterios acordados con Juani el 29/11/2026.
 *
 * ESTE ARCHIVO: la lógica PURA de recorrer los pasos, sin Pyodide.
 *
 * DISEÑO PEDIDO
 * -------------
 * `src/lib/pasoAPasoPython.ts` exporta
 *
 *   crearDepuradorPython(
 *     trazar: (entradas: string[]) => TrazaPython | Promise<TrazaPython>,
 *     opciones: { leer: () => Promise<string> | string; escribir?: (t: string) => void },
 *   ): Promise<ResultadoDepurador>
 *
 * con `TrazaPython` = el JSON del trazador (ver `hu056TrazadorPython.test.ts`)
 * y `ResultadoDepurador` / `Depurador` / `EstadoDepuracion` / `FilaPrueba` los
 * MISMOS tipos de `@platform/pseint` (HU-032). Así la UI del Paso a paso de
 * PSeInt (`BarraPasoAPaso`, `PruebaDeEscritorio`, el resaltado de la línea, el
 * campo «Dato para Leer») sirve tal cual para Python. Semántica, igual que
 * `crearDepurador` de PSeInt:
 *
 *   - Con un SyntaxError (traza sin pasos, `fin.estado = "error"`) devuelve
 *     `{ ok: false, error: { linea, mensaje } }`: no arranca.
 *   - Al crearlo: `estado().linea` = línea de la PRIMERA instrucción, sin
 *     filas. PSeInt no tiene retroceder ni reiniciar: Python tampoco.
 *   - `paso()` ejecuta una instrucción: agrega una fila `{ paso, linea,
 *     ambito, valores, salida }` (valores = variables después del paso) y pasa
 *     su salida a `escribir`. `estado().linea` queda en la próxima.
 *   - Al ejecutar la última, `terminado = true` y `resultado`:
 *       ok        → { estado: "ok", salida, error: null }
 *       error     → { estado: "error_ejecucion", salida, error: { linea, mensaje } }
 *       tope      → { estado: "limite_excedido", salida, error: { linea, mensaje } }
 *   - Si la próxima instrucción es un `input()` sin dato (`fin = pide_dato`),
 *     `estado().linea` es la línea del input y `paso()`: escribe lo que el
 *     paso ya escribió (el prompt), llama a `leer()`, vuelve a `trazar` con
 *     ese dato agregado y ejecuta el paso. `escribir` recibe en total la
 *     salida del paso una sola vez (sin repetir el prompt).
 *   - `continuar()` corre hasta el final, pidiendo los datos que hagan falta.
 *
 * Criterios: C02, C03, C04, C05, C06 desde la lógica pura.
 */
import { describe, expect, it, vi } from "vitest"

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

interface Estado {
  linea: number | null
  terminado: boolean
  resultado: {
    estado: string
    salida: string
    error: { linea: number; mensaje: string } | null
  } | null
}
interface Fila {
  paso: number
  linea: number
  ambito: string
  valores: Record<string, string>
  salida: string
}
interface Depurador {
  estado(): Estado
  paso(): Promise<Estado>
  continuar(): Promise<Estado>
  filas(): Fila[]
}
type Resultado =
  | { ok: true; depurador: Depurador }
  | { ok: false; error: { linea: number; mensaje: string } }
type CrearDepuradorPython = (
  trazar: (entradas: string[]) => Traza | Promise<Traza>,
  opciones: { leer: () => Promise<string> | string; escribir?: (t: string) => void },
) => Promise<Resultado>

async function crear(): Promise<CrearDepuradorPython> {
  const ruta = "../src/lib/pasoAPasoPython"
  const m = (await import(/* @vite-ignore */ ruta).catch((e: unknown) => ({
    __falta: String(e),
  }))) as Record<string, unknown>
  expect(m.__falta, "falta src/lib/pasoAPasoPython.ts").toBeUndefined()
  expect(typeof m.crearDepuradorPython, "falta crearDepuradorPython").toBe("function")
  return m.crearDepuradorPython as CrearDepuradorPython
}

const v = (o: Record<string, string>): Variable[] =>
  Object.entries(o).map(([nombre, valor]) => ({ nombre, valor }))
const P = "programa principal"

/** `x = 3 / y = x * 2 / print("total", y)` */
const TRAZA_SIMPLE: Traza = {
  pasos: [
    { linea: 1, ambito: P, variables: v({ x: "3" }), salida: "" },
    { linea: 2, ambito: P, variables: v({ x: "3", y: "6" }), salida: "" },
    { linea: 3, ambito: P, variables: v({ x: "3", y: "6" }), salida: "total 6\n" },
  ],
  fin: { estado: "ok", linea: null, mensaje: null, salida: "total 6\n" },
}

async function depurador(
  trazar: (entradas: string[]) => Traza,
  leer: () => Promise<string> | string = () => {
    throw new Error("no debería pedir datos")
  },
) {
  const crearDepuradorPython = await crear()
  const escrito: string[] = []
  const r = await crearDepuradorPython(trazar, { leer, escribir: (t) => escrito.push(t) })
  expect(r.ok, "con código válido se crea el depurador").toBe(true)
  return { d: (r as { ok: true; depurador: Depurador }).depurador, escrito }
}

describe("C02 · avanzar de a una instrucción", () => {
  it("arranca en la primera línea, sin filas y sin terminar", async () => {
    const { d } = await depurador(() => TRAZA_SIMPLE)
    expect(d.estado().linea).toBe(1)
    expect(d.estado().terminado).toBe(false)
    expect(d.filas()).toEqual([])
  })

  it("cada paso agrega su fila con los valores después del paso y apunta a la próxima", async () => {
    const { d } = await depurador(() => TRAZA_SIMPLE)
    const e1 = await d.paso()
    expect(e1.linea).toBe(2)
    expect(d.filas()).toEqual([{ paso: 1, linea: 1, ambito: P, valores: { x: "3" }, salida: "" }])
    await d.paso()
    expect(d.filas()[1]).toMatchObject({ paso: 2, linea: 2, valores: { x: "3", y: "6" } })
    expect(d.estado().linea).toBe(3)
  })

  it("después de la última instrucción termina con resultado ok", async () => {
    const { d } = await depurador(() => TRAZA_SIMPLE)
    await d.paso()
    await d.paso()
    const fin = await d.paso()
    expect(fin.terminado).toBe(true)
    expect(fin.linea).toBeNull()
    expect(fin.resultado).toEqual({ estado: "ok", salida: "total 6\n", error: null })
    // Terminado, paso() no hace nada.
    await d.paso()
    expect(d.filas()).toHaveLength(3)
  })

  it("continuar() llega al final con todas las filas", async () => {
    const { d } = await depurador(() => TRAZA_SIMPLE)
    const fin = await d.continuar()
    expect(fin.terminado).toBe(true)
    expect(d.filas().map((f) => f.paso)).toEqual([1, 2, 3])
  })

  it("un programa sin instrucciones termina enseguida", async () => {
    const { d } = await depurador(() => ({
      pasos: [],
      fin: { estado: "ok", linea: null, mensaje: null, salida: "" },
    }))
    expect(d.estado().terminado).toBe(true)
  })
})

describe("C03 · la salida aparece en el paso en que se ejecuta", () => {
  it("escribir recibe la salida recién en el paso del print", async () => {
    const { d, escrito } = await depurador(() => TRAZA_SIMPLE)
    await d.paso()
    await d.paso()
    expect(escrito.join("")).toBe("")
    await d.paso()
    expect(escrito.join("")).toBe("total 6\n")
    expect(d.filas()[2]!.salida).toBe("total 6\n")
  })
})

describe("C04 · input() pide el dato en su paso y lo usa", () => {
  // n = int(input("Numero: ")) / print("doble", n * 2)
  const trazarDoble = (entradas: string[]): Traza => {
    if (entradas.length === 0) {
      return {
        pasos: [],
        fin: { estado: "pide_dato", linea: 1, mensaje: null, salida: "Numero: " },
      }
    }
    const n = Number(entradas[0])
    return {
      pasos: [
        { linea: 1, ambito: P, variables: v({ n: String(n) }), salida: `Numero: ${entradas[0]}\n` },
        { linea: 2, ambito: P, variables: v({ n: String(n) }), salida: `doble ${n * 2}\n` },
      ],
      fin: {
        estado: "ok",
        linea: null,
        mensaje: null,
        salida: `Numero: ${entradas[0]}\ndoble ${n * 2}\n`,
      },
    }
  }

  it("apunta a la línea del input sin pedir nada todavía", async () => {
    const leer = vi.fn(() => "21")
    const { d } = await depurador(trazarDoble, leer)
    expect(d.estado().linea).toBe(1)
    expect(d.estado().terminado).toBe(false)
    expect(leer).not.toHaveBeenCalled()
  })

  it("en el paso del input escribe el prompt, pide el dato, re-traza y lo usa", async () => {
    const trazar = vi.fn(trazarDoble)
    let escritoAlPedir = ""
    const salidas: string[] = []
    const crearDepuradorPython = await crear()
    const r = await crearDepuradorPython(trazar, {
      leer: () => {
        escritoAlPedir = salidas.join("")
        return "21"
      },
      escribir: (t) => salidas.push(t),
    })
    expect(r.ok).toBe(true)
    const d = (r as { ok: true; depurador: Depurador }).depurador
    await d.paso()
    expect(escritoAlPedir).toBe("Numero: ")
    expect(trazar).toHaveBeenLastCalledWith(["21"])
    expect(d.filas()[0]).toMatchObject({ linea: 1, valores: { n: "21" }, salida: "Numero: 21\n" })
    expect(d.estado().linea).toBe(2)
    await d.paso()
    // El prompt se escribió una sola vez.
    expect(salidas.join("")).toBe("Numero: 21\ndoble 42\n")
    expect(d.estado().terminado).toBe(true)
  })

  it("continuar() pide los datos que hagan falta", async () => {
    const leer = vi.fn(() => "5")
    const { d } = await depurador(trazarDoble, leer)
    const fin = await d.continuar()
    expect(leer).toHaveBeenCalledTimes(1)
    expect(fin.resultado?.salida).toContain("doble 10")
  })
})

describe("C05 · el tope termina con el aviso", () => {
  it("resultado limite_excedido con «Se cortó en N pasos»", async () => {
    const pasos: Paso[] = Array.from({ length: 4 }, (_, i) => ({
      linea: i % 2 === 0 ? 2 : 3,
      ambito: P,
      variables: v({ i: String(i) }),
      salida: "",
    }))
    const { d } = await depurador(() => ({
      pasos,
      fin: { estado: "tope", linea: 2, mensaje: "Se cortó en 4 pasos.", salida: "" },
    }))
    const fin = await d.continuar()
    expect(fin.terminado).toBe(true)
    expect(d.filas()).toHaveLength(4)
    expect(fin.resultado?.estado).toBe("limite_excedido")
    expect(fin.resultado?.error?.linea).toBe(2)
    expect(fin.resultado?.error?.mensaje).toMatch(/Se cortó en 4 pasos/)
  })
})

describe("C06 · un error se muestra en el paso donde ocurre, con la línea", () => {
  const TRAZA_ERROR: Traza = {
    pasos: [
      { linea: 1, ambito: P, variables: v({ x: "1" }), salida: "" },
      { linea: 2, ambito: P, variables: v({ x: "1" }), salida: "" },
    ],
    fin: {
      estado: "error",
      linea: 2,
      mensaje: "NameError: name 'z' is not defined",
      salida: "",
    },
  }

  it("no termina antes del paso que falla", async () => {
    const { d } = await depurador(() => TRAZA_ERROR)
    const e = await d.paso()
    expect(e.terminado).toBe(false)
    expect(e.linea).toBe(2)
  })

  it("en el paso que falla termina con error_ejecucion, línea y mensaje", async () => {
    const { d } = await depurador(() => TRAZA_ERROR)
    await d.paso()
    const fin = await d.paso()
    expect(fin.terminado).toBe(true)
    expect(fin.resultado).toEqual({
      estado: "error_ejecucion",
      salida: "",
      error: { linea: 2, mensaje: "NameError: name 'z' is not defined" },
    })
  })

  it("con un SyntaxError no arranca y devuelve la línea", async () => {
    const crearDepuradorPython = await crear()
    const r = await crearDepuradorPython(
      () => ({
        pasos: [],
        fin: {
          estado: "error",
          linea: 2,
          mensaje: "SyntaxError: '(' was never closed",
          salida: "",
        },
      }),
      { leer: () => "" },
    )
    expect(r).toEqual({
      ok: false,
      error: { linea: 2, mensaje: "SyntaxError: '(' was never closed" },
    })
  })
})
