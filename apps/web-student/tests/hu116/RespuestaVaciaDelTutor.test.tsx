/**
 * Aceptación HU-116 (web-student) · si el tutor no manda texto, el alumno se
 * entera y puede reintentar.
 *
 * Pre 12/12/2026: con una respuesta vacía el alumno se quedaba mirando la
 * burbuja del tutor sin texto. El aviso «El tutor está saturado…» con
 * «Reintentar» ya existe para cuando el tutor falla: tiene que salir también
 * cuando el stream termina sin texto.
 *
 * C05  Stream que termina en `done` sin ningún chunk con texto: aparece el aviso
 *      con Reintentar y no queda una burbuja del tutor vacía.
 * N04  Una respuesta con texto se muestra y no aparece el aviso.
 */
import { act, fireEvent, render, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { EpisodeView } from "../../src/pages/EpisodePage"
import { setupFetchMock } from "../_mocks"
import { editoresCreados, resetMonacoMock } from "../_monacoMock"

const EP = "ep-hu116"
const TAREA = "tp-hu116"
const PREGUNTA = "¿cómo ves mi lógica?"
const TEXTO = "¿Qué pasa si el número es negativo?"

function sse(eventos: object[]): Response {
  const encoder = new TextEncoder()
  const lineas = eventos.map((e) => `data: ${JSON.stringify(e)}\n`)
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

function montar(respuesta: object[]) {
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
      opened_at: "2026-12-12T12:00:00Z",
      closed_at: null,
      last_code_snapshot: "Algoritmo a\nFinAlgoritmo\n",
      messages: [],
      notes: [],
    }),
  })
  const base = globalThis.fetch
  vi.stubGlobal("fetch", async (url: string | URL | Request, init?: RequestInit) => {
    const u = typeof url === "string" ? url : url.toString()
    if (u.includes(`/api/v1/episodes/${EP}/message`)) return sse(respuesta)
    return (base as typeof fetch)(url as never, init)
  })
  return render(<EpisodeView episodeId={EP} onExit={() => {}} />)
}

async function preguntar(vista: ReturnType<typeof render>) {
  await waitFor(() => expect(editoresCreados.length).toBeGreaterThanOrEqual(1))
  const input = (await vista.findAllByTestId("tutor-input"))[0] as HTMLTextAreaElement
  await act(async () => {
    fireEvent.change(input, { target: { value: PREGUNTA } })
  })
  await act(async () => {
    fireEvent.keyDown(input, { key: "Enter" })
  })
}

beforeEach(() => {
  Element.prototype.scrollIntoView = () => {}
  resetMonacoMock()
  window.sessionStorage.clear()
  window.localStorage.clear()
  window.sessionStorage.setItem("active-episode-id", EP)
})
afterEach(() => vi.unstubAllGlobals())

describe("HU-116 · respuesta vacía del tutor", () => {
  it("C05: sin texto, aparece el aviso con Reintentar y no queda la burbuja vacía", async () => {
    const vista = montar([
      { type: "chunk", content: "" },
      { type: "done", chunks_used_hash: "h", seqs: {} },
    ])
    await preguntar(vista)
    const aviso = await vista.findByTestId("tutor-send-error", {}, { timeout: 3000 })
    expect(aviso.textContent).toMatch(/reintent/i)
    expect(vista.getByTestId("tutor-retry-button")).toBeTruthy()
    // La pregunta del alumno quedó, la respuesta vacía del tutor no.
    const log = vista.container.textContent ?? ""
    expect(log).toContain(PREGUNTA)
    expect(vista.queryAllByText(/escribiendo…/i)).toHaveLength(0)
  })

  it("N04: con texto, se muestra la respuesta y no aparece el aviso", async () => {
    const vista = montar([
      { type: "chunk", content: TEXTO },
      { type: "done", chunks_used_hash: "h", seqs: {} },
    ])
    await preguntar(vista)
    await vista.findAllByText(TEXTO, {}, { timeout: 3000 })
    expect(vista.queryByTestId("tutor-send-error")).toBeNull()
  })
})
