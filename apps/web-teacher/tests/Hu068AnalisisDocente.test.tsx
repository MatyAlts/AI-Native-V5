/**
 * Aceptación HU-068 · el análisis del docente se entiende y no se contradice
 * (orquestador, antes de construir; el constructor no la modifica). Juani
 * delegó los criterios en el orquestador el 30/11/2026. Sale de la revisión
 * del panel docente de la corrida 02 (`informe-panel-docente.md`).
 *
 * Datos y contratos: `packages/platform-ops/tests/test_hu068_aceptacion.py`,
 * `apps/classifier-service/tests/unit/test_hu068_contratos.py` y
 * `apps/analytics-service/tests/unit/test_hu068_contratos.py`.
 *
 * C06  (A6) En el detalle del alumno, en modo docente, cada episodio se nombra
 *      por su EJERCICIO (título, resuelto con `ejercicio_id` contra los
 *      ejercicios del TP), no «Sesion N». Si hay más de un episodio del mismo
 *      ejercicio, el segundo dice «intento 2».
 * C07  (A2) En esa lista, un episodio `sin_veredicto` dice «sin veredicto» en
 *      vez de su etiqueta de apropiación.
 * C08  (A1/A2) En la pantalla del episodio, modo docente, hay UN bloque de
 *      veredicto (`data-testid="veredicto-principal"`):
 *        - sin veredicto: dice «Sin veredicto» y «pendiente de revisión», y no
 *          muestra la etiqueta de apropiación;
 *        - con veredicto: muestra la apropiación, y el perfil por reglas
 *          (subgrupo y su acción) NO está dentro de ese bloque: va aparte,
 *          rotulado como «Señales».
 * C09  (A4) La cola de revisión muestra en cada fila el nombre del alumno, el
 *      ejercicio y la fecha, y el motivo sin el código técnico del juez
 *      (`juez_…:`).
 * C10  La corrección con IA muestra la justificación de cada criterio y los
 *      casos de prueba ejecutados con su resultado (pasó / no pasó).
 */
