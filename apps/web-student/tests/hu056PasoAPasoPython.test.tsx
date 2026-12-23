/**
 * Aceptación HU-056 (orquestador, antes de construir; el constructor no la
 * modifica). Criterios acordados con Juani el 29/11/2026.
 *
 * ESTE ARCHIVO: la UI del editor. En un ejercicio de Python aparece el botón
 * «Paso a paso» y se ve lo mismo que en PSeInt (HU-032): la barra con
 * «Siguiente paso», «Continuar» y «Detener», la línea resaltada en el editor,
 * la tabla «Prueba de escritorio» y la salida en la consola.
 *
 * CÓMO SE PRUEBA
 * --------------
 * Pyodide se reemplaza por un doble que corre el Python DE VERDAD con
 * python3 local: carga `TRAZADOR_PYTHON` (de `src/lib/pasoAPasoPython.ts`),
 * define los valores que el componente pasó con `pyodide.globals.set(...)` y
 * devuelve el valor de la última expresión del código que el componente le
 * da a `runPythonAsync`. El resto del bootstrap (watchdog, input, runner de
 * Probar) lo ignora, como `_pyodideFake.ts`.
 *
 * CONTRATO DE CABLEADO (lo que el doble necesita del componente)
 * --------------------------------------------------------------
 *   - El componente carga `TRAZADOR_PYTHON` en Pyodide con `runPythonAsync`
 *     (como el resto del bootstrap) y llama al trazador con
 *     `runPythonAsync("__tutor_trazar(...)")`, pasando los argumentos por
 *     `globals.set` (como Ejecutar y Probar pasan el código).
 *   - `input()` se contesta en el campo «Dato para Leer» de la consola, en el
 *     paso del input (HU-042), nunca con `window.prompt`.
 *   - El tope del Paso a paso de Python es `MAX_PASOS_PYTHON` (2000).
 *
 * Criterios: C01, C02, C03, C04, C05, C06, C07, N01, N02.
 * N01 (PSeInt no cambia) lo siguen cubriendo `hu032PasoAPaso.test.tsx` y
 * `hu032Resaltado.test.tsx`; de ese primer archivo se sacó, en este mismo
 * commit, la aserción «Python no tiene paso a paso», que HU-056 revierte a
 * propósito (Java sigue sin tenerlo).
 */
import { createHash } from "node:crypto"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import type { InterpreteAislado } from "@platform/ui"
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { CodeEditor } from "../src/components/CodeEditor"
import type { TestCasePublic } from "../src/lib/api"
import { reemplazarInterpretePythonParaTests } from "../src/lib/interpretePython"
import { editoresCreados, resetMonacoMock } from "./_monacoMock"
import { correrConPython3 } from "./_python3"

vi.mock("../src/lib/runRemote", () => ({ runRemote: vi.fn() }))

// --- Doble de Pyodide que corre el trazador con python3 ------------------

let trazadorPython = ""
const llamadas: string[] = []

async function cargarTrazador(): Promise<void> {
  const ruta = "../src/lib/pasoAPasoPython"
  const m = (await import(/* @vite-ignore */ ruta).catch(() => null)) as {
    TRAZADOR_PYTHON?: string
  } | null
  trazadorPython = m?.TRAZADOR_PYTHON ?? ""
}

function instalarPyodidePython3(): void {
  // el editor llama al interprete aislado (`llamar(fn, args)`). El doble
  // arma la misma expresion que el recuadro (`fn(__ia_a0, ...)`, args como
  // globales) y la corre con python3 local.
  const globales: Record<string, unknown> = {}
  const doble: InterpreteAislado = {
    llamar: async (fn: string, args: string[]): Promise<string> => {
      const nombres = args.map((_, i) => `__ia_a${i}`)
      args.forEach((a, i) => {
        globales[`__ia_a${i}`] = a
      })
      const codigo = `${fn}(${nombres.join(", ")})`
      llamadas.push(codigo)
      if (fn === "__tutor_listo") return "listo"
      if (fn === "__tutor_trazar") {
        if (!trazadorPython) throw new Error("falta TRAZADOR_PYTHON")
        return String(correrConPython3(trazadorPython, globales, codigo).valor)
      }
      if (fn === "__tutor_run_tests") return "[]"
      return ""
    },
    destruir: () => {},
    estaListo: () => false,
  }
  reemplazarInterpretePythonParaTests(doble)
}

let promptOriginal: typeof window.prompt

beforeEach(async () => {
  resetMonacoMock()
  llamadas.length = 0
  await cargarTrazador()
  instalarPyodidePython3()
  promptOriginal = window.prompt
  window.prompt = vi.fn(() => null) as typeof window.prompt
})

