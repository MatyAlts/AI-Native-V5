/**
 * Aceptación HU-106 · El tutor ve el código que el alumno acaba de escribir.
 *
 * Piloto 08/12/2026: un alumno preguntó «¿qué tengo en la línea 2?» un segundo
 * después de terminar de escribir y el tutor respondió sobre la plantilla vieja.
 * El tutor-service actualiza su `current_code` cuando le llega `edicion_codigo`,
 * que sale del editor recién con 1 s de pausa y por la cola durable del CTR. La
 * pregunta (`POST /message`) no espera a ninguno de los dos.
 *
 * El envío de la edición se hace lento a propósito (200 ms) para que la carrera
 * del piloto se vea en el test.
 *
 * C01  Tipear y mandar enseguida una pregunta: el `edicion_codigo` con el código
 *      nuevo TERMINA antes de que EMPIECE el `POST /message`.
 * N01  Si el envío de la edición se cuelga, la pregunta sale igual en menos de
 *      3 s: el tutor no queda trabado por el CTR.
 * N02  Mandar una pregunta sin haber tipeado no inventa un `edicion_codigo`.
 */
import { act, fireEvent, render, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { EpisodeView } from "../../src/pages/EpisodePage"
import { setupFetchMock } from "../_mocks"
import { editoresCreados, resetMonacoMock } from "../_monacoMock"

const EP = "ep-hu106"
const TAREA = "tp-hu106"
const VIEJO = "Algoritmo a\n    // escribí acá\nFinAlgoritmo\n"
const NUEVO = 'Algoritmo a\n    Escribir "hola"\nFinAlgoritmo\n'

function sse(): Response {
  const encoder = new TextEncoder()
  const lineas = [
    { type: "chunk", content: "¿Qué hace la línea 2?" },
    { type: "done", chunks_used_hash: "h", seqs: {} },
  ].map((e) => `data: ${JSON.stringify(e)}\n`)
  let i = 0
  return {
    ok: true,
    status: 200,
    body: {
      getReader: () => ({
        read: async () => {
          if (i >= lineas.length) return { done: true, value: undefined }
          return { done: false, value: encoder.encode(lineas[i++] ?? "") }
        },
        releaseLock: () => {},
        cancel: async () => {},
      }),
    },
  } as unknown as Response
}

type Marca = { que: string; t: number; snapshot?: string }

function montar(edicion: "lenta" | "colgada") {
  setupFetchMock({
    "/resume": () => ({ ok: true }),
    [`/api/v1/tareas-practicas/${TAREA}`]: () => ({
      id: TAREA,
      codigo: "TP",
      titulo: "TP",
      enunciado: "x",
      fecha_inicio: null,
      fecha_fin: null,
      peso: "1.00",
      estado: "published",
      version: 1,
      inicial_codigo: null,
      language: "pseint",
      permite_pausa: true,
    }),
    [`/api/v1/episodes/${EP}`]: () => ({
      episode_id: EP,
      tarea_practica_id: TAREA,
      comision_id: "com-1",
      estado: "open",
      opened_at: "2026-12-08T10:00:00Z",
      closed_at: null,
      last_code_snapshot: VIEJO,
      messages: [],
      notes: [],
    }),
  })
  const marcas: Marca[] = []
  const t0 = Date.now()
  const base = globalThis.fetch
  vi.stubGlobal("fetch", async (url: string | URL | Request, init?: RequestInit) => {
    const u = typeof url === "string" ? url : url.toString()
    if (u.includes(`/api/v1/episodes/${EP}/events/edicion_codigo`)) {
      const body = JSON.parse(String(init?.body ?? "{}"))
      const snapshot = body?.payload?.snapshot ?? body?.snapshot
      marcas.push({ que: "edicion:inicio", t: Date.now() - t0, snapshot })
      if (edicion === "colgada") return new Promise<Response>(() => {})
      await new Promise((r) => setTimeout(r, 200))
      marcas.push({ que: "edicion:fin", t: Date.now() - t0, snapshot })
      return { ok: true, status: 201, json: async () => ({}), text: async () => "{}" } as Response
    }
    if (u.includes(`/api/v1/episodes/${EP}/message`)) {
      marcas.push({ que: "mensaje:inicio", t: Date.now() - t0 })
      return sse()
    }
    return (base as typeof fetch)(url as never, init)
  })
  const vista = render(<EpisodeView episodeId={EP} onExit={() => {}} />)
  return { vista, marcas }
}

async function preguntar(vista: ReturnType<typeof render>, texto: string) {
  const input = (await vista.findAllByTestId("tutor-input"))[0] as HTMLTextAreaElement
  await act(async () => {
    fireEvent.change(input, { target: { value: texto } })
  })
  await act(async () => {
    fireEvent.keyDown(input, { key: "Enter" })
  })
}

async function editorListo() {
  await waitFor(() => expect(editoresCreados.length).toBeGreaterThanOrEqual(1))
  await waitFor(() => expect(editoresCreados[0]?.getValue()).toBe(VIEJO))
}

beforeEach(() => {
  Element.prototype.scrollIntoView = () => {}
  resetMonacoMock()
  window.sessionStorage.clear()
  window.localStorage.clear()
  window.sessionStorage.setItem("active-episode-id", EP)
})
afterEach(() => vi.unstubAllGlobals())

describe("HU-106 · el tutor ve el código recién escrito", () => {
  it("C01: la edición con el código nuevo llega antes que la pregunta", async () => {
    const { vista, marcas } = montar("lenta")
    await editorListo()
    act(() => editoresCreados[0]?.__tipear(NUEVO))
    await preguntar(vista, "¿qué tengo en la línea 2?")
    await waitFor(() => expect(marcas.some((m) => m.que === "mensaje:inicio")).toBe(true))
    const fin = marcas.find((m) => m.que === "edicion:fin" && m.snapshot === NUEVO)
    const mensaje = marcas.find((m) => m.que === "mensaje:inicio")
    expect(fin, JSON.stringify(marcas)).toBeTruthy()
    expect(marcas.indexOf(fin as Marca)).toBeLessThan(marcas.indexOf(mensaje as Marca))
  })

  it("N01: con el CTR colgado, la pregunta sale igual en menos de 3 s", async () => {
    const { vista, marcas } = montar("colgada")
    await editorListo()
    act(() => editoresCreados[0]?.__tipear(NUEVO))
    const antes = Date.now()
    await preguntar(vista, "¿qué tengo en la línea 2?")
    await waitFor(() => expect(marcas.some((m) => m.que === "mensaje:inicio")).toBe(true), {
      timeout: 3000,
    })
    expect(Date.now() - antes).toBeLessThan(3000)
  })

  it("N02: preguntar sin haber tipeado no inventa una edición", async () => {
    const { vista, marcas } = montar("lenta")
    await editorListo()
    await preguntar(vista, "¿por dónde empiezo?")
    await waitFor(() => expect(marcas.some((m) => m.que === "mensaje:inicio")).toBe(true))
    await new Promise((r) => setTimeout(r, 1300))
    expect(marcas.filter((m) => m.que === "edicion:inicio")).toEqual([])
  })
})