import { render, screen, waitFor, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest"
import { ResumenCorreccionIA } from "../src/components/ResumenCorreccionIA"
import type { CorreccionIA } from "../src/lib/api"
import { EpisodeNLevelView } from "../src/views/EpisodeNLevelView"
import { RevisionColaView } from "../src/views/RevisionColaView"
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

// ── C06 / C07 ───────────────────────────────────────────────────────────────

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

describe("HU-068 C06 · el detalle del alumno se lee por ejercicio", () => {
  test("cada episodio lleva el título de su ejercicio y el segundo intento se marca", async () => {
    montarAlumno([
      episodio({ episode_id: "e1", ejercicio_id: "ej-a", opened_at: "2026-11-30T10:00:00Z" }),
      episodio({ episode_id: "e2", ejercicio_id: "ej-b", opened_at: "2026-11-30T11:00:00Z" }),
      episodio({ episode_id: "e3", ejercicio_id: "ej-a", opened_at: "2026-11-30T12:00:00Z" }),
    ])
    await waitFor(() => expect(screen.getAllByText(/Saludo con nombre/).length).toBeGreaterThan(0))
    expect(screen.getAllByText(/Precio con IVA/).length).toBeGreaterThan(0)
    expect(screen.getByText(/intento 2/i)).toBeInTheDocument()
    expect(screen.queryByText(/Sesi[oó]n \d/)).toBeNull()
  })
})

describe("HU-068 C07 · un episodio sin veredicto no se pinta como definitivo", () => {
  test("dice «sin veredicto» y no su etiqueta", async () => {
    montarAlumno([
      episodio({
        episode_id: "e1",
        ejercicio_id: "ej-a",
        appropriation: "apropiacion_superficial",
        sin_veredicto: true,
      }),
    ])
    await waitFor(() => expect(screen.getAllByText(/Saludo con nombre/).length).toBeGreaterThan(0))
    expect(screen.getByText(/sin veredicto/i)).toBeInTheDocument()
    expect(screen.queryByText(/superficial/i)).toBeNull()
  })
})

// ── C08 ─────────────────────────────────────────────────────────────────────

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

function montarEpisodio(c: unknown) {
  setupFetchMock({
    "/n-level-distribution": () => nLevel,
    "/api/v1/classifications/": () => c,
  })
  renderWithRouter(<EpisodeNLevelView getToken={fakeGetToken} initialEpisodeId={EP} />)
}

describe("HU-068 C08 · un solo veredicto arriba", () => {
  test("sin veredicto: lo dice y no muestra la etiqueta de apropiación", async () => {
    montarEpisodio(
      clasificacion({
        sin_veredicto: true,
        needs_review_reason: "juez_v3_inconsistente: x",
        regimen_llm: { estado: "inconsistente", regimen: null },
      }),
    )
    const bloque = await screen.findByTestId("veredicto-principal")
    expect(bloque).toHaveTextContent(/sin veredicto/i)
    expect(bloque).toHaveTextContent(/pendiente de revisi[oó]n/i)
    // HU-075: la escala (con «Superficial») vive en el bloque; sin veredicto
    // ningún punto queda resaltado, así la etiqueta no se presenta como veredicto.
    expect(within(bloque).queryAllByRole("listitem", { current: true })).toEqual([])
  })

  test("con veredicto: la apropiación arriba y el perfil por reglas aparte, como señales", async () => {
    montarEpisodio(
      clasificacion({
        appropriation: "apropiacion_reflexiva",
        regimen_llm: { estado: "ok", regimen: "REFLEXIVA" },
      }),
    )
    const bloque = await screen.findByTestId("veredicto-principal")
    expect(bloque).toHaveTextContent(/reflexiv/i)
    expect(bloque).not.toHaveTextContent(/Dependiente/i)
    expect(bloque).not.toHaveTextContent(/Intervenir/i)
    expect(screen.getAllByText(/señales/i).length).toBeGreaterThan(0)
  })
})

// ── C09 ─────────────────────────────────────────────────────────────────────

describe("HU-068 C09 · la cola de revisión dice quién, qué y cuándo", () => {
  test("cada fila con alumno, ejercicio, fecha y motivo sin el código del juez", async () => {
    setupFetchMock({
      "/review-queue": () => ({
        n: 1,
        items: [
          {
            episode_id: EP,
            comision_id: COMISION,
            classification_id: 7,
            appropriation: "apropiacion_superficial",
            needs_review_reason:
              "juez_v3_inconsistente: El régimen del modelo (PASIVA) no respeta la regla MTAC v1",
            estado_juez: "inconsistente",
            classified_at: "2026-11-30T12:00:00Z",
          },
        ],
      }),
      "/episodes/resumen": () => ({
        items: [
          {
            episode_id: EP,
            student_pseudonym: STUDENT,
            tarea_titulo: "Secuenciales",
            ejercicio_titulo: "Ficha del alumno (2027)",
            opened_at: "2026-11-30T11:40:00Z",
          },
        ],
      }),
      "/students/profiles": () => [
        {
          student_pseudonym: STUDENT,
          full_name: "Lucía Pérez",
          email: "lucia@utn.edu.ar",
          updated_at: null,
        },
      ],
    })
    renderWithRouter(<RevisionColaView comisionId={undefined} getToken={fakeGetToken} />)
    const fila = await screen.findByTestId(`review-row-${EP}`)
    await waitFor(() => expect(fila).toHaveTextContent("Lucía Pérez"))
    expect(fila).toHaveTextContent("Ficha del alumno (2027)")
    expect(fila).toHaveTextContent(/30\/11/)
    expect(fila).not.toHaveTextContent(/juez_v3_inconsistente/)
  })
})

// ── C10 ─────────────────────────────────────────────────────────────────────

describe("HU-068 C10 · la corrección con IA muestra por qué", () => {
  test("justificación por criterio y casos ejecutados con su resultado", () => {
    const c = {
      id: "c1",
      entrega_id: "e1",
      tp_ejercicio_id: "ej-1",
      orden: 1,
      estado: "done",
      rubrica_id: "r1",
      nota_100: 80,
      desglose: [
        {
          nombre: "Diagrama respetado",
          puntaje: 3,
          puntaje_max: 3,
          justificacion: "Seguiste el diagrama al pie de la letra.",
        },
        {
          nombre: "Salida exacta",
          puntaje: 1,
          puntaje_max: 2,
          justificacion: "Falta el salto de línea final.",
        },
      ],
      tests_snapshot: {
        compila: true,
        ejecutado: true,
        total: 2,
        pasados: 1,
        casos: [
          { id: "t01", nombre: "Ficha del ejemplo", paso: true, es_publico: true },
          { id: "hidden-1", nombre: "Caso oculto 1", paso: false, es_publico: false },
        ],
      },
      artefacto_sha256: "s",
      error_code: null,
      error_detail: null,
      es_infraestructura: false,
      external_correccion_id: null,
      tiene_pdf: false,
      created_at: "2026-11-30T10:00:00Z",
      finished_at: "2026-11-30T10:01:00Z",
    } as unknown as CorreccionIA
    render(
      <ResumenCorreccionIA
        ejercicios={[{ ejercicioId: "ej-1", orden: 1, titulo: "Ficha del alumno", peso: 1 }]}
        correcciones={[c]}
        onUsarComoBase={() => {}}
      />,
    )
    expect(screen.getByText(/Seguiste el diagrama al pie de la letra/)).toBeInTheDocument()
    expect(screen.getByText(/Falta el salto de línea final/)).toBeInTheDocument()
    const caso1 = screen.getByText(/Ficha del ejemplo/).closest("li, tr, div") as HTMLElement
    expect(within(caso1).getByText(/^pas[oó]$/i)).toBeInTheDocument()
    const caso2 = screen.getByText(/Caso oculto 1/).closest("li, tr, div") as HTMLElement
    expect(within(caso2).getByText(/no pas[oó]/i)).toBeInTheDocument()
  })
})
