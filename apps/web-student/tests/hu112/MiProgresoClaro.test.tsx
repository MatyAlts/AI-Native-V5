/**
 * Aceptación HU-112 · Mi progreso dice lo que el alumno busca.
 *
 * Cohorte de prueba HU-111 (08/12/2026): 14 de 15 alumnos marcaron Mi progreso
 * como la pantalla menos clara (2,1 sobre 5). Cuenta «episodios» que no
 * coinciden con los ejercicios, dice «Lo hizo el tutor» donde el tutor se negó
 * a dar código, muestra «En descenso» a quien hizo todo bien, «Poca reflexión»
 * casi no se lee (naranja sobre crema, 1,91 a 1), repite el nombre del TP y no
 * dice lo único que el alumno busca: cuántos hizo y si entregó.
 *
 * C01  Arriba hay una sección «Tus trabajos prácticos» con una fila por cada TP
 *      con entrega: el nombre, «N de M ejercicios hechos» y el estado en
 *      palabras: «Sin entregar» (borrador), «Entregado · falta la nota»,
 *      «Nota 9,5» (calificado) o «Devuelto para corregir».
 * C02  Ningún texto visible de la página dice «episodio» ni «episodios»; la
 *      lista de abajo se llama «Tus ejercicios».
 * C03  Un ejercicio con delegación dice «Le pediste la solución al tutor»,
 *      nunca «Lo hizo el tutor» ni «el tutor hizo»; la lista de TPs usa el
 *      mismo texto (`appropriationLabel`).
 * C04  La página no muestra la tendencia («En ascenso», «Estable», «En
 *      descenso»).
 * C05  El rótulo de cada ejercicio va con el color de la tinta; el color de la
 *      categoría queda sólo en el punto.
 * C06  El nombre del TP no se repite: con código «TP1» y título «TP 1 ·
 *      Secuenciales» se lee «TP 1 · Secuenciales» una sola vez.
 * C07  Al entregar, la lista de ejercicios habla del TP en masculino: «TP
 *      entregado», «para corregirlo».
 * N01  Un TP de un solo bloque (sin ejercicios en la entrega) no dice «0 de 0».
 * N02  Si fallan las entregas, la lista de ejercicios se muestra igual.
 * N03  La pasiva por sobreuso sigue diciendo «Muchas consultas».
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
import { readFileSync } from "node:fs"
import { resolve } from "node:path"
import type { ReactNode } from "react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { appropriationLabel } from "../../src/components/TareaSelector"
import { MiProgresoPage } from "../../src/pages/MiProgresoPage"
import { setupFetchMock } from "../_mocks"

const COM = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
const MAT = "99999999-9999-9999-9999-999999999999"
const U1 = "11111111-1111-1111-1111-111111111111"
const TP1 = "t1aaaaaa-0000-0000-0000-000000000001"
const TP2 = "t2aaaaaa-0000-0000-0000-000000000002"
const TP3 = "t3aaaaaa-0000-0000-0000-000000000003"
const TP4 = "t4aaaaaa-0000-0000-0000-000000000004"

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

let n = 0
const episodio = (appropriation: string | null, extra: Record<string, unknown> = {}) => {
  n += 1
  return {
    episode_id: `ep-${n}`,
    problema_id: TP1,
    estado: "closed",
    tarea_codigo: "TP1",
    tarea_titulo: "TP 1 · Secuenciales",
    template_id: null,
    opened_at: "2027-03-09T10:00:00Z",
    closed_at: `2027-03-09T10:${String(n).padStart(2, "0")}:00Z`,
    events_count: 12,
    appropriation,
    pasiva_por_sobreuso: false,
    classified_at: "2027-03-09T10:31:00Z",
    ejercicio_id: null,
    ...extra,
  }
}

const estados = (hechos: number, total: number) =>
  Array.from({ length: total }, (_, i) => ({
    ejercicio_id: `ej-${i + 1}`,
    orden: i + 1,
    completado: i < hechos,
    episode_id: null,
    completado_at: null,
  }))

const entrega = (
  tp: string,
  titulo: string,
  estado: string,
  ejercicio_estados: unknown[],
  nota_final: number | null = null,
) => ({
  id: `e-${tp}`,
  tenant_id: "t",
  tarea_practica_id: tp,
  comision_id: COM,
  student_pseudonym: "yo",
  estado,
  ejercicio_estados,
  submitted_at: estado === "draft" ? null : "2027-03-09T11:00:00Z",
  created_at: "2027-03-09T09:00:00Z",
  updated_at: "2027-03-09T11:00:00Z",
  tarea_codigo: tp.slice(0, 3),
  tarea_titulo: titulo,
  nota_final,
})

const ENTREGAS = [
  entrega(TP1, "TP 1 · Secuenciales", "graded", estados(10, 10), 9.5),
  entrega(TP2, "TP 2 · Condicionales", "draft", estados(8, 10)),
  entrega(TP3, "TP 3 · Repetitivas", "submitted", estados(6, 6)),
  entrega(TP4, "TP de práctica", "returned", []),
]

const EPISODIOS = [
  episodio("apropiacion_reflexiva"),
  episodio("apropiacion_superficial"),
  episodio("delegacion_pasiva"),
  episodio("delegacion_pasiva", { pasiva_por_sobreuso: true }),
  episodio("autonomo"),
]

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

function progreso(opciones: { entregasFallan?: boolean } = {}) {
  setupFetchMock({
    "/api/v1/materias/mias": () => MATERIAS,
    "/api/v1/analytics/student/me/episodes": () => ({
      student_pseudonym: "yo",
      comision_id: COM,
      n_episodes: EPISODIOS.length,
      episodes: EPISODIOS,
    }),
    "/api/v1/analytics/student/me/cii-evolution-longitudinal": () => ({
      student_pseudonym: "yo",
      comision_id: COM,
      n_groups_evaluated: 1,
      n_groups_insufficient: 0,
      n_episodes_total: 5,
      evolution_per_template: [],
      evolution_per_unidad: [
        {
          unidad_id: U1,
          unidad_nombre: "Unidad 1 · Secuenciales",
          n_episodes: 5,
          scores_ordinal: [2, 1, 0],
          slope: -0.5,
          insufficient_data: false,
        },
      ],
      mean_slope: -0.5,
      sufficient_data: true,
      labeler_version: "1.3.0",
    }),
    "/api/v1/analytics/student/me/alerts": () => ({ alerts: [] }),
    "/api/v1/entregas": opciones.entregasFallan
      ? { ok: false, status: 500, body: () => ({ detail: "caído" }) }
      : () => ({ data: ENTREGAS, meta: { cursor_next: null } }),
  })
  montar(<MiProgresoPage comisionIdInicial={COM} />)
}

/** Texto visible de la página, sin atributos (aria-label, title). */
function textoVisible(): string {
  return (document.body.textContent ?? "").replace(/\s+/g, " ")
}

