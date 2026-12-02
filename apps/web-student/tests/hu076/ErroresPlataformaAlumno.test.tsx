/**
 * Aceptación HU-076 · lado alumno (orquestador, antes de construir; el
 * constructor no la modifica).
 *
 * C01  El botón y la ventana dicen «Errores de la plataforma». No hay que
 *      elegir motivo: lo que se manda va con categoría `error_plataforma`.
 * C02  La ventana aclara que las dudas del ejercicio van al tutor.
 * N02  Ni el botón, ni la ventana, ni la ayuda (botón ?) dicen «Pedir ayuda a
 *      tu docente» ni «pedido de ayuda».
 * N01  Mismo endpoint de siempre (`POST /api/v1/pedidos-ayuda`).
 *
 * Contrato observable: el botón sigue siendo `data-testid="pedir-ayuda-button"`
 * (lo usa el tour) y la ventana `data-testid="pedir-ayuda-modal"`; enviar es un
 * botón cuyo nombre empieza con «Enviar».
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { ReactNode } from "react"
import { PedirAyudaBoton } from "../../src/components/PedirAyudaModal"
import { helpContent } from "../../src/utils/helpContent"

/** El nombre de la función, no la frase suelta «sin pedir ayuda». */
const NOMBRE_VIEJO = /pedidos? de ayuda|pedir ayuda a tu docente/i

const TP = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
const EP = "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee"

interface Llamada {
  url: string
  method: string
  body: Record<string, unknown> | null
}
let llamadas: Llamada[]

beforeEach(() => {
  llamadas = []
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET"
      llamadas.push({
        url: String(url),
        method,
        body: init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : null,
      })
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
      ejercicioOrden={2}
      episodeId={EP}
      getToken={async () => "t"}
    />,
  )
}

async function abrir() {
  const boton = screen.getByTestId("pedir-ayuda-button")
  fireEvent.click(boton)
  return screen.findByTestId("pedir-ayuda-modal")
}

describe("HU-076 C01 · el alumno reporta errores de la plataforma", () => {
  it("C01 el botón dice «Errores de la plataforma»", () => {
    montar()
    expect(screen.getByTestId("pedir-ayuda-button")).toHaveTextContent(/Errores de la plataforma/i)
  })

  it("C01 la ventana se titula «Errores de la plataforma»", async () => {
    montar()
    await abrir()
    expect(screen.getByRole("dialog")).toHaveTextContent(/Errores de la plataforma/i)
  })

  it("C01 no hay que elegir motivo", async () => {
    montar()
    const modal = await abrir()
    expect(within(modal).queryAllByRole("radio")).toHaveLength(0)
    expect(modal.textContent).not.toMatch(/Duda sobre la consigna|No puedo avanzar/)
  })

  it("C01 se puede enviar con solo el mensaje, y va como error de la plataforma al endpoint de siempre", async () => {
    montar()
    const modal = await abrir()
    const texto = within(modal).getByRole("textbox")
    fireEvent.change(texto, { target: { value: "Probar no responde" } })
    const enviar = within(modal).getByRole("button", { name: /^Enviar/ })
    expect(enviar).not.toBeDisabled()
    fireEvent.click(enviar)
    await waitFor(() => expect(llamadas.some((l) => l.method === "POST")).toBe(true))
    const post = llamadas.find((l) => l.method === "POST") as Llamada
    expect(post.url).toMatch(/\/api\/v1\/pedidos-ayuda$/)
    expect(post.body?.categoria).toBe("error_plataforma")
    expect(post.body?.mensaje).toBe("Probar no responde")
  })
})

describe("HU-076 C02 · las dudas van al tutor", () => {
  it("C02 la ventana dice que las dudas del ejercicio se le preguntan al tutor", async () => {
    montar()
    const modal = await abrir()
    expect(modal.textContent).toMatch(/dudas?[^.]*tutor/i)
  })
})

describe("HU-076 N02 · no dice «pedir ayuda»", () => {
  it("N02 ni el botón ni la ventana dicen «pedir ayuda» o «pedido de ayuda»", async () => {
    montar()
    await abrir()
    expect(document.body.textContent).not.toMatch(NOMBRE_VIEJO)
  })

  it("N02 la ayuda de la plataforma (botón ?) no lo nombra así", () => {
    for (const [clave, entrada] of Object.entries(helpContent)) {
      const { container } = render(<>{entrada as ReactNode}</>)
      expect(container.textContent ?? "", `helpContent.${clave}`).not.toMatch(NOMBRE_VIEJO)
      cleanup()
    }
  })
})
