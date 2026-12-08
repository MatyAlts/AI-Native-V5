/**
 * Aceptación HU-102 · Recargar (F5) enseguida después de escribir no pierde el código.
 *
 * Piloto 08/12/2026: «Si el alumno aprieta F5 enseguida después de escribir, el
 * editor vuelve a la plantilla y lo último se pierde, sin aviso». El borrador local
 * se escribe recién cuando vence el debounce de 1 s (`onEditDebounced`), y en una
 * recarga React no corre la limpieza del editor (que es la que vuelca lo
 * pendiente). Lo único que el navegador garantiza al irse es `pagehide`.
 *
 * Cómo se simula una recarga real: se dispara `pagehide`, se copia el
 * localStorage EN ESE MOMENTO (es lo que sobrevive al F5) y recién después se
 * desmonta. El desmontaje de jsdom sí corre la limpieza; por eso se restaura la
 * copia antes de volver a montar.
 *
 * C01  Tipear y disparar `pagehide` sin esperar el debounce deja el borrador
 *      local con el código nuevo y el episode_id actual.
 * C02  Al volver a montar después del «F5» el editor abre con ese código, aunque
 *      el servidor todavía tenga el snapshot viejo.
 * N01  `pagehide` sin haber tipeado no escribe borrador: la plantilla no se
 *      guarda como código del alumno (guard de BUG-1).
 */
import { act, render, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { readArtefactoDraft } from "../../src/lib/artefactos"
import { EpisodeView } from "../../src/pages/EpisodePage"
import { setupFetchMock } from "../_mocks"
import { editoresCreados, resetMonacoMock } from "../_monacoMock"

const TAREA_ID = "tp-f5"
const EPISODIO_ID = "ep-f5"
const ENTREGA_ID = "entrega-f5"
const ORDEN = 1
const EJ_ID = "ej-f5"
const PLANTILLA = "Algoritmo cuenta\n    // escribí acá\nFinAlgoritmo\n"
const VIEJO = "Algoritmo cuenta\n    Escribir 1\nFinAlgoritmo\n"
const NUEVO = "Algoritmo cuenta\n    Escribir 1\n    Escribir 2\nFinAlgoritmo\n"

function montar(snapshot: string | null) {
  setupFetchMock({
    "/resume": () => ({ ok: true }),
    [`/api/v1/tareas-practicas/${TAREA_ID}/ejercicios`]: () => [
      {
        id: "tpe-1",
        tarea_practica_id: TAREA_ID,
        ejercicio_id: EJ_ID,
        orden: ORDEN,
        peso_en_tp: "1.00",
        ejercicio: {
          id: EJ_ID,
          titulo: "Cuenta",
          enunciado: "x",
          language: "pseint",
          inicial_codigo: PLANTILLA,
          test_cases: [],
        },
      },
    ],
    [`/api/v1/tareas-practicas/${TAREA_ID}`]: () => ({
      id: TAREA_ID,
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
    [`/api/v1/episodes/${EPISODIO_ID}`]: () => ({
      episode_id: EPISODIO_ID,
      tarea_practica_id: TAREA_ID,
      comision_id: "com-1",
      estado: "open",
      opened_at: "2026-12-08T10:00:00Z",
      closed_at: null,
      last_code_snapshot: snapshot,
      messages: [],
      notes: [],
      ejercicio_id: EJ_ID,
      ejercicio_orden: ORDEN,
    }),
  })
  return render(
    <EpisodeView
      episodeId={EPISODIO_ID}
      onExit={() => {}}
      ejercicioContext={{ entregaId: ENTREGA_ID, ejercicioId: EJ_ID, ejercicioOrden: ORDEN }}
    />,
  )
}

async function editorSembradoCon(n: number, valor: string) {
  await waitFor(() => expect(editoresCreados.length).toBeGreaterThanOrEqual(n))
  await waitFor(() => expect(editoresCreados[n - 1]?.getValue()).toBe(valor))
}

function recargar(): Record<string, string> {
  act(() => {
    window.dispatchEvent(new Event("pagehide"))
  })
  const copia: Record<string, string> = {}
  for (let i = 0; i < window.localStorage.length; i++) {
    const k = window.localStorage.key(i) as string
    copia[k] = window.localStorage.getItem(k) as string
  }
  return copia
}

beforeEach(() => {
  resetMonacoMock()
  window.sessionStorage.clear()
  window.localStorage.clear()
})
afterEach(() => vi.unstubAllGlobals())

describe("HU-102 · F5 enseguida después de escribir", () => {
  it("C01: pagehide sin esperar el debounce guarda el borrador con el código nuevo", async () => {
    const vista = montar(VIEJO)
    await editorSembradoCon(1, VIEJO)
    act(() => editoresCreados[0]?.__tipear(NUEVO))
    recargar()
    const borrador = readArtefactoDraft(ENTREGA_ID, ORDEN)
    expect(borrador?.codigo).toBe(NUEVO)
    expect(borrador?.episode_id).toBe(EPISODIO_ID)
    vista.unmount()
  })

  it("C02: después del F5 el editor abre con lo último que escribió el alumno", async () => {
    const vista = montar(VIEJO)
    await editorSembradoCon(1, VIEJO)
    act(() => editoresCreados[0]?.__tipear(NUEVO))
    const sobrevive = recargar()
    vista.unmount()
    window.localStorage.clear()
    for (const [k, v] of Object.entries(sobrevive)) window.localStorage.setItem(k, v)

    montar(VIEJO)
    await editorSembradoCon(2, NUEVO)
  })

  it("N01: pagehide sin tipear no guarda la plantilla como código del alumno", async () => {
    const vista = montar(null)
    await editorSembradoCon(1, PLANTILLA)
    recargar()
    expect(readArtefactoDraft(ENTREGA_ID, ORDEN)).toBeNull()
    vista.unmount()
  })
})
