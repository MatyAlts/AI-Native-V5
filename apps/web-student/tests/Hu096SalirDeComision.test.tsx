/**
 * Aceptación HU-096, lado alumno (orquestador, antes de construir; el
 * constructor no la modifica).
 *
 * El alumno puede salir de una comisión desde su campus (`/curso/$comisionId`).
 * Decisión de Juani (07/12/2026): la baja saca al alumno de la comisión pero su
 * trabajo queda guardado; si vuelve con el código, se reactiva.
 *
 * CONTRATO
 * - En `CursoView` hay un botón «Salir de la comisión».
 * - Al tocarlo se abre una confirmación de la plataforma (role="dialog", el
 *   `Modal` de @platform/ui), NUNCA `window.confirm`: nombra la comisión y dice
 *   que el trabajo queda guardado y que puede volver con el código.
 * - Confirmar manda `DELETE /api/v1/comisiones/{comisionId}/inscripcion` (sin
 *   cuerpo ni pseudónimo) y lleva al alumno al inicio («/»).
 * - Cancelar no manda nada.
 *
 * C01  botón + confirmación propia con el nombre de la comisión y los dos avisos.
 * C02  confirmar manda el DELETE de la inscripción propia y vuelve al inicio.
 * N02  cancelar no manda ningún DELETE.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  Outlet,
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
} from "@tanstack/react-router"
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { CursoView } from "../src/views/CursoView"

const COM = "9d161ec7-04e0-4e66-ae4e-38f4a9b64ec1"
const MAT = "d45c653e-6bcf-4215-aba6-cbabb5c2e9c2"

type Llamada = { url: string; method: string; body: unknown }

function datos(): Llamada[] {
  const llamadas: Llamada[] = []
  const responder = (body: unknown, status = 200) =>
    Promise.resolve({
      ok: status < 400,
      status,
      json: () => Promise.resolve(body),
      text: () => Promise.resolve(body == null ? "" : JSON.stringify(body)),
    } as Response)
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string | URL | Request, init?: RequestInit) => {
      const u = typeof url === "string" ? url : url.toString()
      const method = (init?.method ?? "GET").toUpperCase()
      llamadas.push({ url: u, method, body: init?.body })
      if (method === "DELETE") return responder(null, 204)
      if (u.includes("/bienvenida")) return responder({ html: null })
      if (u.includes("/api/v1/materias/mias"))
        return responder({
          data: [
            {
              materia_id: MAT,
              codigo: "PRETUPAD_2027",
              nombre: "Pre TUPaD",
              comision_id: COM,
              comision_codigo: "CGM45A",
              comision_nombre: "Pre TUPaD · Test",
              horario_resumen: null,
              periodo_id: "p1",
              periodo_codigo: "2027-1",
              inscripcion_id: "i1",
              fecha_inscripcion: "2026-11-30",
            },
          ],
        })
      return responder({ data: [], meta: { cursor_next: null } })
    }),
  )
  return llamadas
}

function montar() {
  const root = createRootRoute({ component: () => <Outlet /> })
  const inicio = createRoute({
    getParentRoute: () => root,
    path: "/",
    component: () => <p>INICIO DEL ALUMNO</p>,
  })
  const curso = createRoute({
    getParentRoute: () => root,
    path: "/curso",
    component: () => <CursoView comisionId={COM} getToken={async () => "t"} hoy="2027-03-10" />,
  })
  const router = createRouter({
    routeTree: root.addChildren([inicio, curso]),
    history: createMemoryHistory({ initialEntries: ["/curso"] }),
  })
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <RouterProvider router={router as never} />
    </QueryClientProvider>,
  )
}

const deletes = (ll: Llamada[]) => ll.filter((l) => l.method === "DELETE")

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe("HU-096: el alumno puede salir de una comisión", () => {
  it("C01: el botón abre una confirmación propia que nombra la comisión y avisa", async () => {
    datos()
    const confirmNativo = vi.spyOn(window, "confirm").mockReturnValue(true)
    montar()
    fireEvent.click(await screen.findByRole("button", { name: /salir de la comisi[oó]n/i }))

    const dialogo = await screen.findByRole("dialog")
    expect(confirmNativo).not.toHaveBeenCalled()
    const texto = dialogo.textContent ?? ""
    expect(texto).toContain("Pre TUPaD · Test")
    expect(texto).toMatch(/trabajo/i)
    expect(texto).toMatch(/guardad/i)
    expect(texto).toMatch(/c[oó]digo/i)
  })

  it("C02: confirmar manda el DELETE de la inscripción propia y vuelve al inicio", async () => {
    const llamadas = datos()
    montar()
    fireEvent.click(await screen.findByRole("button", { name: /salir de la comisi[oó]n/i }))
    const dialogo = await screen.findByRole("dialog")
    fireEvent.click(within(dialogo).getByRole("button", { name: /^salir/i }))

    await waitFor(() => expect(deletes(llamadas)).toHaveLength(1))
    const d = deletes(llamadas)[0]!
    expect(d.url).toMatch(new RegExp(`/api/v1/comisiones/${COM}/inscripcion$`))
    expect(d.body == null || d.body === "").toBe(true)
    expect(await screen.findByText("INICIO DEL ALUMNO")).toBeTruthy()
  })

  it("N02: cancelar no manda nada y el alumno sigue en el campus", async () => {
    const llamadas = datos()
    montar()
    fireEvent.click(await screen.findByRole("button", { name: /salir de la comisi[oó]n/i }))
    const dialogo = await screen.findByRole("dialog")
    fireEvent.click(within(dialogo).getByRole("button", { name: /cancelar/i }))

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull())
    expect(deletes(llamadas)).toHaveLength(0)
    expect(screen.queryByText("INICIO DEL ALUMNO")).toBeNull()
  })
})
