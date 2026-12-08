/**
 * Aceptación HU-059 + HU-061 (orquestador, antes de construir; el constructor
 * no la modifica). Criterios acordados con Juani el 29/11/2026.
 *
 * Decisión de Juani: en PSeInt las variables SIEMPRE se declaran con Definir
 * (HU-059) y `=` también asigna (HU-061), como el perfil de PSeInt oficial con
 * `force_define_vars=1` y `overload_equal=1`. El editor del alumno usa ese
 * perfil (`PERFIL_PLATAFORMA` de `@platform/pseint`) en TODO: Ejecutar,
 * Probar, Paso a paso y Diagrama. El detalle del diseño está en
 * `packages/pseint/tests/perfil-plataforma.test.ts`.
 *
 * C01  `x = 5` asigna en Ejecutar, Probar y Paso a paso, y el Diagrama lo
 *      dibuja; `Si x == 5` compara (HU-099, 08/12/2026: con la plataforma se
 *      compara solo con `==` y `Si x = 5` es error de sintaxis; el esperado no
 *      cambia).
 * C02  Una variable sin Definir es un error con el mensaje claro (nombra la
 *      variable y cómo declararla) y la línea; con Definir, anda.
 * (N01, Python no cambia, lo fijan las pruebas de HU-030 de este directorio,
 * que siguen en verde sin tocarse.)
 */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { CodeEditor } from "../src/components/CodeEditor"
import type { TestCasePublic } from "../src/lib/api"
import { runRemote } from "../src/lib/runRemote"
import { editoresCreados, resetMonacoMock } from "./_monacoMock"

vi.mock("../src/lib/runRemote", () => ({ runRemote: vi.fn() }))

const IGUAL = `Algoritmo igual
	Definir x Como Entero
	x = 5
	Si x == 5 Entonces
		Escribir "igual"
	FinSi
	Escribir "x vale ", x
FinAlgoritmo
`

const SIN_DEFINIR = `Algoritmo notas
	Escribir "Cuantas notas?"
	Leer cantidad
	Escribir cantidad * 2
FinAlgoritmo
`

const CON_DEFINIR = SIN_DEFINIR.replace(
  "Algoritmo notas\n",
  "Algoritmo notas\n\tDefinir cantidad Como Entero\n",
)

const CASOS: TestCasePublic[] = [
  {
    id: "c1",
    name: "caso 1",
    type: "stdin_stdout",
    code: "3",
    expected: "Cuantas notas?\n6",
    is_public: true,
  },
]

beforeEach(() => {
  resetMonacoMock()
  vi.mocked(runRemote).mockReset()
})

async function esperarEditor() {
  await waitFor(() => expect(editoresCreados.length).toBeGreaterThanOrEqual(1))
}

const boton = (re: RegExp) => screen.queryByRole("button", { name: re }) as HTMLButtonElement | null

async function click(re: RegExp) {
  const b = boton(re)
  expect(b, `falta el botón ${re}`).not.toBeNull()
  await act(async () => {
    fireEvent.click(b!)
  })
}

async function contestarLeer(valor: string) {
  const campo = (await screen.findByLabelText("Dato para Leer")) as HTMLInputElement
  await act(async () => {
    fireEvent.change(campo, { target: { value: valor } })
    fireEvent.keyDown(campo, { key: "Enter" })
  })
}

function esMensajeSinDefinir(texto: string, nombre: string) {
  expect(texto).toContain(`La variable ${nombre} se usa sin definir`)
  expect(texto).toContain(`Definir ${nombre} Como Entero`)
}

