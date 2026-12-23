/**
 * el editor del alumno ejecuta el Python en un recuadro aislado, no en el origen de la app.
 *
 * El codigo de test y de plantilla del ejercicio (`assert_code`, la plantilla)
 * corre en un recuadro de origen opaco: un
 * `<iframe sandbox="allow-scripts">` sin `allow-same-origin`. El criterio de
 * aceptacion es que ese codigo no alcance la sesion ni el DOM de la app, no que
 * un modulo puntual falle al importarse: aca se verifica la FRONTERA (la app no
 * carga Pyodide ni scripts propios, el recuadro es opaco con la CSP esperada, el
 * veredicto se arma en la pagina). Que el codigo aislado de verdad no ve el
 * origen ni el storage de la app se prueba en un navegador real (spike con
 * Playwright, ver el reporte de la change); jsdom no ejecuta Pyodide.
 */
import { documentoInterprete } from "@platform/ui"
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { CodeEditor } from "../src/components/CodeEditor"
import type { TestCasePublic } from "../src/lib/api"
import { PYODIDE_URL } from "../src/lib/interpretePython"
import { reemplazarInterpretePythonParaTests } from "../src/lib/interpretePython"
import { editoresCreados, resetMonacoMock } from "./_monacoMock"

vi.mock("../src/lib/runRemote", () => ({ runRemote: vi.fn() }))

type Msg = Record<string, unknown>

const CASOS: TestCasePublic[] = [
  { id: "c1", name: "caso 1", type: "stdin_stdout", code: "", expected: "hola", is_public: true },
]

function recuadro(): HTMLIFrameElement {
  const f = document.querySelector("iframe")
  if (!f) throw new Error("no hay recuadro")
  return f
}

function desdeElRecuadro(data: unknown) {
  window.dispatchEvent(new MessageEvent("message", { data, source: recuadro().contentWindow }))
}

beforeEach(() => {
  resetMonacoMock()
  // Interprete REAL (sin doble): el de la pestana.
  reemplazarInterpretePythonParaTests(null)
})

afterEach(() => {
  for (const f of document.querySelectorAll("iframe")) f.remove()
})

describe("el editor del alumno corre el Python en un recuadro de origen opaco", () => {
  it("la app no carga Pyodide ni scripts; el recuadro es opaco, tiene CSP y el veredicto se arma en la pagina", async () => {
    const enviados: Msg[] = []
    const onTestsRun = vi.fn()
    render(
      <CodeEditor
        initialCode={"print('hola')\n"}
        language="python"
        testCases={CASOS}
        onTestsRun={onTestsRun}
      />,
    )
    await waitFor(() => expect(editoresCreados.length).toBeGreaterThanOrEqual(1))
    await waitFor(() => expect(document.querySelector("iframe")).not.toBeNull())

    // La app no inyecta scripts ni define el loader de Pyodide en su propio contexto.
    expect(document.head.querySelectorAll("script").length).toBe(0)
    expect((window as unknown as { loadPyodide?: unknown }).loadPyodide).toBeUndefined()

    // Frontera de origen: sandbox sin allow-same-origin y CSP propia que corta las conexiones.
    const f = recuadro()
    expect(f.getAttribute("sandbox")).toBe("allow-scripts")
    expect(f.getAttribute("sandbox")).not.toContain("allow-same-origin")
    expect(f.srcdoc).toBe(documentoInterprete(PYODIDE_URL))
    expect(f.srcdoc).toContain("connect-src https://cdn.jsdelivr.net")
    expect(f.srcdoc).toContain("default-src 'none'")

    vi.spyOn(f.contentWindow as Window, "postMessage").mockImplementation(((m: Msg) => {
      enviados.push(m)
    }) as never)

    // El recuadro avisa que monto; la pagina le manda el bootstrap (los bloques fijados por hash).
    desdeElRecuadro({ tipo: "montado" })
    await waitFor(() => expect(enviados.some((m) => m.tipo === "init")).toBe(true))
    const init = enviados.find((m) => m.tipo === "init") as { bootstrap: string[] }
    const boot = init.bootstrap.join("\n")
    expect(boot).toContain("def __tutor_run_tests(")
    expect(boot).toContain("def __tutor_trazar(")
    expect(boot).toContain("__tutor_correr_con_entradas")
    expect(boot).toContain("_TutorImportGuard")

    // La carga del editor es un `llamar("__tutor_listo")`: sin globals.set ni runPythonAsync.
    desdeElRecuadro({ tipo: "listo" })
    await waitFor(() => expect(enviados.some((m) => m.tipo === "llamar")).toBe(true))
    const listo = enviados.find((m) => m.tipo === "llamar") as { id: string; fn: string }
    expect(listo.fn).toBe("__tutor_listo")
    desdeElRecuadro({ tipo: "resultado", id: listo.id, json: "listo" })
    await waitFor(() => expect(screen.queryByText(/Cargando Python/)).toBeNull())

    const probar = await waitFor(() => {
      const b = screen.getByRole("button", { name: /^Probar/ }) as HTMLButtonElement
      expect(b.disabled).toBe(false)
      return b
    })
    await act(async () => {
      fireEvent.click(probar)
    })
    await waitFor(() =>
      expect(enviados.filter((m) => m.tipo === "llamar").length).toBeGreaterThanOrEqual(2),
    )
    const llamada = enviados.filter((m) => m.tipo === "llamar")[1] as {
      id: string
      fn: string
      args: string[]
    }
    expect(llamada.fn).toBe("__tutor_run_tests")
    expect(llamada.args[0]?.trim()).toBe("print('hola')")

    // El recuadro devuelve `passed:false` fijo para stdin_stdout; el veredicto lo pone la pagina.
    desdeElRecuadro({
      tipo: "resultado",
      id: llamada.id,
      json: JSON.stringify([
        {
          id: "c1",
          name: "caso 1",
          type: "stdin_stdout",
          passed: false,
          expected: "hola",
          actual: "hola\n",
          comparacion: "hola\n",
          stdin: "",
          error: null,
          ignorar_tildes: false,
        },
      ]),
    })
    await waitFor(() => expect(onTestsRun).toHaveBeenCalledTimes(1))
    expect(onTestsRun.mock.calls[0]?.[0]).toMatchObject({ total: 1, passed: 1, failed: 0 })
  })

  it("un mensaje de otro origen (otra ventana) no resuelve la llamada", async () => {
    render(<CodeEditor initialCode={"print('hola')\n"} language="python" testCases={CASOS} />)
    await waitFor(() => expect(document.querySelector("iframe")).not.toBeNull())
    const f = recuadro()
    const enviados: Msg[] = []
    vi.spyOn(f.contentWindow as Window, "postMessage").mockImplementation(((m: Msg) => {
      enviados.push(m)
    }) as never)
    desdeElRecuadro({ tipo: "montado" })
    await waitFor(() => expect(enviados.some((m) => m.tipo === "init")).toBe(true))
    // `listo` falsificado desde la propia ventana (no desde el recuadro): se ignora y
    // el editor sigue cargando, sin mandarle ninguna llamada al recuadro.
    window.dispatchEvent(new MessageEvent("message", { data: { tipo: "listo" }, source: window }))
    await new Promise((r) => setTimeout(r, 50))
    expect(enviados.some((m) => m.tipo === "llamar")).toBe(false)
    expect(screen.queryByText(/Cargando Python/)).not.toBeNull()
  })
})
