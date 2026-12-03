/**
 * Aceptación HU-083 · parte editor (orquestador, antes de construir; el
 * constructor no la modifica). Ver el contrato completo en
 * `EntradaPython.test.ts`.
 *
 * C03  «Ejecutar» un programa Python que pide un dato:
 *      - NO llama a `window.prompt`;
 *      - corre `__tutor_correr_con_entradas(...)` en Pyodide;
 *      - si vuelve "pide_dato", muestra en la consola (dentro de
 *        `code-editor-root`, fuera de Monaco) un campo con
 *        `aria-label="Dato para input"` y el prompt pendiente a la vista;
 *      - al escribir un valor y apretar Enter, vuelve a correr con ese dato;
 *      - cuando vuelve "ok", la salida que llega a `onCodeExecuted` es la
 *        `salida` final y el campo ya no pide dato.
 * N01  Mientras espera el dato, no se llama a `onCodeExecuted`.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { CodeEditor } from "../../src/components/CodeEditor"
import { editoresCreados, resetMonacoMock } from "../_monacoMock"

vi.mock("../../src/lib/runRemote", () => ({ runRemote: vi.fn() }))

const ROTULO = "Dato para input"
const SUMA = 'a = int(input("Ingresá a: "))\nprint("El doble es", a * 2)\n'

let promptOriginal: typeof window.prompt
let promptEspia: ReturnType<typeof vi.fn>
let anteriorLoad: typeof window.loadPyodide
let llamadas: string[]
let respuestas: string[]

beforeEach(() => {
  resetMonacoMock()
  promptOriginal = window.prompt
  promptEspia = vi.fn(() => "99")
  window.prompt = promptEspia as unknown as typeof window.prompt
  llamadas = []
  respuestas = [
    JSON.stringify({ estado: "pide_dato", salida: "", prompt: "Ingresá a: ", mensaje: null }),
    JSON.stringify({
      estado: "ok",
      salida: "Ingresá a: 21\nEl doble es 42\n",
      prompt: null,
      mensaje: null,
    }),
  ]
  anteriorLoad = window.loadPyodide
  const api = {
    runPythonAsync: async (code: string): Promise<unknown> => {
      if (code.includes("__tutor_correr_con_entradas(")) {
        llamadas.push(code)
        return respuestas.shift() ?? respuestas[respuestas.length - 1]
      }
      return undefined
    },
    setStdout: () => {},
    setStderr: () => {},
    setStdin: () => {},
    globals: { set: () => {}, get: () => undefined },
  }
  window.loadPyodide = (async () => api) as unknown as NonNullable<typeof window.loadPyodide>
})

afterEach(() => {
  window.prompt = promptOriginal
  window.loadPyodide = anteriorLoad as NonNullable<typeof window.loadPyodide>
})

describe("HU-083 C03 · Ejecutar Python pide el input() en la consola, sin window.prompt", () => {
  it("muestra el campo, vuelve a correr con el dato y entrega la salida final", async () => {
    const onCodeExecuted = vi.fn()
    render(
      <CodeEditor
        initialCode={SUMA}
        language={"python" as never}
        ejercicioId="ej-1"
        testCases={[]}
        onCodeExecuted={onCodeExecuted}
      />,
    )
    await waitFor(() => expect(editoresCreados.length).toBeGreaterThanOrEqual(1))
    const ejecutar = await waitFor(() => {
      const b = screen.getByRole("button", { name: /^Ejecutar/ }) as HTMLButtonElement
      expect(b.disabled).toBe(false)
      return b
    })
    await act(async () => {
      fireEvent.click(ejecutar)
    })

    const campo = (await waitFor(() => screen.getByLabelText(ROTULO), {
      timeout: 2000,
    })) as HTMLInputElement
    const raiz = screen.getByTestId("code-editor-root")
    expect(raiz.contains(campo)).toBe(true)
    expect(screen.getByTestId("code-editor-container").contains(campo)).toBe(false)
    expect(within(raiz).getAllByText(/Ingresá a:/).length).toBeGreaterThan(0)
    expect(onCodeExecuted).not.toHaveBeenCalled()
    expect(llamadas).toHaveLength(1)

    await act(async () => {
      fireEvent.change(campo, { target: { value: "21" } })
    })
    await act(async () => {
      fireEvent.keyDown(campo, { key: "Enter", code: "Enter" })
    })

    await waitFor(() => expect(onCodeExecuted).toHaveBeenCalledTimes(1))
    expect(llamadas).toHaveLength(2)
    const r = onCodeExecuted.mock.calls[0]?.[0]
    expect(r?.output).toContain("El doble es 42")
    const despues = screen.queryByLabelText(ROTULO) as HTMLInputElement | null
    expect(despues === null || despues.disabled).toBe(true)
    expect(promptEspia).not.toHaveBeenCalled()
  })
})
