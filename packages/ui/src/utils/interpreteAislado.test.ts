/**
 * Interprete aislado.
 *
 * jsdom no ejecuta scripts de un iframe: aca se prueba el CLIENTE (el
 * documento que arma, el sandbox, la validacion de mensajes y el plazo duro).
 * Que Pyodide corra de verdad dentro del recuadro se prueba en un navegador real.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import {
  ErrorInterpreteAislado,
  PYODIDE_VERSION,
  crearInterpreteAislado,
  documentoInterprete,
  urlPyodide,
} from "./interpreteAislado"

const URL_PY = "https://cdn.jsdelivr.net/pyodide/v0.26.3/full/"

function iframeDelInterprete(): HTMLIFrameElement {
  const f = document.querySelector("iframe")
  if (!f) throw new Error("no hay iframe")
  return f
}

/** Simula un mensaje del recuadro: el `source` es la ventana del iframe. */
function desdeElRecuadro(data: unknown, source?: MessageEventSource | null) {
  window.dispatchEvent(
    new MessageEvent("message", { data, source: source ?? iframeDelInterprete().contentWindow }),
  )
}

async function levantar(
  i: ReturnType<typeof crearInterpreteAislado>,
  fn = "f",
  args: string[] = [],
) {
  const p = i.llamar(fn, args, { timeoutMs: 1000 })
  await vi.waitFor(() => expect(document.querySelector("iframe")).not.toBeNull())
  const win = iframeDelInterprete().contentWindow as Window
  const enviados: Array<Record<string, unknown>> = []
  vi.spyOn(win, "postMessage").mockImplementation(((m: Record<string, unknown>) => {
    enviados.push(m)
  }) as never)
  desdeElRecuadro({ tipo: "montado" })
  await vi.waitFor(() => expect(enviados.some((m) => m.tipo === "init")).toBe(true))
  desdeElRecuadro({ tipo: "listo" })
  await vi.waitFor(() => expect(enviados.some((m) => m.tipo === "llamar")).toBe(true))
  const llamada = enviados.find((m) => m.tipo === "llamar") as { id: string }
  return { p, llamada, enviados }
}

