/**
 * "Probar ejercicio" ejecuta el Python en un recuadro aislado, no en el origen de la app.
 *
 * El codigo del banco (solucion y test_code) corre en un recuadro de origen
 * opaco: un `<iframe sandbox="allow-scripts">` sin `allow-same-origin`. El
 * criterio de aceptacion es que ese codigo no alcance la sesion ni el DOM de la
 * app, no que un modulo puntual falle al importarse: aca se verifica la
 * frontera (la app no carga Pyodide ni scripts propios, el recuadro es opaco y
 * el veredicto se arma en la pagina). Que el codigo aislado de verdad no ve el
 * origen ni el storage de la app se prueba en un navegador real (ver diseno).
 */
import { beforeEach, describe, expect, it, vi } from "vitest"
import { isPyodideRuntimeReady, runTestCases } from "../src/lib/pyodideRunner"

type Msg = Record<string, unknown>

function recuadro(): HTMLIFrameElement {
  const f = document.querySelector("iframe")
  if (!f) throw new Error("no hay recuadro")
  return f
}

function desdeElRecuadro(data: unknown) {
  window.dispatchEvent(new MessageEvent("message", { data, source: recuadro().contentWindow }))
}

beforeEach(() => {
  document.body.innerHTML = ""
  for (const s of document.head.querySelectorAll("script")) s.remove()
})

describe("runTestCases corre el Python en un recuadro de origen opaco", () => {
  it("no carga Pyodide en la pagina de la app y delega en un iframe sin allow-same-origin", async () => {
    const enviados: Msg[] = []
    const corrida = runTestCases("print('hola')", [
      {
        id: "c1",
        name: "caso",
        type: "stdin_stdout",
        code: "",
        expected: "hola",
        is_public: true,
        weight: 1,
      },
    ])
    await vi.waitFor(() => expect(document.querySelector("iframe")).not.toBeNull())

    // La app no carga scripts ni define el loader de Pyodide en su propio contexto.
    expect(document.head.querySelectorAll("script").length).toBe(0)
    expect((window as unknown as { loadPyodide?: unknown }).loadPyodide).toBeUndefined()

    const f = recuadro()
    expect(f.getAttribute("sandbox")).toBe("allow-scripts")
    vi.spyOn(f.contentWindow as Window, "postMessage").mockImplementation(((m: Msg) => {
      enviados.push(m)
    }) as never)

    desdeElRecuadro({ tipo: "montado" })
    await vi.waitFor(() => expect(enviados.some((m) => m.tipo === "init")).toBe(true))
    const init = enviados.find((m) => m.tipo === "init") as { bootstrap: string[] }
    expect(init.bootstrap.join("\n")).toContain("def __probar_run_case")
    desdeElRecuadro({ tipo: "listo" })

    await vi.waitFor(() => expect(enviados.some((m) => m.tipo === "llamar")).toBe(true))
    const llamada = enviados.find((m) => m.tipo === "llamar") as {
      id: string
      fn: string
      args: string[]
    }
    expect(llamada.fn).toBe("__probar_run_case")
    expect(llamada.args).toEqual(["print('hola')", "", "", "stdin_stdout"])

    // El veredicto lo arma la pagina (evaluateCase + corrector canonico).
    desdeElRecuadro({
      tipo: "resultado",
      id: llamada.id,
      json: JSON.stringify({ stdout: "hola\n", comparacion: "hola\n", error: null }),
    })
    const [r] = await corrida
    expect(r?.status).toBe("pass")
    expect(isPyodideRuntimeReady()).toBe(true)
  })
})
