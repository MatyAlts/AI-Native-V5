/**
 * Ciclo de vida de los borradores locales segun la sesion, montando el layout
 * REAL de Clerk (mismo armado que `Hu022RootCableado.test.tsx`).
 *
 * Se conservan mientras Clerk carga y mientras el usuario es el mismo; se
 * borran al quedar la sesion cerrada o al entrar otro usuario.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { RouterProvider, createMemoryHistory, createRouter } from "@tanstack/react-router"
import { cleanup, render, screen, waitFor } from "@testing-library/react"
import type { ReactNode } from "react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { setupFetchMock } from "./_mocks"

const clerk = vi.hoisted(() => ({ signedIn: true, loaded: true, userId: "user_a" }))

vi.mock("@clerk/clerk-react", () => ({
  useAuth: () => ({
    isLoaded: clerk.loaded,
    isSignedIn: clerk.loaded ? clerk.signedIn : undefined,
  }),
  useUser: () => ({
    isLoaded: clerk.loaded,
    user:
      clerk.loaded && clerk.signedIn
        ? {
            id: clerk.userId,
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

const BORRADOR = "entrega_artefacto_entrega-1_1"
const VALOR = JSON.stringify({
  orden: 1,
  ejercicio_id: null,
  episode_id: null,
  codigo: "print(1)",
  language: "python",
  saved_at: 1,
})

/** Una carga de pagina: modulos frescos y `localStorage` tal como quedo. */
async function cargarPagina() {
  cleanup()
  vi.resetModules()
  vi.stubEnv("VITE_CLERK_PUBLISHABLE_KEY", "pk_test_borradores")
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
  if (!clerk.loaded) await screen.findByTestId("clerk-cargando")
  else if (!clerk.signedIn) await screen.findByText("Te damos la bienvenida a Active Socrático")
  else await screen.findByText("Unirte a una comisión")
}

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn()
  Object.assign(clerk, { signedIn: true, loaded: true, userId: "user_a" })
  window.localStorage.clear()
  setupFetchMock({
    "/api/v1/comisiones/mis": () => ({ data: [] }),
    "/api/v1/materias/mias": () => ({ data: [] }),
  })
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
  window.localStorage.clear()
})

describe("borradores locales y sesion", { timeout: 60_000 }, () => {
  it("recarga mientras Clerk carga: se conservan", async () => {
    window.localStorage.setItem(BORRADOR, VALOR)
    clerk.loaded = false
    await cargarPagina()
    expect(window.localStorage.getItem(BORRADOR)).toBe(VALOR)
  })

  it("borradores guardados sin dueño registrado: el alumno con sesion los conserva", async () => {
    window.localStorage.setItem(BORRADOR, VALOR)
    await cargarPagina()
    expect(window.localStorage.getItem(BORRADOR)).toBe(VALOR)
  })

  it("mismo usuario que vuelve a cargar la pagina: se conservan", async () => {
    await cargarPagina()
    window.localStorage.setItem(BORRADOR, VALOR)
    clerk.loaded = false
    await cargarPagina()
    clerk.loaded = true
    await cargarPagina()
    expect(window.localStorage.getItem(BORRADOR)).toBe(VALOR)
  })

  it("entra otro usuario: se borran", async () => {
    await cargarPagina()
    window.localStorage.setItem(BORRADOR, VALOR)
    window.localStorage.setItem("otra_clave", "x")
    clerk.userId = "user_b"
    await cargarPagina()
    await waitFor(() => expect(window.localStorage.getItem(BORRADOR)).toBeNull())
    expect(window.localStorage.getItem("otra_clave")).toBe("x")
  })

  it("sesion cerrada (Clerk cargado y sin usuario): se borran", async () => {
    await cargarPagina()
    window.localStorage.setItem(BORRADOR, VALOR)
    window.localStorage.setItem("otra_clave", "x")
    clerk.signedIn = false
    await cargarPagina()
    await waitFor(() => expect(window.localStorage.getItem(BORRADOR)).toBeNull())
    expect(window.localStorage.getItem("otra_clave")).toBe("x")
  })
})
