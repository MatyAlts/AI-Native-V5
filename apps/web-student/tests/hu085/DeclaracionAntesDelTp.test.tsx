import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
/**
 * Aceptación HU-085, lado alumno (orquestador, antes de construir; el
 * constructor no la modifica). El lado servidor está en
 * `apps/academic-service/tests/unit/test_hu085_declaracion_unidad.py`.
 *
 * Reunión docente del 03/12/2026 (pedido de Neyén, decisiones de Juani): lo
 * único obligatorio antes del TP es la declaración «¿Estás listo para el TP?»
 * que escribe el docente en la unidad. La muestra la PLATAFORMA al pie de la
 * pestaña «Introducción» (fuera del recuadro aislado). Marcarlas todas habilita
 * los TP de la unidad. Quien ya empezó un TP no se traba.
 *
 * DISEÑO PEDIDO
 * -------------
 * - La unidad trae `declaraciones: string[] | null`.
 * - `src/lib/api.ts`: `getDeclaracionUnidad(unidadId, getToken)` ->
 *   `GET /api/v1/unidades/{id}/declaracion` (`{declarada, declarada_at}`) y
 *   `declararUnidad(unidadId, marcadas, getToken)` ->
 *   `POST /api/v1/unidades/{id}/declaracion` con `{marcadas}`.
 * - `src/lib/declaracionUnidad.ts`: `tpHabilitado({ declaraciones, declarada,
 *   tieneEntrega }) => boolean`: sin declaraciones, declarada o con entrega
 *   propia del TP (ya lo empezó) => true; si no, false.
 * - `UnidadView`, pestaña Introducción: si la unidad tiene declaraciones, debajo
 *   de la introducción aparece «¿Estás listo para el TP?» con una casilla por
 *   declaración y un botón «Confirmar», deshabilitado hasta marcarlas todas.
 *   Confirmar manda el POST y muestra «¡Listo!» (ya podés ir a los TP). Si ya
 *   estaba declarada, lo dice y no pide nada.
 * - `UnidadView`, pestaña Trabajos prácticos: un TP no habilitado NO es link y
 *   dice que antes hay que completar «¿Estás listo para el TP?» en la
 *   Introducción. Uno habilitado se ve como hoy (link al flujo del TP).
 *
 * C06  Con declaraciones, la Introducción muestra la lista y Confirmar está
 *      deshabilitado hasta marcarlas todas; al confirmar manda las marcadas.
 * C07  Sin declarar, el TP sin entrega no es link y dice qué falta.
 * C08  Declarada, el TP es link como siempre.
 * C09  `tpHabilitado` cubre los tres casos que habilitan.
 * N04  Quien ya empezó el TP (tiene entrega) entra aunque no haya declarado.
 * N05  Unidad sin declaraciones: no aparece la lista y los TP son links.
 */
import {
  Outlet,
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
} from "@tanstack/react-router"
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import type { ReactNode } from "react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { UnidadView } from "../../src/views/UnidadView"

const COM = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
const MAT = "99999999-9999-9999-9999-999999999999"
const U = "22222222-2222-2222-2222-222222222222"
const HOY = "2027-03-10"
const D0 = "Sé declarar variables con Definir"
const D1 = "Sé usar Si-Entonces-SiNo"
const DECL = [D0, D1]

const curso = {
  materia_id: MAT,
  codigo: "PROG1",
  nombre: "Programación 1",
  comision_id: COM,
  comision_codigo: "C1",
  comision_nombre: "Comision 1",
  horario_resumen: null,
  periodo_id: "p1",
  periodo_codigo: "2027-1",
  inscripcion_id: "i1",
  fecha_inscripcion: "2027-03-01",
}

const tp = (id: string, titulo: string) => ({
  id,
  comision_id: COM,
  codigo: id.slice(0, 4),
  titulo,
  enunciado: "x",
  fecha_inicio: null,
  fecha_fin: null,
  estado: "published",
  unidad_id: U,
})

const TP_NUEVO = tp("t1aaaaaa", "TP 3 · Condicionales")
const TP_EMPEZADO = tp("t2aaaaaa", "TP 3b · Mayor de tres")

interface Escenario {
  declaraciones: string[] | null
  declarada: boolean
  entregas?: unknown[]
}

function montar(esc: Escenario, pestana: "introduccion" | "tps") {
  const posts: unknown[] = []
  let declarada = esc.declarada
  const json = (data: unknown) =>
    ({
      ok: true,
      status: 200,
      json: async () => data,
      text: async () => JSON.stringify(data),
    }) as Response
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString()
      const metodo = (init?.method ?? "GET").toUpperCase()
      if (url.includes(`/api/v1/unidades/${U}/declaracion`)) {
        if (metodo === "POST") {
          posts.push(JSON.parse(String(init?.body ?? "{}")))
          declarada = true
        }
        return json({ declarada, declarada_at: declarada ? "2027-03-10T12:00:00Z" : null })
      }
      if (url.includes("/bienvenida")) return json({ html: "" })
      if (url.includes("/api/v1/materias/mias")) return json({ data: [curso] })
      if (url.includes("/api/v1/unidades"))
        return json({
          data: [
            {
              id: U,
              comision_id: COM,
              nombre: "Unidad 3 · Condicionales",
              descripcion: "x",
              orden: 2,
              introduccion_html: "<h2>Condicionales</h2>",
              fecha_apertura: null,
              declaraciones: esc.declaraciones,
            },
          ],
          meta: { cursor_next: null },
        })
      if (url.includes("/api/v1/tareas-practicas"))
        return json({ data: [TP_NUEVO, TP_EMPEZADO], meta: { cursor_next: null } })
      if (url.includes("/api/v1/entregas"))
        return json({ data: esc.entregas ?? [], meta: { cursor_next: null } })
      return json({ data: [], meta: { cursor_next: null } })
    }),
  )
  const root = createRootRoute({ component: () => <Outlet /> })
  const index = createRoute({
    getParentRoute: () => root,
    path: "/",
    component: () => (
      <UnidadView
        comisionId={COM}
        unidadId={U}
        pestana={pestana}
        getToken={async () => "t"}
        hoy={HOY}
      />
    ),
  })
  const router = createRouter({
    routeTree: root.addChildren([index]),
    history: createMemoryHistory({ initialEntries: ["/"] }),
  })
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    (
      <QueryClientProvider client={qc}>
        <RouterProvider router={router as never} />
      </QueryClientProvider>
    ) as ReactNode,
  )
  return posts
}