afterEach(() => {
  reemplazarInterpretePythonParaTests(null)
  window.prompt = promptOriginal
})

// --- Ayudas ---------------------------------------------------------------

const boton = (re: RegExp) => screen.queryByRole("button", { name: re }) as HTMLButtonElement | null

async function click(re: RegExp) {
  const b = boton(re)
  expect(b, `falta el botón ${re}`).not.toBeNull()
  await act(async () => {
    fireEvent.click(b!)
  })
}

/** Renderiza Python y espera a que Pyodide (el doble) haya cargado. */
async function renderPython(codigo: string, props: Record<string, unknown> = {}) {
  render(<CodeEditor initialCode={codigo} language="python" {...props} />)
  await waitFor(() => expect(editoresCreados.length).toBeGreaterThanOrEqual(1))
  await waitFor(() => expect(screen.queryByText(/Cargando Python/)).toBeNull())
}

async function empezarPasoAPaso() {
  await waitFor(() => expect(boton(/^Paso a paso/), "falta el botón «Paso a paso»").not.toBeNull())
  await waitFor(() => expect(boton(/^Paso a paso/)!.disabled).toBe(false))
  await click(/^Paso a paso/)
  await waitFor(() => expect(boton(/^Siguiente paso/)).not.toBeNull())
}

const tabla = () => screen.getByRole("table", { name: /prueba de escritorio/i })

function encabezados(): string[] {
  return within(tabla())
    .getAllByRole("columnheader")
    .map((c) => c.textContent?.trim() ?? "")
}

function fila(n: number): Record<string, string> {
  const cols = encabezados()
  const filas = within(tabla()).getAllByRole("row").slice(1)
  const celdas = within(filas[n - 1]!)
    .getAllByRole("cell")
    .map((c) => c.textContent?.trim() ?? "")
  return Object.fromEntries(cols.map((c, i) => [c, celdas[i] ?? ""]))
}

/** El componente LLAMÓ a la función (no cuenta el bootstrap que la define). */
const llamo = (nombre: string) =>
  llamadas.some((c) => c.includes(`${nombre}(`) && !c.includes(`def ${nombre}(`))

const resaltadas = () =>
  editoresCreados[0]!.__decoraciones
    .filter((d) => d.options.isWholeLine)
    .map((d) => d.range.startLineNumber)

// --- Criterios --------------------------------------------------------------

const SIMPLE = 'x = 3\ny = x * 2\nprint("total", y)\n'

describe("C01 · en un ejercicio Python aparece «Paso a paso»", () => {
  it("el botón está y arranca la barra de PSeInt (Siguiente paso, Continuar, Detener)", async () => {
    await renderPython(SIMPLE)
    await empezarPasoAPaso()
    expect(boton(/^Continuar/)).not.toBeNull()
    expect(boton(/^Detener/)).not.toBeNull()
    expect(screen.getByText(/l[ií]nea 1\b/i)).toBeTruthy()
  })

  it("Detener cierra el paso a paso y vuelve el botón", async () => {
    await renderPython(SIMPLE)
    await empezarPasoAPaso()
    await click(/^Detener/)
    await waitFor(() => expect(boton(/^Siguiente paso/)).toBeNull())
    expect(boton(/^Paso a paso/)).not.toBeNull()
  })
})

describe("C02 · línea resaltada y variables por paso", () => {
  it("resalta la línea actual y la tabla muestra x = 3 y después y = 6", async () => {
    await renderPython(SIMPLE)
    await empezarPasoAPaso()
    await waitFor(() => expect(resaltadas()).toEqual([1]))
    await click(/^Siguiente paso/)
    await waitFor(() => expect(resaltadas()).toEqual([2]))
    expect(fila(1)).toMatchObject({ Paso: "1", Línea: "1", x: "3" })
    await click(/^Siguiente paso/)
    await waitFor(() => expect(resaltadas()).toEqual([3]))
    expect(fila(2)).toMatchObject({ Paso: "2", Línea: "2", x: "3", y: "6" })
    expect(screen.getByText(/l[ií]nea 3\b/i)).toBeTruthy()
  })

  it("al terminar no queda línea resaltada y dice que terminó", async () => {
    await renderPython(SIMPLE)
    await empezarPasoAPaso()
    await click(/^Continuar/)
    await waitFor(() => expect(screen.getByText(/terminó/i)).toBeTruthy())
    expect(resaltadas()).toEqual([])
    expect(boton(/^Siguiente paso/)?.disabled ?? true).toBe(true)
  })
})