describe("C01 `=` asigna en el editor del alumno", () => {
  it("Ejecutar", async () => {
    const onCodeExecuted = vi.fn()
    render(
      <CodeEditor
        initialCode={IGUAL}
        language={"pseint" as never}
        onCodeExecuted={onCodeExecuted}
      />,
    )
    await esperarEditor()
    await click(/^Ejecutar/)
    await waitFor(() => expect(onCodeExecuted).toHaveBeenCalled())
    const r = onCodeExecuted.mock.calls[0]![0]
    expect(r.error).toBeNull()
    expect(r.output).toContain("igual")
    expect(r.output).toContain("x vale 5")
    expect(runRemote).not.toHaveBeenCalled()
  })

  it("Probar", async () => {
    const onTestsRun = vi.fn()
    const fuente = CON_DEFINIR.replace(
      "Escribir cantidad * 2",
      "cantidad = cantidad * 2\n\tEscribir cantidad",
    )
    render(
      <CodeEditor
        initialCode={fuente}
        language={"pseint" as never}
        testCases={CASOS}
        onTestsRun={onTestsRun}
      />,
    )
    await esperarEditor()
    await click(/^Probar/)
    await waitFor(() => expect(onTestsRun).toHaveBeenCalled())
    const r = onTestsRun.mock.calls[0]![0]
    expect([r.total, r.passed, r.failed]).toEqual([1, 1, 0])
  })

  it("Paso a paso llega al final con la salida", async () => {
    render(<CodeEditor initialCode={IGUAL} language={"pseint" as never} />)
    await esperarEditor()
    await click(/^Paso a paso/)
    await click(/^Continuar/)
    await waitFor(() => expect(screen.getAllByText(/x vale 5/).length).toBeGreaterThan(0))
  })

  it("Diagrama dibuja `x = 5` como un proceso", async () => {
    const { container } = render(<CodeEditor initialCode={IGUAL} language={"pseint" as never} />)
    await esperarEditor()
    const pestana = screen.queryByRole("tab", { name: /^Diagrama/ }) ?? boton(/^Diagrama/)
    expect(pestana, "falta la pestaña Diagrama").not.toBeNull()
    await act(async () => {
      fireEvent.click(pestana!)
    })
    await waitFor(() => expect(container.querySelectorAll('svg[role="img"]').length).toBe(1))
    expect(container.querySelectorAll('g[data-tipo="proceso"]').length).toBe(2)
  })
})

describe("C02 variable sin Definir", () => {
  it("Ejecutar: error con el mensaje claro y la línea, y lo escrito antes queda", async () => {
    const onCodeExecuted = vi.fn()
    render(
      <CodeEditor
        initialCode={SIN_DEFINIR}
        language={"pseint" as never}
        onCodeExecuted={onCodeExecuted}
      />,
    )
    await esperarEditor()
    await click(/^Ejecutar/)
    await waitFor(() => expect(onCodeExecuted).toHaveBeenCalled())
    const r = onCodeExecuted.mock.calls[0]![0]
    expect(r.output).toContain("Cuantas notas?")
    expect(r.error).not.toBeNull()
    expect(r.error).toMatch(/3/)
    esMensajeSinDefinir(r.error, "cantidad")
    expect(screen.queryByLabelText("Dato para Leer")).toBeNull()
  })

  it("Probar: el caso sale con error, no como pasado", async () => {
    const onTestsRun = vi.fn()
    render(
      <CodeEditor
        initialCode={SIN_DEFINIR}
        language={"pseint" as never}
        testCases={CASOS}
        onTestsRun={onTestsRun}
      />,
    )
    await esperarEditor()
    await click(/^Probar/)
    await waitFor(() => expect(onTestsRun).toHaveBeenCalled())
    const r = onTestsRun.mock.calls[0]![0]
    expect([r.total, r.passed]).toEqual([1, 0])
  })

  it("con Definir, Ejecutar anda", async () => {
    const onCodeExecuted = vi.fn()
    render(
      <CodeEditor
        initialCode={CON_DEFINIR}
        language={"pseint" as never}
        onCodeExecuted={onCodeExecuted}
      />,
    )
    await esperarEditor()
    await click(/^Ejecutar/)
    await contestarLeer("21")
    await waitFor(() => expect(onCodeExecuted).toHaveBeenCalled())
    const r = onCodeExecuted.mock.calls[0]![0]
    expect(r.error).toBeNull()
    expect(r.output).toContain("42")
  })

  it("Paso a paso: el mismo mensaje en la consola", async () => {
    render(<CodeEditor initialCode={SIN_DEFINIR} language={"pseint" as never} />)
    await esperarEditor()
    await click(/^Paso a paso/)
    await click(/^Continuar/)
    await waitFor(() =>
      expect(screen.getAllByText(/La variable cantidad se usa sin definir/).length).toBeGreaterThan(
        0,
      ),
    )
  })
})