beforeEach(() => {
  document.body.innerHTML = ""
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe("documentoInterprete", () => {
  it("lleva la CSP del diseno: sin red salvo el CDN, workers blob:, sin imagenes ni frames", () => {
    const doc = documentoInterprete(URL_PY)
    expect(doc).toContain("Content-Security-Policy")
    expect(doc).toContain("default-src 'none'")
    expect(doc).toContain("'wasm-unsafe-eval'")
    expect(doc).toContain("worker-src blob:")
    expect(doc).toContain(`connect-src ${URL_PY}"`)
    expect(doc).not.toContain("img-src")
    expect(doc).not.toContain("frame-src")
  })
})

describe("urlPyodide", () => {
  it("en los builds apunta al origen de la app y la CSP del recuadro solo permite esa ruta", () => {
    const url = urlPyodide(true)
    expect(url).toBe(`${window.location.origin}/pyodide/v${PYODIDE_VERSION}/`)
    const doc = documentoInterprete(url)
    expect(doc).toContain(`connect-src ${url}"`)
    expect(doc).not.toContain("jsdelivr")
  })

  it("en el dev server usa el CDN", () => {
    expect(urlPyodide(false)).toBe(URL_PY)
  })
})

describe("crearInterpreteAislado", () => {
  it("monta el recuadro con sandbox allow-scripts y SIN allow-same-origin", async () => {
    const i = crearInterpreteAislado({ bootstrap: ["x=1"], pyodideUrl: URL_PY })
    const p = i.llamar("f", [], { timeoutMs: 100 }).catch(() => undefined)
    await vi.waitFor(() => expect(document.querySelector("iframe")).not.toBeNull())
    const f = iframeDelInterprete()
    expect(f.getAttribute("sandbox")).toBe("allow-scripts")
    expect(f.getAttribute("sandbox")).not.toContain("allow-same-origin")
    expect(f.getAttribute("srcdoc")).toContain("Content-Security-Policy")
    i.destruir()
    await p
  })

  it("no inyecta scripts ni define loadPyodide en la pagina de la app", async () => {
    const i = crearInterpreteAislado({ bootstrap: [], pyodideUrl: URL_PY })
    const p = i.llamar("f", [], { timeoutMs: 100 }).catch(() => undefined)
    await vi.waitFor(() => expect(document.querySelector("iframe")).not.toBeNull())
    expect(document.querySelectorAll("script").length).toBe(0)
    expect((window as unknown as { loadPyodide?: unknown }).loadPyodide).toBeUndefined()
    i.destruir()
    await p
  })

  it("flujo feliz: init con el bootstrap, llamar y resultado como string", async () => {
    const i = crearInterpreteAislado({ bootstrap: ["a", "b"], pyodideUrl: URL_PY })
    const { p, llamada, enviados } = await levantar(i, "__probar_run_case", ["s", "t"])
    const init = enviados.find((m) => m.tipo === "init")
    expect(init).toMatchObject({ bootstrap: ["a", "b"], url: URL_PY })
    expect(llamada).toMatchObject({ fn: "__probar_run_case", args: ["s", "t"] })
    desdeElRecuadro({ tipo: "resultado", id: llamada.id, json: '{"ok":1}' })
    await expect(p).resolves.toBe('{"ok":1}')
    expect(i.estaListo()).toBe(true)
    i.destruir()
  })

  it("ignora mensajes de otra ventana, de tipo desconocido o con id ajeno", async () => {
    const i = crearInterpreteAislado({ bootstrap: [], pyodideUrl: URL_PY })
    const { p, llamada } = await levantar(i)
    const otra = document.createElement("iframe")
    document.body.appendChild(otra)
    // otra ventana con el id correcto
    desdeElRecuadro({ tipo: "resultado", id: llamada.id, json: "robado" }, otra.contentWindow)
    // tipo fuera de la lista
    desdeElRecuadro({ tipo: "ejecutar", id: llamada.id, json: "x" })
    // id que no esta pendiente
    desdeElRecuadro({ tipo: "resultado", id: "ajeno", json: "x" })
    // basura
    desdeElRecuadro("hola")
    desdeElRecuadro(null)
    let resuelto = false
    p.then(() => {
      resuelto = true
    }).catch(() => undefined)
    await Promise.resolve()
    expect(resuelto).toBe(false)
    desdeElRecuadro({ tipo: "resultado", id: llamada.id, json: "bueno" })
    await expect(p).resolves.toBe("bueno")
    i.destruir()
  })

  it("plazo vencido: destruye el recuadro y rechaza con error de infraestructura", async () => {
    const i = crearInterpreteAislado({ bootstrap: [], pyodideUrl: URL_PY })
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] })
    const { p } = await levantar(i)
    p.catch(() => undefined)
    vi.advanceTimersByTime(1001)
    await expect(p).rejects.toBeInstanceOf(ErrorInterpreteAislado)
    expect(document.querySelector("iframe")).toBeNull()
    expect(i.estaListo()).toBe(false)
  })

  it("un error del recuadro rechaza esa llamada con el mensaje", async () => {
    const i = crearInterpreteAislado({ bootstrap: [], pyodideUrl: URL_PY })
    const { p, llamada } = await levantar(i)
    desdeElRecuadro({ tipo: "error", id: llamada.id, mensaje: "fallo del runtime" })
    await expect(p).rejects.toThrow("fallo del runtime")
    i.destruir()
  })

  it("una falla de carga rechaza y permite reintentar con un recuadro nuevo", async () => {
    const i = crearInterpreteAislado({ bootstrap: [], pyodideUrl: URL_PY })
    const p = i.llamar("f", [], { timeoutMs: 1000 })
    p.catch(() => undefined)
    await vi.waitFor(() => expect(document.querySelector("iframe")).not.toBeNull())
    desdeElRecuadro({ tipo: "montado" })
    desdeElRecuadro({ tipo: "error", mensaje: "No se pudo cargar Pyodide" })
    await expect(p).rejects.toBeInstanceOf(ErrorInterpreteAislado)
    expect(document.querySelector("iframe")).toBeNull()
    const p2 = i.llamar("f", [], { timeoutMs: 1000 })
    p2.catch(() => undefined)
    await vi.waitFor(() => expect(document.querySelector("iframe")).not.toBeNull())
    i.destruir()
  })

  it("rechaza nombres de funcion que no son identificadores", async () => {
    const i = crearInterpreteAislado({ bootstrap: [], pyodideUrl: URL_PY })
    await expect(i.llamar("f(); import os", [])).rejects.toBeInstanceOf(ErrorInterpreteAislado)
    expect(document.querySelector("iframe")).toBeNull()
  })
})