async function listaDeEjercicios(): Promise<HTMLElement> {
  const lista = await screen.findByTestId("mi-progreso-episodios-list")
  await waitFor(() => expect(within(lista).getAllByTestId("mi-progreso-episodio")).toHaveLength(5))
  return lista
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe("HU-112 · Mi progreso dice cuántos hizo y si entregó", () => {
  it("C01: una fila por TP con ejercicios hechos y el estado en palabras", async () => {
    progreso()
    const seccion = await screen.findByRole("region", { name: /Tus trabajos prácticos/i })
    const filas = await within(seccion).findAllByRole("listitem")
    const texto = (titulo: RegExp) =>
      (filas.find((f) => titulo.test(f.textContent ?? ""))?.textContent ?? "").replace(/\s+/g, " ")
    expect(texto(/TP 1 · Secuenciales/)).toMatch(/10 de 10 ejercicios hechos/)
    expect(texto(/TP 1 · Secuenciales/)).toMatch(/Nota 9,5/)
    expect(texto(/TP 2 · Condicionales/)).toMatch(/8 de 10 ejercicios hechos/)
    expect(texto(/TP 2 · Condicionales/)).toMatch(/Sin entregar/)
    expect(texto(/TP 3 · Repetitivas/)).toMatch(/6 de 6 ejercicios hechos/)
    expect(texto(/TP 3 · Repetitivas/)).toMatch(/Entregado · falta la nota/)
    expect(texto(/TP de práctica/)).toMatch(/Devuelto para corregir/)
  })

  it("N01: el TP de un solo bloque no dice «0 de 0»", async () => {
    progreso()
    const seccion = await screen.findByRole("region", { name: /Tus trabajos prácticos/i })
    await within(seccion).findByText(/TP de práctica/)
    expect(seccion.textContent ?? "").not.toMatch(/0 de 0/)
  })

  it("C02: no habla de episodios y la lista se llama «Tus ejercicios»", async () => {
    progreso()
    await listaDeEjercicios()
    await screen.findByText(/Unidad 1 · Secuenciales/)
    expect(screen.getByRole("heading", { name: /Tus ejercicios/ })).toBeInTheDocument()
    expect(textoVisible()).not.toMatch(/episodios?\b/i)
  })

  it("C03: la delegación no dice que el tutor hizo el ejercicio", async () => {
    progreso()
    const lista = await listaDeEjercicios()
    expect(within(lista).getAllByText(/Le pediste la solución al tutor/).length).toBe(1)
    expect(textoVisible()).not.toMatch(/lo hizo el tutor|el tutor hizo/i)
    expect(appropriationLabel("delegacion_pasiva")).toMatch(/le pediste la solución al tutor/i)
    expect(appropriationLabel("delegacion_pasiva")).not.toMatch(/tutor hizo/i)
  })

  it("N03: la pasiva por sobreuso sigue diciendo «Muchas consultas»", async () => {
    progreso()
    const lista = await listaDeEjercicios()
    expect(within(lista).getByText(/Muchas consultas/)).toBeInTheDocument()
    expect(appropriationLabel("delegacion_pasiva", true)).toMatch(/muchas consultas/i)
  })

  it("C04: no muestra la tendencia", async () => {
    progreso()
    await listaDeEjercicios()
    await screen.findByText(/Unidad 1 · Secuenciales/)
    expect(textoVisible()).not.toMatch(/En ascenso|En descenso|\bEstable\b/)
    expect(screen.queryByTestId("mi-progreso-tendencia")).toBeNull()
  })

  it("C05: el rótulo va con el color de la tinta, no con el de la categoría", async () => {
    progreso()
    const lista = await listaDeEjercicios()
    const rotulo = within(lista).getByText(/Resolviste, con poca reflexión|Poca reflexión/)
    expect(rotulo.style.color).not.toMatch(/appropriation/)
    const chip = rotulo.closest("span") as HTMLElement
    expect(chip.style.color).not.toMatch(/appropriation/)
  })

  it("C06: el nombre del TP no se repite", async () => {
    progreso()
    const lista = await listaDeEjercicios()
    const fila = within(lista).getAllByTestId("mi-progreso-episodio")[0] as HTMLElement
    const texto = fila.textContent ?? ""
    expect(texto).toMatch(/TP 1 · Secuenciales/)
    expect(texto).not.toMatch(/TP1 · TP 1/)
    expect(texto.match(/TP ?1\b/g) ?? []).toHaveLength(1)
  })

  it("N02: si fallan las entregas, la lista de ejercicios se muestra igual", async () => {
    progreso({ entregasFallan: true })
    await listaDeEjercicios()
  })
})

describe("HU-112 · el TP va en masculino al entregar", () => {
  it("C07: «TP entregado» y «para corregirlo»", () => {
    const src = readFileSync(
      resolve(__dirname, "../../src/components/ExerciseListView.tsx"),
      "utf-8",
    )
    expect(src).not.toMatch(/TP entregada/)
    expect(src).not.toMatch(/corregirla/)
    expect(src).toMatch(/TP entregado/)
    expect(src).toMatch(/corregirlo/)
  })
})
