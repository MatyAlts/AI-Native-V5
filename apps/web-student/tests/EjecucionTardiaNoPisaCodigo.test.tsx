/**
 * Una ejecucion que termina tarde no pisa lo que el alumno escribio despues
 * (PR #237, reporte de un alumno del Pre del 10/12/2026).
 *
 * Un programa PSeInt que espera un `Leer` puede quedar corriendo mientras el
 * alumno sigue editando. Cuando por fin termina, `onCodeExecuted` trae el
 * codigo CON EL QUE ARRANCO, que ya es viejo. `EpisodePage` guardaba ese
 * codigo en su espejo (`code`), y el espejo es lo que re-siembra el editor
 * cuando se vuelve a montar (cruzar el breakpoint mobile). Resultado: al
 * achicar o agrandar la ventana, el editor volvia al codigo de antes de la
 * edicion.
 *
 * El espejo ya sigue cada cambio real del buffer por `onCodeChange`; la
 * ejecucion no tiene nada que agregarle.
 *
 * Es la secuencia real del reporte: Ejecutar un programa con `Leer`, editar
 * mientras espera el dato, responder el `Leer`, y despues re-montar el editor.
 */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { EpisodeView } from "../src/pages/EpisodePage"
import { setupFetchMock } from "./_mocks"
import { editoresCreados, resetMonacoMock } from "./_monacoMock"

const TAREA_ID = "tp-tardia"
const EPISODIO_ID = "ep-tardia"
const CODIGO_INICIAL = `Algoritmo doble
	Definir n Como Entero
	Leer n
	Escribir n * 2
FinAlgoritmo
`
const CODIGO_EDITADO = `Algoritmo doble
	Definir n Como Entero
	Leer n
	Escribir "El doble es ", n * 2
FinAlgoritmo
`

const ESTADO_EPISODIO = {
  episode_id: EPISODIO_ID,
  tarea_practica_id: TAREA_ID,
  comision_id: "com-1",
  estado: "open",
  opened_at: "2026-12-10T21:00:00Z",
  closed_at: null,
  last_code_snapshot: null,
  messages: [],
  notes: [],
}

const TAREA = {
  id: TAREA_ID,
  codigo: "TP1",
  titulo: "Lectura",
  enunciado: "Enunciado",
  fecha_inicio: null,
  fecha_fin: null,
  peso: "1.00",
  estado: "published",
  version: 1,
  inicial_codigo: CODIGO_INICIAL,
  language: "pseint",
}

/** `matchMedia` controlable: `cruzarBreakpoint()` avisa a los oyentes, como
 * hace el navegador al achicar la ventana. */
let mobile = false
const oyentes = new Set<() => void>()
function instalarMatchMedia() {
  Object.defineProperty(window, "matchMedia", {
    writable: true,
    configurable: true,
    value: (query: string) => ({
      get matches() {
        return query.includes("max-width") ? mobile : false
      },
      media: query,
      onchange: null,
      addListener: () => {},
      removeListener: () => {},
      addEventListener: (_: string, f: () => void) => oyentes.add(f),
      removeEventListener: (_: string, f: () => void) => oyentes.delete(f),
      dispatchEvent: () => false,
    }),
  })
}
function cruzarBreakpoint() {
  mobile = !mobile
  for (const f of [...oyentes]) f()
}

function ultimoEditor() {
  const ed = editoresCreados[editoresCreados.length - 1]
  if (!ed) throw new Error("no hay editor montado")
  return ed
}

beforeEach(() => {
  resetMonacoMock()
  window.sessionStorage.clear()
  window.localStorage.clear()
  mobile = false
  oyentes.clear()
  instalarMatchMedia()
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe("ejecucion que termina tarde", () => {
  it("al re-montar el editor queda lo que el alumno escribio despues de ejecutar", async () => {
    setupFetchMock({
      "/resume": () => ({ ok: true }),
      [`/api/v1/tareas-practicas/${TAREA_ID}/ejercicios`]: () => [],
      [`/api/v1/tareas-practicas/${TAREA_ID}`]: () => TAREA,
      [`/api/v1/episodes/${EPISODIO_ID}`]: () => ESTADO_EPISODIO,
    })
    render(<EpisodeView episodeId={EPISODIO_ID} onExit={() => {}} />)

    await waitFor(() => expect(editoresCreados.length).toBeGreaterThanOrEqual(1))
    const ed1 = ultimoEditor()
    await waitFor(() => expect(ed1.getValue()).toBe(CODIGO_INICIAL))

    // 1. Ejecuta: la corrida queda esperando el `Leer`.
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /^Ejecutar/ }))
    })
    await waitFor(() => expect(screen.queryByLabelText("Dato para Leer")).not.toBeNull(), {
      timeout: 3000,
    })

    // 2. Mientras tanto, edita.
    act(() => {
      ed1.__tipear(CODIGO_EDITADO)
    })

    // 3. Responde el `Leer`: la corrida termina con el codigo con el que arranco.
    const campo = screen.getByLabelText("Dato para Leer") as HTMLInputElement
    await act(async () => {
      fireEvent.change(campo, { target: { value: "21" } })
    })
    await act(async () => {
      fireEvent.keyDown(campo, { key: "Enter", code: "Enter" })
    })
    await waitFor(() => expect(screen.queryByLabelText("Dato para Leer")).toBeNull())

    // 4. Cruza el breakpoint: el editor se desmonta y se vuelve a sembrar.
    const montados = editoresCreados.length
    await act(async () => {
      cruzarBreakpoint()
    })
    await waitFor(() => expect(editoresCreados.length).toBeGreaterThan(montados))
    const ed2 = ultimoEditor()

    expect(ed2.__opciones.value).toBe(CODIGO_EDITADO)
  })
})
