/**
 * Aceptación HU-072 · el docente ve el desánimo del alumno (orquestador, antes
 * de construir; el constructor no la modifica). Ver el docstring de
 * `packages/platform-ops/tests/test_hu072_desanimo.py` (hallazgo A3 del panel
 * docente, corrida 02).
 *
 * C04  En el detalle del alumno, modo docente, un episodio con `desanimo` no
 *      vacío muestra «Desánimo» y la primera cita, tal cual la escribió.
 *      Sin `desanimo`, no aparece nada de eso.
 * C05  En la pantalla del episodio hay un bloque «Señales de desánimo»
 *      (`data-testid="senales-desanimo"`) con las citas, FUERA del bloque del
 *      veredicto (`veredicto-principal`): es una señal para acompañar, no
 *      cambia el veredicto. Sin citas, el bloque no aparece.
 */
import { screen, waitFor, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest"
import { EpisodeNLevelView } from "../src/views/EpisodeNLevelView"
import { StudentLongitudinalView } from "../src/views/StudentLongitudinalView"
import { renderWithRouter, setupFetchMock } from "./_mocks"

const fakeGetToken = async () => "test-token"
const COMISION = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
const STUDENT = "11111111-2222-3333-4444-555555555555"
const EP = "99999999-8888-7777-6666-555555555555"

beforeEach(() => {
  localStorage.setItem("analytics-view-mode", "docente")
})
afterEach(() => {
  vi.unstubAllGlobals()
})

// ── C04: la lista del alumno ───────────────────────────────────────────────────────────────

const evolution = {
  student_pseudonym: STUDENT,
  comision_id: COMISION,
  n_groups_evaluated: 1,
  n_groups_insufficient: 0,
  n_episodes_total: 3,
  evolution_per_template: [],
  evolution_per_unidad: [],
  mean_slope: 0,
  sufficient_data: false,
  labeler_version: "1.3.0",
}
const alerts = {
  student_pseudonym: STUDENT,
  comision_id: COMISION,
  labeler_version: "1.3.0",
  student_slope: null,
  cohort_stats: null,
  quartile: null,
  alerts: [],
  n_alerts: 0,
  highest_severity: null,
}

function episodio(over: Record<string, unknown>) {
  return {
    episode_id: "ep",
    problema_id: "tp-1",
    estado: "closed",
    tarea_codigo: "TP1",
    tarea_titulo: "Diagramas de flujo",
    template_id: null,
    opened_at: "2026-11-30T10:00:00Z",
    closed_at: "2026-11-30T10:20:00Z",
    events_count: 12,
    appropriation: "apropiacion_superficial",
    subgrupo_key: null,
    pasiva_por_sobreuso: false,
    classified_at: "2026-11-30T10:20:00Z",
    ejercicio_id: null,
    sin_veredicto: false,
    ...over,
  }
}

function montarAlumno(episodes: unknown[]) {
  setupFetchMock({
    "/cii-evolution-longitudinal": () => evolution,
    "/alerts": () => alerts,
    "/episodes": () => ({
      student_pseudonym: STUDENT,
      comision_id: COMISION,
      n_episodes: episodes.length,
      episodes,
    }),
    "/tareas-practicas/tp-1/ejercicios": () => [
      {
        id: "tpe-1",
        tarea_practica_id: "tp-1",
        ejercicio_id: "ej-a",
        orden: 1,
        peso_en_tp: "1.00",
        ejercicio: { id: "ej-a", titulo: "Saludo con nombre (2027)" },
      },
      {
        id: "tpe-2",
        tarea_practica_id: "tp-1",
        ejercicio_id: "ej-b",
        orden: 2,
        peso_en_tp: "1.00",
        ejercicio: { id: "ej-b", titulo: "Precio con IVA (2027)" },
      },
    ],
  })
  renderWithRouter(
    <StudentLongitudinalView
      getToken={fakeGetToken}
      initialComisionId={COMISION}
      initialStudentId={STUDENT}
    />,
  )
}

// ── C05: la pantalla del episodio ─────────────────────────────────────────────────────────────────────

const nLevel = {
  episode_id: EP,
  labeler_version: "1.3.0",
  distribution_seconds: { N1: 30, N2: 60, N3: 15, N4: 45, meta: 5 },
  distribution_ratio: { N1: 0.19, N2: 0.39, N3: 0.1, N4: 0.29, meta: 0.03 },
  total_events_per_level: { N1: 2, N2: 3, N3: 1, N4: 4, meta: 2 },
}

function clasificacion(over: Record<string, unknown>) {
  return {
    episode_id: EP,
    comision_id: COMISION,
    classifier_config_hash: "h",
    appropriation: "apropiacion_superficial",
    appropriation_reason: "x",
    ct_summary: null,
    ccd_mean: null,
    ccd_orphan_ratio: null,
    cii_stability: null,
    cii_evolution: null,
    is_current: true,
    subgrupo: {
      key: "dependiente_sobreuso",
      label: "Dependiente (sobreuso)",
      accion_docente: "Intervenir",
      eje: "pasiva",
      dimensiones: { autonomia: 0.2, experimentacion: 0.2, persistencia: 0.5, foco: 0.5 },
    },
    regimen_llm: null,
    pasiva_por_sobreuso: false,
    sin_veredicto: false,
    needs_review_reason: null,
    ...over,
  }
}

describe("HU-072 C04 · el desánimo se ve en la lista del alumno", () => {
  test("con citas: dice «Desánimo» y muestra la primera", async () => {
    montarAlumno([
      episodio({
        episode_id: "e1",
        ejercicio_id: "ej-a",
        desanimo: ["mejor dejo la carrera", "me rindo"],
      }),
    ])
    await waitFor(() => expect(screen.getAllByText(/Saludo con nombre/).length).toBeGreaterThan(0))
    expect(screen.getAllByText(/desánimo/i).length).toBeGreaterThan(0)
    expect(screen.getByText(/mejor dejo la carrera/)).toBeInTheDocument()
  })

  test("sin citas: no aparece", async () => {
    montarAlumno([episodio({ episode_id: "e1", ejercicio_id: "ej-a", desanimo: [] })])
    await waitFor(() => expect(screen.getAllByText(/Saludo con nombre/).length).toBeGreaterThan(0))
    expect(screen.queryByText(/desánimo/i)).toBeNull()
  })
})

function montarEpisodioCon(desanimo: string[]) {
  setupFetchMock({
    "/n-level-distribution": () => ({ ...nLevel, desanimo }),
    "/api/v1/classifications/": () => clasificacion({ appropriation: "apropiacion_reflexiva" }),
  })
  renderWithRouter(<EpisodeNLevelView getToken={fakeGetToken} initialEpisodeId={EP} />)
}

describe("HU-072 C05 · el desánimo en la pantalla del episodio", () => {
  test("con citas: un bloque propio, fuera del veredicto", async () => {
    montarEpisodioCon(["mejor dejo la carrera", "no puedo más"])
    const bloque = await screen.findByTestId("senales-desanimo")
    expect(bloque).toHaveTextContent(/señales de desánimo/i)
    expect(bloque).toHaveTextContent("mejor dejo la carrera")
    expect(bloque).toHaveTextContent("no puedo más")
    const veredicto = await screen.findByTestId("veredicto-principal")
    expect(veredicto).not.toHaveTextContent(/desánimo/i)
    expect(within(veredicto).queryByTestId("senales-desanimo")).toBeNull()
  })

  test("sin citas: no hay bloque", async () => {
    montarEpisodioCon([])
    await screen.findByTestId("veredicto-principal")
    expect(screen.queryByTestId("senales-desanimo")).toBeNull()
  })
})