const entregaDe = (tarea: string) => ({
  id: `e-${tarea}`,
  tarea_practica_id: tarea,
  comision_id: COM,
  estado: "draft",
  ejercicio_estados: [{ ejercicio_id: "e1", completado: true }],
  nota_final: null,
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe("HU-085 · la declaración «¿Estás listo para el TP?» habilita los TP", () => {
  it("C06 · la Introducción muestra la lista y confirma cuando están todas", async () => {
    const posts = montar({ declaraciones: DECL, declarada: false }, "introduccion")
    expect(await screen.findByText(/¿Estás listo para el TP\?/)).toBeTruthy()
    const casillas = screen.getAllByRole("checkbox")
    expect(casillas).toHaveLength(2)
    const confirmar = screen.getByRole("button", { name: /Confirmar/ }) as HTMLButtonElement
    expect(confirmar.disabled).toBe(true)
    fireEvent.click(screen.getByRole("checkbox", { name: D0 }))
    expect(confirmar.disabled).toBe(true)
    fireEvent.click(screen.getByRole("checkbox", { name: D1 }))
    expect(confirmar.disabled).toBe(false)
    fireEvent.click(confirmar)
    await waitFor(() => expect(posts).toHaveLength(1))
    expect((posts[0] as { marcadas: string[] }).marcadas.sort()).toEqual([...DECL].sort())
    expect(await screen.findByText(/¡Listo!/)).toBeTruthy()
  })

  it("C07 · sin declarar, el TP sin entrega no es link y dice qué falta", async () => {
    montar({ declaraciones: DECL, declarada: false }, "tps")
    expect(await screen.findByText(/TP 3 · Condicionales/)).toBeTruthy()
    await waitFor(() =>
      expect(screen.queryByRole("link", { name: /TP 3 · Condicionales/ })).toBeNull(),
    )
    expect(screen.getAllByText(/¿Estás listo para el TP\?/).length).toBeGreaterThan(0)
  })

  it("C08 · declarada, el TP es link como siempre", async () => {
    montar({ declaraciones: DECL, declarada: true }, "tps")
    const link = await screen.findByRole("link", { name: /TP 3 · Condicionales/ })
    expect(link.getAttribute("href")).toBe(`/materia/${MAT}?tareaId=t1aaaaaa`)
  })

  it("C09 · tpHabilitado", async () => {
    const ruta = "../../src/lib/declaracionUnidad"
    const m = (await import(/* @vite-ignore */ ruta).catch((e: unknown) => ({
      __falta: String(e),
    }))) as Record<string, unknown>
    expect(m.__falta, "falta src/lib/declaracionUnidad.ts").toBeUndefined()
    const f = m.tpHabilitado as (a: {
      declaraciones: string[] | null
      declarada: boolean
      tieneEntrega: boolean
    }) => boolean
    expect(typeof f).toBe("function")
    expect(f({ declaraciones: null, declarada: false, tieneEntrega: false })).toBe(true)
    expect(f({ declaraciones: [], declarada: false, tieneEntrega: false })).toBe(true)
    expect(f({ declaraciones: DECL, declarada: true, tieneEntrega: false })).toBe(true)
    expect(f({ declaraciones: DECL, declarada: false, tieneEntrega: true })).toBe(true)
    expect(f({ declaraciones: DECL, declarada: false, tieneEntrega: false })).toBe(false)
  })

  it("N04 · quien ya empezó el TP entra aunque no haya declarado", async () => {
    montar({ declaraciones: DECL, declarada: false, entregas: [entregaDe("t2aaaaaa")] }, "tps")
    const empezado = await screen.findByRole("link", { name: /TP 3b · Mayor de tres/ })
    expect(empezado.getAttribute("href")).toBe(`/materia/${MAT}?tareaId=t2aaaaaa`)
    expect(screen.queryByRole("link", { name: /TP 3 · Condicionales/ })).toBeNull()
  })

  it("N05 · unidad sin declaraciones: sin lista y TP como siempre", async () => {
    montar({ declaraciones: null, declarada: false }, "tps")
    expect(await screen.findByRole("link", { name: /TP 3 · Condicionales/ })).toBeTruthy()
    cleanup()
    vi.unstubAllGlobals()
    montar({ declaraciones: null, declarada: false }, "introduccion")
    await waitFor(() =>
      expect(document.querySelector('iframe[title="Introducción de la unidad"]')).not.toBeNull(),
    )
    expect(screen.queryByText(/¿Estás listo para el TP\?/)).toBeNull()
    expect(screen.queryAllByRole("checkbox")).toHaveLength(0)
  })
})
