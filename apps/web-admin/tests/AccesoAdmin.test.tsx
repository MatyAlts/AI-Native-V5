import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import type { ReactNode } from "react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { AccesoAdmin } from "../src/components/AccesoAdmin"

vi.mock("@clerk/clerk-react", () => ({
  SignOutButton: ({ children }: { children: ReactNode }) => <>{children}</>,
}))

function responder(...estados: number[]) {
  const fetchMock = vi.fn()
  for (const s of estados) {
    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ events: [] }), { status: s }))
  }
  vi.stubGlobal("fetch", fetchMock)
  return fetchMock
}

function montar() {
  render(
    <AccesoAdmin>
      <p>contenido del panel</p>
    </AccesoAdmin>,
  )
}

afterEach(() => vi.unstubAllGlobals())

describe("AccesoAdmin", () => {
  it("una cuenta administradora ve el panel", async () => {
    const fetchMock = responder(200)
    montar()
    expect(await screen.findByText("contenido del panel")).toBeInTheDocument()
    expect(String(fetchMock.mock.calls[0]?.[0])).toContain("/analytics/governance/events?limit=1")
  })

  it("con 403 no se dibuja el panel y se puede cerrar sesion", async () => {
    responder(403)
    montar()
    expect(await screen.findByText("Tu cuenta no tiene acceso a este panel")).toBeInTheDocument()
    expect(screen.queryByText("contenido del panel")).not.toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Cerrar sesión" })).toBeInTheDocument()
  })

  it("con otro error no abre el panel y permite reintentar", async () => {
    responder(503, 200)
    montar()
    await screen.findByRole("alert")
    expect(screen.queryByText("contenido del panel")).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "Reintentar" }))
    await waitFor(() => expect(screen.getByText("contenido del panel")).toBeInTheDocument())
  })
})
