/**
 * HU-114 (aceptacion): la plataforma se llama «Active Socrático».
 * C01: la pestaña del navegador. C03: el encabezado y la pantalla de ingreso del
 * alumno, montando el layout real de Clerk (como Hu022RootCableado).
 */
import { readFileSync } from "node:fs"
import { resolve } from "node:path"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { RouterProvider, createMemoryHistory, createRouter } from "@tanstack/react-router"
import { cleanup, render, screen } from "@testing-library/react"
import type { ReactNode } from "react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { setupFetchMock } from "./_mocks"

const clerk = vi.hoisted(() => ({ signedIn: true }))

vi.mock("@clerk/clerk-react", () => ({
  useAuth: () => ({ isLoaded: true, isSignedIn: clerk.signedIn }),
  useUser: () => ({
    isLoaded: true,
    user: clerk.signedIn
      ? {
          id: "user_hu114",
          fullName: "Alumno Prueba",
          firstName: "Alumno",
          lastName: "Prueba",
          primaryEmailAddress: { emailAddress: "alumno@utn.edu" },
        }
      : null,
  }),
  SignedOut: ({ children }: { children: ReactNode }) => (clerk.signedIn ? null : <>{children}</>),
  SignInButton: ({ children }: { children: ReactNode }) => <>{children}</>,
  SignUpButton: ({ children }: { children: ReactNode }) => <>{children}</>,
  UserButton: () => null,
}))

async function montar() {
  vi.resetModules()
  vi.stubEnv("VITE_CLERK_PUBLISHABLE_KEY", "pk_test_hu114")
  setupFetchMock({
    "/api/v1/comisiones/mis": () => ({ data: [] }),
    "/api/v1/materias/mias": () => ({ data: [] }),
  })
  const { routeTree } = await import("../src/routeTree.gen")
  const router = createRouter({
    routeTree,
    history: createMemoryHistory({ initialEntries: ["/"] }),
    context: { getToken: async () => null },
  })
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn()
  clerk.signedIn = true
  window.localStorage.clear()
})

afterEach(() => {
  cleanup()
  vi.unstubAllEnvs()
})

describe("HU-114 · el alumno ve «Active Socrático»", () => {
  it("C01: la pestaña del navegador dice «Active Socrático · Estudiante»", () => {
    const html = readFileSync(resolve(__dirname, "../index.html"), "utf8")
    expect(html).toContain("<title>Active Socrático · Estudiante</title>")
  })

  it("C03: el encabezado dice «Active Socrático» y no «Plataforma N4»", async () => {
    await montar()
    // Control positivo: el layout del alumno esta montado.
    expect(await screen.findByText("Unirte a una comisión")).toBeTruthy()
    const titulo = screen.getByRole("heading", { level: 1 })
    expect(titulo.textContent).toContain("Active Socrático")
    expect(titulo.textContent).toContain("UTN")
    expect(document.body.textContent).not.toContain("Plataforma N4")
  })

  it("C03: la pantalla de ingreso da la bienvenida a Active Socrático", async () => {
    clerk.signedIn = false
    await montar()
    expect(await screen.findByText("Te damos la bienvenida a Active Socrático")).toBeTruthy()
    expect(document.body.textContent).not.toContain("Plataforma N4")
  })
})
