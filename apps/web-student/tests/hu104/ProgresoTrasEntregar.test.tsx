/**
 * Aceptación HU-104 · Después de entregar, el progreso no se contradice.
 *
 * Piloto 08/12/2026: «El curso sigue en "0 de 2 unidades" aunque la Unidad 1
 * figura "Entregada · falta corrección". "Mi progreso" cuenta "3 intentos" y
 * lista 10 episodios, todos con el mismo nombre y sin decir de qué ejercicio
 * son.»
 *
 * Que la unidad cuente como completa recién con nota es una decisión vigente
 * (07/12, `estadoUnidad`): no se cambia la regla, se cambia cómo se dice.
 *
 * C01  Con la Unidad 1 entregada sin corregir, «Tu avance» dice que hay 0 de 2
 *      unidades CORREGIDAS y además que 1 está entregada esperando corrección.
 * C02  En «Tus episodios» («Tus ejercicios» desde HU-112), cada episodio de un TP con ejercicios dice de qué
 *      ejercicio es (su título del banco), así dos episodios del mismo TP se
 *      distinguen.
 * C03  En la trayectoria, el conteo de un grupo no habla de «intentos» (eran
 *      ejercicios distintos, no reintentos). Desde HU-112 C02 (08/12/2026)
 *      tampoco de «episodios»: dice «3 ejercicios».
 * N01  Sin nada entregado, «Tu avance» no menciona entregadas.
 * N02  Un episodio sin ejercicio (TP de un solo bloque) se sigue nombrando por
 *      su TP, y si el pedido de ejercicios falla la lista igual se muestra.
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
import { cleanup, render, screen, waitFor, within } from "@testing-library/react"
import type { ReactNode } from "react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { MiProgresoPage } from "../../src/pages/MiProgresoPage"
import { CursoView } from "../../src/views/CursoView"
import { setupFetchMock } from "../_mocks"

const COM = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
const MAT = "99999999-9999-9999-9999-999999999999"
const U1 = "11111111-1111-1111-1111-111111111111"
const U2 = "22222222-2222-2222-2222-222222222222"
const TP1 = "t1aaaaaa-0000-0000-0000-000000000001"
const TP2 = "t2aaaaaa-0000-0000-0000-000000000002"
const TP_MONO = "t3aaaaaa-0000-0000-0000-000000000003"
const HOY = "2027-03-10"

const MATERIAS = {
  data: [
    {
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
    },
  ],
}

const unidad = (id: string, nombre: string, orden: number) => ({
  id,
  comision_id: COM,
  nombre,
  descripcion: null,
  orden,
  introduccion_html: null,
  fecha_apertura: null,
  declaraciones: [],
})

const tp = (id: string, titulo: string, unidad_id: string) => ({
  id,
  comision_id: COM,
  codigo: id.slice(0, 4),
  titulo,
  enunciado: "x",
  fecha_inicio: null,
  fecha_fin: null,
  estado: "published",
  unidad_id,
})

function montar(node: ReactNode) {
  const root = createRootRoute({ component: () => <Outlet /> })
  const index = createRoute({ getParentRoute: () => root, path: "/", component: () => <>{node}</> })
  const router = createRouter({
    routeTree: root.addChildren([index]),
    history: createMemoryHistory({ initialEntries: ["/"] }),
  })
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <RouterProvider router={router as never} />
    </QueryClientProvider>,
  )
}

function curso(entregas: unknown[]) {
  setupFetchMock({
    [`/api/v1/comisiones/${COM}/bienvenida`]: () => ({ html: null }),
    "/api/v1/materias/mias": () => MATERIAS,
    "/api/v1/unidades": () => ({
      data: [unidad(U1, "Unidad 1 · Secuenciales", 0), unidad(U2, "Unidad 2 · Condicionales", 1)],
      meta: { cursor_next: null },
    }),
    "/api/v1/tareas-practicas": () => ({
      data: [tp(TP1, "TP 1 · Secuenciales", U1), tp(TP2, "TP 2 · Condicionales", U2)],
      meta: { cursor_next: null },
    }),
    "/api/v1/entregas": () => ({ data: entregas, meta: { cursor_next: null } }),
  })
  montar(<CursoView comisionId={COM} getToken={async () => "t"} hoy={HOY} />)
}

const ENTREGA_TP1 = {
  id: "e1",
  tarea_practica_id: TP1,
  student_pseudonym: "yo",
  comision_id: COM,
  estado: "submitted",
  ejercicio_estados: [],
  submitted_at: "2027-03-09T10:00:00Z",
  created_at: "2027-03-09T09:00:00Z",
  updated_at: "2027-03-09T10:00:00Z",
}

async function avance(): Promise<string> {
  const rotulo = await screen.findByText("Tu avance")
  return (rotulo.closest("div")?.parentElement?.textContent ?? "").replace(/\s+/g, " ")
}

const episodio = (id: string, tarea: string, titulo: string, ejercicio_id: string | null) => ({
  episode_id: id,
  problema_id: tarea,
  estado: "closed",
  tarea_codigo: null,
  tarea_titulo: titulo,
  template_id: null,
  opened_at: "2027-03-09T10:00:00Z",
  closed_at: "2027-03-09T10:30:00Z",
  events_count: 12,
  appropriation: "apropiacion_reflexiva",
  classified_at: "2027-03-09T10:31:00Z",
  ejercicio_id,
  sin_veredicto: false,
})

const EJS_TP1 = [
  { orden: 1, ejercicio: { id: "ej-rect", titulo: "Rectángulo" } },
  { orden: 2, ejercicio: { id: "ej-celsius", titulo: "Celsius a Fahrenheit" } },
].map((x) => ({
  id: `tpe-${x.orden}`,
  tarea_practica_id: TP1,
  ejercicio_id: x.ejercicio.id,
  orden: x.orden,
  peso_en_tp: "1.00",
  ejercicio: {
    ...x.ejercicio,
    enunciado: "x",
    language: "pseint",
    inicial_codigo: null,
    test_cases: [],
  },
}))

function progreso(opciones: { ejerciciosFallan?: boolean } = {}) {
  setupFetchMock({
    "/api/v1/materias/mias": () => MATERIAS,
    "/api/v1/analytics/student/me/episodes": () => ({
      student_pseudonym: "yo",
      comision_id: COM,
      n_episodes: 3,
      episodes: [
        episodio("ep-1", TP1, "TP 1 · Secuenciales", "ej-rect"),
        episodio("ep-2", TP1, "TP 1 · Secuenciales", "ej-celsius"),
        episodio("ep-3", TP_MONO, "TP de práctica", null),
      ],
    }),
    "/api/v1/analytics/student/me/cii-evolution-longitudinal": () => ({
      student_pseudonym: "yo",
      comision_id: COM,
      n_groups_evaluated: 1,
      n_groups_insufficient: 0,
      n_episodes_total: 3,
      evolution_per_template: [],
      evolution_per_unidad: [
        {
          unidad_id: U1,
          unidad_nombre: "Unidad 1 · Secuenciales",
          n_episodes: 3,
          scores_ordinal: [1, 2, 2],
          slope: 0.5,
          insufficient_data: false,
        },
      ],
      mean_slope: 0.5,
      sufficient_data: true,
      labeler_version: "1.2.0",
    }),
    "/api/v1/analytics/student/me/alerts": () => ({ alerts: [] }),
    [`/api/v1/tareas-practicas/${TP1}/ejercicios`]: opciones.ejerciciosFallan
      ? { ok: false, status: 500, body: () => ({ detail: "caído" }) }
      : () => EJS_TP1,
  })
  montar(<MiProgresoPage comisionIdInicial={COM} />)
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe("HU-104 · el curso no se contradice después de entregar", () => {
  it("C01: 0 de 2 unidades corregidas, y 1 entregada esperando corrección", async () => {
    curso([ENTREGA_TP1])
    await screen.findByText(/Entregada · falta corrección/)
    const texto = await avance()
    expect(texto).toMatch(/0 de 2 unidades corregidas/)
    expect(texto).toMatch(/1 entregada/)
  })

  it("N01: sin nada entregado no habla de entregadas", async () => {
    curso([])
    const texto = await avance()
    expect(texto).toMatch(/0 de 2 unidades corregidas/)
    expect(texto).not.toMatch(/entregada/i)
  })
})

describe("HU-104 · Mi progreso nombra cada episodio por su ejercicio", () => {
  it("C02: dos episodios del mismo TP se distinguen por el ejercicio", async () => {
    progreso()
    const lista = await screen.findByTestId("mi-progreso-episodios-list")
    await waitFor(() => expect(within(lista).getByText(/Rectángulo/)).toBeTruthy())
    expect(within(lista).getByText(/Celsius a Fahrenheit/)).toBeTruthy()
  })

  it("C03: la trayectoria cuenta ejercicios, no intentos", async () => {
    progreso()
    await screen.findByText(/Unidad 1 · Secuenciales/)
    expect(screen.queryByText(/\bintentos?\b/)).toBeNull()
    expect(screen.getByText(/3 ejercicios/)).toBeTruthy()
  })

  it("N02: el episodio sin ejercicio se nombra por su TP, y una falla de ejercicios no rompe la lista", async () => {
    progreso({ ejerciciosFallan: true })
    const lista = await screen.findByTestId("mi-progreso-episodios-list")
    expect(within(lista).getAllByTestId("mi-progreso-episodio")).toHaveLength(3)
    expect(within(lista).getByText(/TP de práctica/)).toBeTruthy()
  })
})
