/**
 * Aceptación HU-076 · C05 (orquestador, antes de construir).
 *
 * C05  Al abrir «Errores de la plataforma», el aviso dice que el mensaje les
 *      llega a los desarrolladores de la plataforma y que sirve para reportar
 *      errores y que la plataforma siga mejorando. Juani (02/12): «este mensaje
 *      les llega a los desarrolladores de la plataforma, su finalidad es
 *      mencionar los errores para que se siga mejorando». Al enviar, la
 *      confirmación no dice que le llegó a «tu docente».
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { PedirAyudaBoton } from "../../src/components/PedirAyudaModal"

beforeEach(() => {
  vi.stubGlobal(
    "fetch",
    vi.fn((_url: string, init?: RequestInit) => {
      const post = (init?.method ?? "GET") === "POST"
      const body = post ? { id: "p1", estado: "pendiente" } : []
      return Promise.resolve({
        ok: true,
        status: post ? 201 : 200,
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

async function abrir() {
  render(
    <PedirAyudaBoton
      tareaPracticaId="bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
      pantalla="episodio"
      ejercicioOrden={1}
      getToken={async () => "t"}
    />,
  )
  fireEvent.click(screen.getByTestId("pedir-ayuda-button"))
  return screen.findByTestId("pedir-ayuda-modal")
}

describe("HU-076 C05 · el aviso habla de los desarrolladores", () => {
  it("C05 dice que el mensaje les llega a los desarrolladores de la plataforma", async () => {
    const modal = await abrir()
    expect(modal.textContent).toMatch(/llega[^.]*desarrolladores de la plataforma/i)
  })

  it("C05 dice que sirve para que la plataforma siga mejorando", async () => {
    const modal = await abrir()
    expect(modal.textContent).toMatch(/mejor/i)
  })

  it("C05 la confirmación no dice que le llegó a tu docente", async () => {
    const modal = await abrir()
    fireEvent.change(within(modal).getByRole("textbox"), { target: { value: "No carga" } })
    fireEvent.click(within(modal).getByRole("button", { name: /^Enviar/ }))
    await waitFor(() => expect(within(modal).getByRole("status")).toBeInTheDocument())
    expect(within(modal).getByRole("status").textContent).not.toMatch(/docente/i)
  })
})
