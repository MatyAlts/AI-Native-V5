/**
 * HU-115: al cambiar de comisión en el encabezado sin salir de Exportar, la
 * vista tiene que tomar la nueva. Si no, el docente baja (y sube a Moodle) las
 * notas de la comisión anterior.
 */
import { RouterProvider, createMemoryHistory, createRouter } from "@tanstack/react-router"
import { act, render, screen } from "@testing-library/react"
import { expect, test, vi } from "vitest"
import { Route as ExportRoute } from "../../src/routes/export"

vi.mock("../../src/views/ExportView", async () => {
  const { useState } = await import("react")
  return {
    // Como la vista real: la comisión inicial se lee una sola vez, al montar.
    ExportView: ({ comisionIdDefault = "" }: { comisionIdDefault?: string }) => {
      const [id] = useState(comisionIdDefault)
      return <p data-testid="comision">{id}</p>
    },
  }
})

const A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
const B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"

test("al cambiar la comisión de la URL, Exportar toma la nueva", async () => {
  const { createRootRouteWithContext } = await import("@tanstack/react-router")
  const raiz = createRootRouteWithContext<{ getToken: () => Promise<string | null> }>()()
  const ruta = ExportRoute.update({
    id: "/export",
    path: "/export",
    getParentRoute: () => raiz,
  } as never)
  const router = createRouter({
    routeTree: raiz.addChildren([ruta as never]),
    context: { getToken: async () => "t" },
    history: createMemoryHistory({ initialEntries: [`/export?comisionId=${A}`] }),
  })
  render(<RouterProvider router={router as never} />)
  expect((await screen.findByTestId("comision")).textContent).toBe(A)
  await act(async () => {
    await router.navigate({ to: "/export", search: { comisionId: B } } as never)
  })
  expect(screen.getByTestId("comision").textContent).toBe(B)
})
