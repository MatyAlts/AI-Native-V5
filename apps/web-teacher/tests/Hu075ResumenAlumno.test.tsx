/**
 * HU-075 (ajustes de la demo con Tomás Herrera, 01/12):
 *   1) El encabezado de «Cómo va este alumno» resume en palabras: TPs y
 *      ejercicios hechos, cuántos en cada caso de la escala y si hubo desánimo
 *      reciente. Sin «tipos de trabajo» ni el aviso de «tendencia calculable».
 *      Con desánimo no dice «Estable» (mismo espíritu que N02).
 *   2) «Cómo le fue en cada unidad» es una barra apilada por unidad con la
 *      escala; sin unidad dice «Sin unidad asignada» y la barra igual.
 *   3) (Reemplazado por HU-113, 08/12/2026.) La lista de alumnos mostraba el
 *      veredicto del último ejercicio; se leía como si fuera del alumno. Ahora
 *      resume todos sus ejercicios cerrados y ya no consulta la cola de
 *      revisión, que solo servía para ese veredicto.
 */
import { cleanup, screen, within } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { StudentLongitudinalView } from "../src/views/StudentLongitudinalView"
import { renderWithRouter, setupFetchMock } from "./_mocks"
import { esperarSoloEndpointsExistentes, urlsPedidas } from "./hu075/_hu075"

const COM = "6db61a0f-9b5a-43d6-badf-2502c3dee866"
const TOMAS = "25ab3cb6-f342-597d-9e22-90a9c65d18ac"

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

function ep(id: string, tp: string, opened: string, over: Record<string, unknown> = {}) {
  return {
    episode_id: id,
    problema_id: tp,
    estado: "closed",
    tarea_codigo: tp.toUpperCase(),
    tarea_titulo: `Trabajo ${tp}`,
    template_id: null,
    unidad_id: null,
    unidad_nombre: null,
    opened_at: opened,
    closed_at: opened,
    events_count: 10,
    appropriation: "apropiacion_superficial",
    subgrupo_key: "colaborador_funcional",
    pasiva_por_sobreuso: false,
    classified_at: opened,
    ejercicio_id: null,
    sin_veredicto: false,
    desanimo: [],
    ...over,
  }
}

const EPISODIOS = [
  ep("e1", "tp1", "2026-11-27T21:05:00Z"),
  ep("e2", "tp1", "2026-11-27T22:05:00Z"),
  ep("e3", "tp2", "2026-11-27T22:55:00Z"),
  ep("e4", "tp2", "2026-12-01T17:00:00Z", {
    sin_veredicto: true,
    desanimo: ["estoy por largar todo la verdad"],
  }),
]

function montarAlumno() {
  setupFetchMock({
    "/cii-evolution-longitudinal": () => ({
      student_pseudonym: TOMAS,
      comision_id: COM,
      n_groups_evaluated: 0,
      n_groups_insufficient: 1,
      n_episodes_total: 4,
      evolution_per_template: [],
      evolution_per_unidad: [
        {
          unidad_id: "sin_unidad",
          unidad_nombre: "Sin unidad",
          n_episodes: 4,
          scores_ordinal: [1, 1, 1, 1],
          slope: 0,
          insufficient_data: false,
        },
      ],
      mean_slope: 0,
      sufficient_data: true,
      labeler_version: "1.3.0",
    }),
    "/alerts": () => ({
      student_pseudonym: TOMAS,
      comision_id: COM,
      labeler_version: "1.3.0",
      student_slope: null,
      cohort_stats: null,
      quartile: null,
      alerts: [],
      n_alerts: 0,
      highest_severity: null,
    }),
    "/episodes": () => ({
      student_pseudonym: TOMAS,
      comision_id: COM,
      n_episodes: 4,
      episodes: EPISODIOS,
    }),
  })
  renderWithRouter(
    <StudentLongitudinalView
      getToken={async () => "t"}
      initialComisionId={COM}
      initialStudentId={TOMAS}
    />,
  )
}

describe("HU-075 · encabezado de «Cómo va este alumno»", () => {
  it("resume en palabras y con desánimo no dice «Estable»", async () => {
    montarAlumno()
    const resumen = await screen.findByRole("region", { name: /Resumen del alumno/ })
    expect(resumen).toHaveTextContent(/4 ejercicios en 2 trabajos prácticos/)
    expect(resumen).toHaveTextContent(/3 Superficial/)
    expect(resumen).toHaveTextContent(/1 Sin poder evaluar/)
    expect(resumen).toHaveTextContent(/desánimo/i)
    expect(document.body.textContent).not.toMatch(/tipos? de trabajo/)
    expect(document.body.textContent).not.toMatch(/tendencia calculable/)
    expect(document.body.textContent).not.toMatch(/Estable/)
    esperarSoloEndpointsExistentes()
  })
})

describe("HU-075 · cómo le fue en cada unidad", () => {
  it("sin unidad dice «Sin unidad asignada» y muestra la barra con la escala", async () => {
    montarAlumno()
    const seccion = await screen.findByRole("region", { name: /en cada unidad/ })
    expect(within(seccion).getByText("Sin unidad asignada")).toBeInTheDocument()
    expect(
      within(seccion).getByRole("img", { name: /Superficial: 3.*Sin poder evaluar: 1/ }),
    ).toBeInTheDocument()
  })
})

describe("HU-075 y HU-113 · la lista de alumnos no muestra el último veredicto", () => {
  it("con el episodio más nuevo en la cola de revisión, resume sin veredicto y sin pedir la cola", async () => {
    setupFetchMock({
      "/progression": () => ({
        comision_id: COM,
        n_students: 1,
        n_students_with_enough_data: 1,
        mejorando: 0,
        estable: 1,
        empeorando: 0,
        insuficiente: 0,
        net_progression_ratio: 0,
        trajectories: [
          {
            student_pseudonym: TOMAS,
            n_episodes: 2,
            first_classification: "apropiacion_superficial",
            last_classification: "apropiacion_superficial",
            max_appropriation_reached: "apropiacion_superficial",
            progression_label: "estable",
            tercile_means: [1, 1, 1],
            // Desordenados a propósito: manda la fecha, no la posición.
            points: [
              { episode_id: "e4", classified_at: "2026-12-01T17:11:45Z", appropriation: "apropiacion_superficial" },
              { episode_id: "e1", classified_at: "2026-11-27T21:14:42Z", appropriation: "apropiacion_superficial" },
            ],
          },
        ],
      }),
      "/review-queue": () => ({
        n: 1,
        items: [
          {
            episode_id: "e4",
            comision_id: COM,
            classification_id: 1,
            appropriation: "apropiacion_superficial",
            needs_review_reason: "juez_v3_inconsistente: x",
            estado_juez: "inconsistente",
          },
        ],
      }),
      "/students/profiles": () => [
        { student_pseudonym: TOMAS, full_name: "Tomás Herrera", email: "t@utn.edu.ar", updated_at: null },
      ],
    })
    renderWithRouter(<StudentLongitudinalView getToken={async () => "t"} initialComisionId={COM} />)
    const lista = await screen.findByRole("list", { name: /alumnos de la comisión/i })
    const tomas = await within(lista).findByRole("link", { name: /Tomás Herrera/ })
    expect(tomas).toHaveTextContent(/2 ejercicios cerrados · usó el tutor en 2 de 2/)
    expect(tomas).not.toHaveTextContent(/Sin poder evaluar|Superficial/)
    expect(urlsPedidas().filter((u) => u.includes("/review-queue"))).toEqual([])
    esperarSoloEndpointsExistentes()
  })
})