describe("C03 · la salida de print aparece en el paso en que se ejecuta", () => {
  it("antes del paso del print no se ve; después, sí", async () => {
    await renderPython(SIMPLE)
    await empezarPasoAPaso()
    await click(/^Siguiente paso/)
    await click(/^Siguiente paso/)
    expect(screen.queryAllByText(/total 6/)).toHaveLength(0)
    await click(/^Siguiente paso/)
    await waitFor(() => expect(screen.getAllByText(/total 6/).length).toBeGreaterThan(0))
    expect(fila(3).Salida).toBe("total 6")
  })
})

describe("C04 · input() usa los datos que da el alumno", () => {
  const PIDE = 'n = int(input("Numero: "))\nprint("doble", n * 2)\n'

  it("pide el dato en el paso del input, con el prompt a la vista, y lo usa", async () => {
    await renderPython(PIDE)
    await empezarPasoAPaso()
    expect(screen.queryByLabelText("Dato para Leer")).toBeNull()
    await click(/^Siguiente paso/)
    const campo = (await screen.findByLabelText("Dato para Leer")) as HTMLInputElement
    expect(screen.getAllByText(/Numero:/).length).toBeGreaterThan(0)
    await act(async () => {
      fireEvent.change(campo, { target: { value: "21" } })
      fireEvent.keyDown(campo, { key: "Enter" })
    })
    await waitFor(() => expect(fila(1).n).toBe("21"))
    await click(/^Siguiente paso/)
    await waitFor(() => expect(screen.getAllByText(/doble 42/).length).toBeGreaterThan(0))
    expect(window.prompt).not.toHaveBeenCalled()
  })
})

describe("C05 · un bucle infinito se corta con el aviso del tope", () => {
  it("Continuar termina con «Se cortó en 2000 pasos» y no se cuelga", async () => {
    await renderPython("i = 0\nwhile True:\n    i += 1\n")
    await empezarPasoAPaso()
    await click(/^Continuar/)
    await waitFor(() =>
      expect(screen.getAllByText(/Se cortó en 2\.?000 pasos/).length).toBeGreaterThan(0),
    )
    expect(boton(/^Siguiente paso/)?.disabled ?? true).toBe(true)
  }, 30_000)
})

describe("C06 · un error de Python se muestra en el paso donde ocurre, con la línea", () => {
  it("NameError en la línea 2: recién en ese paso, con la línea", async () => {
    await renderPython("x = 1\nprint(z)\n")
    await empezarPasoAPaso()
    await click(/^Siguiente paso/)
    expect(screen.queryAllByText(/NameError/)).toHaveLength(0)
    await click(/^Siguiente paso/)
    await waitFor(() => expect(screen.getAllByText(/NameError/).length).toBeGreaterThan(0))
    expect(
      screen.getAllByText(/l[ií]nea 2\b.*NameError|NameError.*l[ií]nea 2\b/i).length,
    ).toBeGreaterThan(0)
    // La barra dice que se detuvo con un error (mismo texto que PSeInt).
    expect(screen.getAllByText(/se detuvo con un error/i).length).toBeGreaterThan(0)
    expect(boton(/^Siguiente paso/)?.disabled ?? true).toBe(true)
  })

  it("con un SyntaxError no arranca y avisa la línea", async () => {
    await renderPython("x = 1\nprint('hola'\n")
    await waitFor(() => expect(boton(/^Paso a paso/)?.disabled).toBe(false))
    await click(/^Paso a paso/)
    await waitFor(() => expect(screen.getAllByText(/SyntaxError/).length).toBeGreaterThan(0))
    expect(boton(/^Siguiente paso/)).toBeNull()
  })
})

describe("C07 · la tabla no muestra variables internas", () => {
  it("las columnas son Paso, Línea, las variables del alumno y Salida", async () => {
    await renderPython(SIMPLE)
    await empezarPasoAPaso()
    await click(/^Continuar/)
    await waitFor(() => expect(screen.getByText(/terminó/i)).toBeTruthy())
    expect(encabezados()).toEqual(["Paso", "Línea", "x", "y", "Salida"])
  })
})

describe("N02 · el paso a paso no emite nada al CTR (igual que PSeInt, HU-032 N03)", () => {
  it("no llama a onCodeExecuted ni a onTestsRun, ni corre Ejecutar o Probar por debajo", async () => {
    const onCodeExecuted = vi.fn()
    const onTestsRun = vi.fn()
    await renderPython('n = int(input("Numero: "))\nprint(n)\n', { onCodeExecuted, onTestsRun })
    await empezarPasoAPaso()
    await click(/^Siguiente paso/)
    const campo = (await screen.findByLabelText("Dato para Leer")) as HTMLInputElement
    await act(async () => {
      fireEvent.change(campo, { target: { value: "7" } })
      fireEvent.keyDown(campo, { key: "Enter" })
    })
    await click(/^Continuar/)
    await waitFor(() => expect(screen.getByText(/terminó/i)).toBeTruthy())
    expect(onCodeExecuted).not.toHaveBeenCalled()
    expect(onTestsRun).not.toHaveBeenCalled()
    expect(llamo("__tutor_run_student_code")).toBe(false)
    expect(llamo("__tutor_run_tests")).toBe(false)
    expect(llamo("__tutor_trazar")).toBe(true)
  })
})

