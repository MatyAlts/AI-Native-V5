/**
 * Marco de los recuadros aislados: en la app construida el documento viaja por
 * mensaje a /aislado/marco.html, que no hereda la politica de la pagina.
 *
 * jsdom no ejecuta el marco: aca se prueba su script con dobles y lo que hacen
 * los componentes. Que corra de verdad se prueba en un navegador.
 */
import { readFileSync } from "node:fs"
import { resolve } from "node:path"
import { cleanup, fireEvent, render } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { HtmlAislado, documentoAislado } from "../components/HtmlAislado"
import { crearInterpreteAislado, documentoInterprete } from "./interpreteAislado"
import { usaMarco } from "./marcoAislado"

vi.mock("./marcoAislado", async (original) => {
  const real = await original<typeof import("./marcoAislado")>()
  return { ...real, usaMarco: vi.fn(real.usaMarco) }
})

const MARCO = readFileSync(resolve(__dirname, "../../aislado/marco.html"), "utf8")
const URL_PY = "https://cdn.jsdelivr.net/pyodide/v0.26.3/full/"

function montarMarco({ suelto = false } = {}) {
  const codigo = /<script>([\s\S]*)<\/script>/.exec(MARCO)?.[1] ?? ""
  const oyentes = new Set<(e: unknown) => void>()
  const escrito: string[] = []
  const ventana = {}
  const padre = suelto ? ventana : {}
  new Function("window", "parent", "document", "addEventListener", "removeEventListener", codigo)(
    ventana,
    padre,
    { open: () => {}, write: (t: string) => escrito.push(t), close: () => {} },
    (_: string, f: (e: unknown) => void) => oyentes.add(f),
    (_: string, f: (e: unknown) => void) => oyentes.delete(f),
  )
  const mandar = (source: unknown, data: unknown) => {
    for (const f of [...oyentes]) f({ source, data })
  }
  return { mandar, escrito, padre, ventana }
}

describe("marco.html", () => {
  it("escribe el documento que le manda su pagina, una sola vez", () => {
    const { mandar, escrito, padre } = montarMarco()
    mandar(padre, { html: "<p>uno</p>" })
    mandar(padre, { html: "<p>dos</p>" })
    expect(escrito).toEqual(["<p>uno</p>"])
  })

  it("ignora otras ventanas y mensajes con otra forma", () => {
    const { mandar, escrito, padre } = montarMarco()
    mandar({}, { html: "ajeno" })
    mandar(padre, null)
    mandar(padre, "texto")
    mandar(padre, { html: 1 })
    expect(escrito).toEqual([])
    mandar(padre, { html: "bueno" })
    expect(escrito).toEqual(["bueno"])
  })

  it("abierto directamente no acepta nada", () => {
    const { mandar, escrito, ventana } = montarMarco({ suelto: true })
    mandar(ventana, { html: "x" })
    expect(escrito).toEqual([])
  })
})

it("fuera de la app construida sigue el srcdoc", () => {
  expect(usaMarco()).toBe(false)
})

describe("los recuadros en la app construida", () => {
  beforeEach(() => {
    vi.mocked(usaMarco).mockReturnValue(true)
  })
  afterEach(() => {
    cleanup()
    vi.restoreAllMocks()
    document.body.innerHTML = ""
  })

  const recuadro = () => document.querySelector("iframe") as HTMLIFrameElement
  const espiar = (f: HTMLIFrameElement) =>
    vi.spyOn(f.contentWindow as Window, "postMessage").mockImplementation((() => {}) as never)

  it("HtmlAislado usa el marco y le manda el documento una vez", () => {
    render(<HtmlAislado html="<p>Hola</p>" titulo="T" />)
    const f = recuadro()
    expect(f.getAttribute("src")).toBe("/aislado/marco.html")
    expect(f.hasAttribute("srcdoc")).toBe(false)
    expect(f.getAttribute("sandbox")).toBe("allow-scripts")
    const enviar = espiar(f)
    fireEvent.load(f)
    fireEvent.load(f) // escribir el documento dispara otro `load`
    expect(enviar.mock.calls).toEqual([[{ html: documentoAislado("<p>Hola</p>") }, "*"]])
  })

  it("al cambiar el contenido carga un marco nuevo con lo ultimo", () => {
    const { rerender } = render(<HtmlAislado html="<p>a</p>" titulo="T" />)
    const viejo = recuadro()
    fireEvent.load(viejo)
    rerender(<HtmlAislado html="<p>b</p>" titulo="T" />)
    const nuevo = recuadro()
    expect(nuevo).not.toBe(viejo)
    const enviar = espiar(nuevo)
    fireEvent.load(nuevo)
    expect(enviar).toHaveBeenCalledWith({ html: documentoAislado("<p>b</p>") }, "*")
  })

  it("el interprete usa el marco y le manda su documento una vez", async () => {
    const i = crearInterpreteAislado({ bootstrap: [], pyodideUrl: URL_PY })
    const p = i.llamar("f", [], { timeoutMs: 100 }).catch(() => undefined)
    const f = recuadro()
    expect(f.getAttribute("src")).toBe("/aislado/marco.html")
    expect(f.hasAttribute("srcdoc")).toBe(false)
    expect(f.getAttribute("sandbox")).toBe("allow-scripts")
    const enviar = espiar(f)
    fireEvent.load(f)
    fireEvent.load(f)
    expect(enviar.mock.calls).toEqual([[{ html: documentoInterprete(URL_PY) }, "*"]])
    i.destruir()
    await p
  })
})
