/**
 * Aceptación HU-075 · C07, C07b y C09 en «Cómo va este alumno»
 * (orquestador, antes de construir; el constructor no la modifica).
 *
 * C07  TPs del más nuevo al más viejo, unidades con nombre (o «Unidad sin
 *      nombre»), nunca un UUID.
 * C07b Cómo le fue en cada episodio y en cada TP, con el veredicto de cada
 *      episodio en la misma escala del episodio (C05/C05b: «Delegación
 *      pasiva», «Superficial», «Reflexiva», «Autónomo», «Sin poder evaluar»).
 * C09  Estados con nombre propio: «En pausa» (`paused`), «Terminado»
 *      (`closed`) y «Rehecho después de entregar» (intento 2 o más del mismo
 *      ejercicio).
 *
 * Datos con la forma real: `GET /analytics/student/{s}/cii-evolution-longitudinal`
 * (cuando una unidad no tiene nombre, `cii_longitudinal.py` pone el UUID en
 * `unidad_nombre`: esa es la forma real del bug B15),
 * `GET /analytics/student/{s}/episodes` y `GET /tareas-practicas/{tp}/ejercicios`.
 *
 * Contrato observable: una fila de episodio es el `li`, `a`, `tr` o
 * `role="listitem"` más cercano al título de su ejercicio.
 */