describe("N01 · Ejecutar y Probar en Python no cambian", () => {
  const CASOS: TestCasePublic[] = [
    { id: "c1", name: "caso 1", type: "stdin_stdout", code: "", expected: "ok", is_public: true },
  ]

  // HU-083 (02/12): Ejecutar de Python pasó a `__tutor_correr_con_entradas` (input()
  // sin window.prompt). Lo que fija esta prueba sigue igual: no usa el trazador.
  it("Ejecutar corre el programa (sin el trazador) y avisa la corrida", async () => {
    const onCodeExecuted = vi.fn()
    await renderPython("print('ok')\n", { onCodeExecuted })
    await act(async () => {
      screen.getByRole("button", { name: /^Ejecutar código/ }).click()
    })
    await waitFor(() => expect(onCodeExecuted).toHaveBeenCalledTimes(1))
    expect(llamo("__tutor_correr_con_entradas")).toBe(true)
    expect(llamo("__tutor_trazar")).toBe(false)
  })

  it("Probar sigue corriendo __tutor_run_tests", async () => {
    const onTestsRun = vi.fn()
    await renderPython("print('ok')\n", { onTestsRun, testCases: CASOS })
    await click(/^Probar/)
    await waitFor(() => expect(llamo("__tutor_run_tests")).toBe(true))
    expect(llamo("__tutor_trazar")).toBe(false)
  })

  // aislamiento de Pyodide: los tres bloques Python se MOVIERON de
  // `CodeEditor.tsx` a `lib/pythonBootstrap.ts` byte a byte, porque el editor ya
  // no los ejecuta en el hilo de la app sino que los carga en el recuadro de
  // origen opaco. Los HASH_* NO cambian; lo que cambia, a proposito, es el
  // archivo fuente y las anclas del regex (`bloque(...)` en vez de
  // `runPythonAsync(...)`).
  it("el Python de Ejecutar y Probar (watchdog, input, runner) queda byte a byte", () => {
    const fuente = readFileSync(join(__dirname, "../src/lib/pythonBootstrap.ts"), "utf-8")
    const sha = (s: string | undefined) => {
      expect(s, "no se encontró el bloque en pythonBootstrap.ts").toBeTruthy()
      return createHash("sha256").update(s!).digest("hex")
    }
    const watchdog = fuente.match(/bloque\(`\n(import sys as _tutor_wd_sys[\s\S]*?)`\)/)?.[1]
    const input = fuente.match(
      /"import builtins as __tutor_builtins\\n" \+\n([\s\S]*?)\n\s*\)/,
    )?.[1]
    const runner = fuente.match(/bloque\(`\n(import io as _tutor_io[\s\S]*?)`\)/)?.[1]
    expect({ watchdog: sha(watchdog), input: sha(input), runner: sha(runner) }).toEqual({
      watchdog: HASH_WATCHDOG,
      input: HASH_INPUT,
      runner: HASH_RUNNER,
    })
  })
})

// Hashes de los bloques en la base de la rama (feat/hu-056, 51b9d0a).
const HASH_WATCHDOG = "cac7ab538b1e7d5dfa304a8ea12b55cc39643ce68d08973a7cca42999d9acc7f"
const HASH_INPUT = "ed19e6edc5298d5538d54e8f9c40a50207137bf869c85a2c3c273d5de9aca5e0"
// HU-081 (02/12): el runner explica los assert sin mensaje ("se esperaba X y dio Y").
// Watchdog e input no cambiaron. Valor anterior: cba5ca9c9bd51780b597b36aed25197a1d57f17796a9f1e871e22491834d2c4a.
// ignorar-tildes-en-tests (09/12): el runner devuelve `ignorar_tildes` del caso
// en cada resultado; no compara ni cambia la ejecucion. Watchdog e input no
// cambiaron. Valor anterior: c2418bfe8e44b0590e77f3d99346b5d545d368829761fabf0447e6f38f7a1a2d.
const HASH_RUNNER = "b623ecf725ce75c7209703fc4428f9131f6bb7b9a5df33b218d3c350faad6918"
