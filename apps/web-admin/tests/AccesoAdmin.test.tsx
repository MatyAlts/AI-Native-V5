import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import type { ReactNode } from "react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { AccesoAdmin } from "../src/components/AccesoAdmin"
import { Router } from "../src/router/Router"
import { renderConQuery } from "./_mocks"

const sesion = vi.hoisted(() => ({
  user: { id: "user_1", primaryEmailAddress: { emailAddress: "ana.perez@ejemplo.edu.ar" } },
}))

vi.mock("@clerk/clerk-react", () => ({
  SignOutButton: ({ children }: { children: ReactNode }) => <>{children}</>,
  UserButton: () => null,
  useUser: () => ({ user: sesion.user }),
}))

const SONDEO = "/api/v1/analytics/pedagogia/scopes"
const PANEL = <p>contenido del panel</p>

function responder(...respuestas: (number | Error)[]) {
  const fetchMock = vi.fn()
  for (const r of respuestas) {
    if (r instanceof Error) fetchMock.mockRejectedValueOnce(r)
    else fetchMock.mockResolvedValueOnce(new Response("{}", { status: r }))
  }
  vi.stubGlobal("fetch", fetchMock)
  return fetchMock
}

const urls = (f: ReturnType<typeof vi.fn>) => f.mock.calls.map((c) => String(c[0]))

beforeEach(() => {
  sesion.user = {
    id: "user_1",
    primaryEmailAddress: { emailAddress: "ana.perez@ejemplo.edu.ar" },
  }
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe("AccesoAdmin", () => {
  it("una cuenta administradora ve el panel", async () => {
    const fetchMock = responder(200)
    renderConQuery(<AccesoAdmin>{PANEL}</AccesoAdmin>)
    expect(await screen.findByText("contenido del panel")).toBeInTheDocument()
    expect(urls(fetchMock)).toEqual([SONDEO])
  })

  it("con 403 no se monta el panel real ni sale otro pedido", async () => {
    const fetchMock = responder(403)
    renderConQuery(
      <AccesoAdmin>
        <Router />
      </AccesoAdmin>,
    )
    expect(
      await screen.findByRole("heading", {
        name: "Tu cuenta no tiene acceso al panel de administración",
      }),
    ).toBeInTheDocument()
    expect(screen.getByText("ana.perez@ejemplo.edu.ar")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Cerrar sesión" })).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Reintentar" })).not.toBeInTheDocument()
    expect(screen.queryByText("Universidades")).not.toBeInTheDocument()
    expect(urls(fetchMock)).toEqual([SONDEO])
  })

  it("mientras comprueba no monta el panel ni pide otra cosa", () => {
    const fetchMock = vi.fn(() => new Promise<Response>(() => {}))
    vi.stubGlobal("fetch", fetchMock)
    renderConQuery(
      <AccesoAdmin>
        <Router />
      </AccesoAdmin>,
    )
    expect(screen.getByRole("status")).toHaveTextContent("Comprobando acceso…")
    expect(screen.queryByText("Universidades")).not.toBeInTheDocument()
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it.each([
    ["401", 401],
    ["500", 500],
    ["503", 503],
    ["un error de red", new TypeError("Failed to fetch")],
  ])("con %s ofrece reintentar, no dice que no tiene acceso", async (_nombre, falla) => {
    responder(falla, 200)
    renderConQuery(<AccesoAdmin>{PANEL}</AccesoAdmin>)
    expect(await screen.findByRole("alert")).toHaveTextContent("No pudimos comprobar tu acceso")
    expect(screen.queryByText("contenido del panel")).not.toBeInTheDocument()
    expect(screen.queryByText(/no tiene acceso al panel/)).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "Reintentar" }))
    expect(await screen.findByText("contenido del panel")).toBeInTheDocument()
  })

  it("si cambia la cuenta vuelve a comprobar y no hereda el permiso", async () => {
    const fetchMock = responder(200, 403)
    const { rerender } = render(<AccesoAdmin>{PANEL}</AccesoAdmin>)
    await screen.findByText("contenido del panel")
    sesion.user = { id: "user_2", primaryEmailAddress: { emailAddress: "otra@ejemplo.edu.ar" } }
    rerender(<AccesoAdmin>{PANEL}</AccesoAdmin>)
    expect(screen.queryByText("contenido del panel")).not.toBeInTheDocument()
    await waitFor(() => expect(screen.getByText("otra@ejemplo.edu.ar")).toBeInTheDocument())
    expect(fetchMock).toHaveBeenCalledTimes(2)
  })
})