import { cleanup, screen, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { StudentLongitudinalView } from "../../src/views/StudentLongitudinalView"
import { renderWithRouter, setupFetchMock } from "../_mocks"
import { esperarSoloEndpointsExistentes, palabrasSinTilde } from "./_hu075"

const getToken = async () => "t"
const COM = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
const STUDENT = "11111111-2222-3333-4444-555555555555"
const UNIDAD_SIN_NOMBRE = "1124e8ce-3cc6-4f00-8a00-000000000001"
const UNIDAD_CON_NOMBRE = "2224e8ce-3cc6-4f00-8a00-000000000002"

const evolution = {
  student_pseudonym: STUDENT,
  comision_id: COM,
  n_groups_evaluated: 2,
  n_groups_insufficient: 0,
  n_episodes_total: 7,
  evolution_per_template: [],
  evolution_per_unidad: [
    {
      unidad_id: UNIDAD_SIN_NOMBRE,
      unidad_nombre: UNIDAD_SIN_NOMBRE,
      n_episodes: 3,
      scores_ordinal: [0, 1, 2],
      slope: 1,
      insufficient_data: false,
    },
    {
      unidad_id: UNIDAD_CON_NOMBRE,
      unidad_nombre: "Estructuras condicionales",
      n_episodes: 3,
      scores_ordinal: [1, 1, 2],
      slope: 0.5,
      insufficient_data: false,
    },
  ],
  mean_slope: 0.75,
  sufficient_data: true,
  labeler_version: "1.3.0",
}

const alerts = {
  student_pseudonym: STUDENT,
  comision_id: COM,
  labeler_version: "1.3.0",
  student_slope: null,
  cohort_stats: null,
  quartile: null,
  alerts: [],
  n_alerts: 0,
  highest_severity: null,
}

const TPS: Record<string, { codigo: string; titulo: string; unidad: string | null }> = {
  "tp-10": { codigo: "TP10", titulo: "Secuenciales", unidad: UNIDAD_SIN_NOMBRE },
  "tp-demo": { codigo: "DEMO0810", titulo: "Prueba de demo", unidad: null },
  "tp-3": { codigo: "TP3", titulo: "Condicionales en PSeInt", unidad: UNIDAD_CON_NOMBRE },
}

function episodio(
  episode_id: string,
  tp: string,
  ejercicio_id: string,
  opened_at: string,
  over: Record<string, unknown>,
) {
  const t = TPS[tp] as { codigo: string; titulo: string; unidad: string | null }
  return {
    episode_id,
    problema_id: tp,
    estado: "closed",
    tarea_codigo: t.codigo,
    tarea_titulo: t.titulo,
    template_id: null,
    unidad_id: t.unidad,
    unidad_nombre: t.unidad === UNIDAD_CON_NOMBRE ? "Estructuras condicionales" : t.unidad,
    opened_at,
    closed_at: opened_at.replace(":00:00", ":20:00"),
    events_count: 15,
    appropriation: "apropiacion_superficial",
    subgrupo_key: null,
    pasiva_por_sobreuso: false,
    classified_at: opened_at.replace(":00:00", ":21:00"),
    ejercicio_id,
    sin_veredicto: false,
    desanimo: [],
    ...over,
  }
}

const EPISODIOS = [
  episodio("e6", "tp-10", "ej-e", "2026-11-01T10:00:00Z", { appropriation: "autonomo" }),
  episodio("e7", "tp-10", "ej-f", "2026-11-02T10:00:00Z", { appropriation: "sin_clasificar" }),
  episodio("e5", "tp-demo", "ej-d", "2026-11-30T10:00:00Z", { appropriation: "delegacion_pasiva" }),
  episodio("e1", "tp-3", "ej-a", "2026-12-01T10:00:00Z", {
    appropriation: "apropiacion_superficial",
  }),
  episodio("e2", "tp-3", "ej-b", "2026-12-01T11:00:00Z", {
    appropriation: "apropiacion_reflexiva",
    sin_veredicto: true,
    subgrupo_key: "colaborador_reflexivo",
  }),
  episodio("e3", "tp-3", "ej-a", "2026-12-01T12:00:00Z", {
    appropriation: "apropiacion_reflexiva",
  }),
  episodio("e4", "tp-3", "ej-c", "2026-12-01T13:00:00Z", {
    estado: "paused",
    closed_at: null,
    appropriation: null,
    classified_at: null,
  }),
]

const TITULOS: Record<string, string> = {
  "ej-a": "Par o impar",
  "ej-b": "Calculadora",
  "ej-c": "Condición final",
  "ej-d": "Hola mundo",
  "ej-e": "Saludo con nombre",
  "ej-f": "Promedio de tres",
}

function ejerciciosDe(tp: string, ids: string[]) {
  return ids.map((id, i) => ({
    id: `tpe-${tp}-${i}`,
    tarea_practica_id: tp,
    ejercicio_id: id,
    orden: i + 1,
    peso_en_tp: "1.00",
    ejercicio: { id, titulo: TITULOS[id] },
  }))
}

function montar() {
  setupFetchMock({
    "/cii-evolution-longitudinal": () => evolution,
    "/alerts": () => alerts,
    "/tareas-practicas/tp-3/ejercicios": () => ejerciciosDe("tp-3", ["ej-a", "ej-b", "ej-c"]),
    "/tareas-practicas/tp-demo/ejercicios": () => ejerciciosDe("tp-demo", ["ej-d"]),
    "/tareas-practicas/tp-10/ejercicios": () => ejerciciosDe("tp-10", ["ej-e", "ej-f"]),
    "/episodes": () => ({
      student_pseudonym: STUDENT,
      comision_id: COM,
      n_episodes: EPISODIOS.length,
      episodes: EPISODIOS,
    }),
    "/students/profiles": () => [
      {
        student_pseudonym: STUDENT,
        full_name: "Carla Gómez",
        email: "c@utn.edu.ar",
        updated_at: null,
      },
    ],
  })
  renderWithRouter(
    <StudentLongitudinalView
      getToken={getToken}
      initialComisionId={COM}
      initialStudentId={STUDENT}
    />,
  )
}

async function cargado() {
  await waitFor(() => expect(screen.getAllByText(/Calculadora/).length).toBeGreaterThan(0))
}

function filasDe(titulo: string): Element[] {
  return screen
    .getAllByText(new RegExp(titulo))
    .map((el) => el.closest('li, a, tr, [role="listitem"]'))
    .filter((f): f is Element => f !== null)
}

function filaDe(titulo: string): Element {
  const f = filasDe(titulo)[0]
  if (!f) throw new Error(`no hay fila de ${titulo}`)
  return f
}

beforeEach(() => {
  window.localStorage.clear()
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

// ── C07 ─────────────────────────────────────────────────────────────────────

describe("HU-075 C07 · TPs por fecha y unidades con nombre", () => {
  it("C07 los TPs van del más nuevo al más viejo", async () => {
    montar()
    await cargado()
    const texto = document.body.textContent ?? ""
    const pos = ["Condicionales en PSeInt", "Prueba de demo", "Secuenciales"].map((t) =>
      texto.indexOf(t),
    )
    expect(pos.every((p) => p >= 0)).toBe(true)
    expect(pos).toEqual([...pos].sort((a, b) => a - b))
  })

  it("C07 una unidad sin nombre dice «Unidad sin nombre» y nunca muestra su UUID", async () => {
    montar()
    await cargado()
    await waitFor(() => expect(document.body.textContent).toMatch(/Estructuras condicionales/))
    expect(screen.getAllByText(/Unidad sin nombre/).length).toBeGreaterThan(0)
    expect(document.body.textContent).not.toContain(UNIDAD_SIN_NOMBRE.slice(0, 8))
    expect(document.body.textContent).not.toContain(UNIDAD_CON_NOMBRE.slice(0, 8))
    esperarSoloEndpointsExistentes()
  })
})

// ── C07b ────────────────────────────────────────────────────────────────────

describe("HU-075 C07b · cada episodio con el veredicto en la misma escala", () => {
  it("C07b superficial y reflexiva se nombran como en la escala del episodio", async () => {
    montar()
    await cargado()
    const filas = filasDe("Par o impar")
    expect(filas.length).toBeGreaterThanOrEqual(2)
    expect(filas.some((f) => /Superficial/.test(f.textContent ?? ""))).toBe(true)
    expect(filas.some((f) => /Reflexiva/.test(f.textContent ?? ""))).toBe(true)
  })

  it("C07b delegación pasiva se nombra «Delegación pasiva»", async () => {
    montar()
    await cargado()
    expect(filaDe("Hola mundo")).toHaveTextContent(/Delegación pasiva/)
  })

  it("C07b autónomo se nombra «Autónomo»", async () => {
    montar()
    await cargado()
    expect(filaDe("Saludo con nombre")).toHaveTextContent(/Autónomo/)
  })

  it("C07b sin veredicto y sin clasificar se nombran «Sin poder evaluar», sin la etiqueta del contador", async () => {
    montar()
    await cargado()
    const calc = filaDe("Calculadora")
    expect(calc).toHaveTextContent(/Sin poder evaluar/)
    expect(calc).not.toHaveTextContent(/Reflexiva|reflexiv/i)
    expect(filaDe("Promedio de tres")).toHaveTextContent(/Sin poder evaluar/)
  })
})

// ── C09 ─────────────────────────────────────────────────────────────────────

describe("HU-075 C09 · estados del episodio con nombre propio", () => {
  it("C09 «Terminado», «En pausa» y «Rehecho después de entregar»", async () => {
    montar()
    await cargado()
    expect(filaDe("Hola mundo")).toHaveTextContent(/Terminado/)
    expect(filaDe("Condición final")).toHaveTextContent(/En pausa/)
    const parOImpar = filasDe("Par o impar")
    expect(
      parOImpar.filter((f) => /Rehecho después de entregar/.test(f.textContent ?? "")),
    ).toHaveLength(1)
  })
})

// ── C08 ─────────────────────────────────────────────────────────────────────

describe("HU-075 C08 · la vista del alumno con tildes", () => {
  it("C08 no hay palabras sin tilde en «Cómo va este alumno»", async () => {
    montar()
    await cargado()
    expect(palabrasSinTilde(document.body.textContent ?? "")).toEqual([])
    expect(document.body.textContent).not.toMatch(/Como va este alumno/)
  })
})
