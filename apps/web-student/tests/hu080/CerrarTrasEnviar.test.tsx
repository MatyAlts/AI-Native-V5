/**
 * Aceptación HU-080 (orquestador, antes de construir; el constructor no la
 * modifica).
 *
 * Corrida 07: después de enviar un reporte en «Errores de la plataforma», la
 * confirmación queda sin un botón para cerrar (solo la cruz del encabezado,
 * Escape o clic afuera).
 *
 * C01  Después de enviar, dentro de la ventana hay un botón con el texto
 *      visible «Cerrar» (no solo una cruz con aria-label).
 * C02  Ese botón cierra la ventana.
 * N01  Antes de enviar no aparece ese botón (el formulario sigue igual: el
 *      botón principal es «Enviar»).
 * N02  Si el envío falla, no se muestra la confirmación ni ese botón.
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { PedirAyudaBoton } from "../../src/components/PedirAyudaModal"

const TP = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
const EP = "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee"

let postFalla: boolean

beforeEach(() => {
  postFalla = false
  vi.stubGlobal(
    "fetch",
    vi.fn((_url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET"
      if (method === "POST" && postFalla) {
        return Promise.resolve({
          ok: false,
          status: 500,
          json: () => Promise.resolve({ detail: "error" }),
          text: () => Promise.resolve('{"detail":"error"}'),
        } as Response)
      }
      const body = method === "POST" ? { id: "p1", estado: "pendiente" } : []
      return Promise.resolve({
        ok: true,
        status: method === "POST" ? 201 : 200,
        json: () => Promise.resolve(body),
        text: () => Promise.resolve(JSON.stringify(body)),
      } as Response)
    }),
  )
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

function montar() {
  render(
    <PedirAyudaBoton
      tareaPracticaId={TP}
      pantalla="episodio"
      ejercicioOrden={1}
      episodeId={EP}
      getToken={async () => "t"}
    />,
  )
}

async function abrirYEscribir() {
  fireEvent.click(screen.getByTestId("pedir-ayuda-button"))
  const modal = await screen.findByTestId("pedir-ayuda-modal")
  fireEvent.change(within(modal).getByRole("textbox"), {
    target: { value: "apreté Probar y no pasó nada" },
  })
  return modal
}

/** Botón «Cerrar» con TEXTO visible, no la cruz del encabezado. */
function botonCerrarConTexto(modal: HTMLElement): HTMLElement | undefined {
  return within(modal)
    .queryAllByRole("button")
    .find((b) => b.textContent?.trim() === "Cerrar")
}

describe("HU-080 · cerrar la ventana después de enviar", () => {
  it("C01 · tras enviar aparece un botón «Cerrar» con texto visible", async () => {
    montar()
    const modal = await abrirYEscribir()
    fireEvent.click(within(modal).getByRole("button", { name: /^Enviar/ }))
    await within(modal).findByText(/Gracias/)
    expect(botonCerrarConTexto(modal)).toBeDefined()
  })

  it("C02 · ese botón cierra la ventana", async () => {
    montar()
    const modal = await abrirYEscribir()
    fireEvent.click(within(modal).getByRole("button", { name: /^Enviar/ }))
    await within(modal).findByText(/Gracias/)
    const cerrar = botonCerrarConTexto(modal)
    expect(cerrar).toBeDefined()
    fireEvent.click(cerrar as HTMLElement)
    await waitFor(() => expect(screen.queryByTestId("pedir-ayuda-modal")).toBeNull())
  })

  it("N01 · antes de enviar no hay botón «Cerrar» con texto; sigue el «Enviar»", async () => {
    montar()
    const modal = await abrirYEscribir()
    expect(botonCerrarConTexto(modal)).toBeUndefined()
    expect(within(modal).getByRole("button", { name: /^Enviar/ })).toBeTruthy()
  })

  it("N02 · si el envío falla no aparece la confirmación ni el botón", async () => {
    postFalla = true
    montar()
    const modal = await abrirYEscribir()
    fireEvent.click(within(modal).getByRole("button", { name: /^Enviar/ }))
    await within(modal).findByRole("alert")
    expect(within(modal).queryByText(/Gracias/)).toBeNull()
    expect(botonCerrarConTexto(modal)).toBeUndefined()
  })
})
