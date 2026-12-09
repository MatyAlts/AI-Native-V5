/**
 * Aceptación HU-113 · El panel docente dice lo que cuenta, sin siglas ni el
 * veredicto del último ejercicio.
 *
 * Cohorte de prueba HU-111 (08/12/2026): la única pista de quién entregó era la
 * sigla «1p» (leyenda lejos de la fila); el panel contaba «trabajos» sin decir
 * que son ejercicios cerrados; y «Cómo va cada alumno» mostraba el veredicto
 * del último ejercicio como si fuera del alumno (el que preguntó al tutor en
 * nueve ejercicios figuraba «Autónomo» porque no preguntó en el décimo).
 * Decisión de Juani: el panel sigue contando sólo lo cerrado; cambia cómo se
 * dice.
 *
 * C01  «Cómo avanza la clase»: cada alumno dice «N ejercicios cerrados» (no
 *      «trabajos») y la página aclara que se cuentan los ejercicios cerrados.
 * C02  En vez de «1p» dice «Entregó el TP · falta corregir»; en vez de «1c»,
 *      «TP corregido». Con más de uno, «Entregó 2 TP · falta corregir» y
 *      «2 TP corregidos». No queda ninguna sigla número+p/c ni la leyenda
 *      «Pendientes = …».
 * C03  «Cómo avanza la clase»: cada alumno muestra «usó el tutor en X de M»,
 *      con X = ejercicios clasificados como Delegación pasiva, Superficial o
 *      Reflexiva (también la pasiva por sobreuso) y M = ejercicios
 *      clasificados.
 * C04  «Cómo va cada alumno» (elegir alumno): la fila no muestra el veredicto
 *      del último ejercicio; dice «N ejercicios cerrados · usó el tutor en X de
 *      M», y el subtítulo lo explica.
 * N01  Un alumno sin ejercicios cerrados dice «Sin ejercicios cerrados
 *      todavía», nunca «0 de 0».
 * N02  La tendencia (Mejorando / Estable / En riesgo) sigue en la fila.
 * N03  Un ejercicio «Autónomo» o «Sin clasificar» no cuenta como uso del tutor.
 */
import { cleanup, screen, within } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { ProgressionView } from "../../src/views/ProgressionView"
import { StudentLongitudinalView } from "../../src/views/StudentLongitudinalView"
import { renderWithRouter, setupFetchMock } from "../_mocks"

const COM = "6db61a0f-9b5a-43d6-badf-2502c3dee866"
const ANA = "b1b1b1b1-0001-0001-0001-000000000001"
const BETO = "b1b1b1b1-0001-0001-0001-000000000002"
const CARLA = "b1b1b1b1-0001-0001-0001-000000000003"

let seq = 0
const punto = (appropriation: string, pasiva_por_sobreuso = false) => {
  seq += 1
  return {
    episode_id: `ep-${seq}`,
    classified_at: `2026-12-01T10:${String(seq).padStart(2, "0")}:00Z`,
    appropriation,
    pasiva_por_sobreuso,
  }
}

const trayectoria = (
  pseudo: string,
  appropriations: Array<[string, boolean?]>,
  progression_label: string,
) => ({
  student_pseudonym: pseudo,
  n_episodes: appropriations.length,
  first_classification: appropriations[0]?.[0] ?? null,
  last_classification: appropriations.at(-1)?.[0] ?? null,
  max_appropriation_reached: appropriations.at(-1)?.[0] ?? null,
  progression_label,
  tercile_means: null,
  points: appropriations.map(([a, s]) => punto(a, s ?? false)),
})

// Ana: 10 cerrados, usó el tutor en 9 (el último, autónomo).
const ANA_T = trayectoria(
  ANA,
  [
    ["apropiacion_reflexiva"],
    ["apropiacion_superficial"],
    ["apropiacion_reflexiva"],
    ["delegacion_pasiva", true],
    ["apropiacion_reflexiva"],
    ["apropiacion_superficial"],
    ["apropiacion_reflexiva"],
    ["delegacion_pasiva"],
    ["apropiacion_reflexiva"],
    ["autonomo"],
  ],
  "empeorando",
)
// Beto: 3 cerrados, ninguno con el tutor (uno sin clasificar).
const BETO_T = trayectoria(
  BETO,
  [["autonomo"], ["sin_clasificar"], ["autonomo"]],
  "mejorando",
)

const PROGRESION = {
  comision_id: COM,
  n_students: 2,
  n_students_with_enough_data: 2,
  mejorando: 1,
  estable: 0,
  empeorando: 1,
  insuficiente: 0,
  net_progression_ratio: 0,
  trajectories: [ANA_T, BETO_T],
}

const PERFILES = [
  { student_pseudonym: ANA, full_name: "Ana Pérez", email: "a@utn.edu.ar", updated_at: null },
  { student_pseudonym: BETO, full_name: "Beto Ruiz", email: "b@utn.edu.ar", updated_at: null },
  { student_pseudonym: CARLA, full_name: "Carla Sosa", email: "c@utn.edu.ar", updated_at: null },
]

const entrega = (id: string, pseudo: string, estado: string) => ({
  id,
  tenant_id: "t",
  tarea_practica_id: `tp-${id}`,
  comision_id: COM,
  student_pseudonym: pseudo,
  estado,
  ejercicio_estados: [],
  submitted_at: "2026-12-01T12:00:00Z",
  created_at: "2026-12-01T09:00:00Z",
  updated_at: "2026-12-01T12:00:00Z",
})

function mockPanel(entregas: unknown[]) {
  setupFetchMock({
    "/progression": () => PROGRESION,
    "/students/profiles": () => PERFILES,
    "/api/v1/entregas": () => ({ data: entregas, meta: { cursor_next: null } }),
    "/api/v1/unidades": () => ({ data: [], meta: { cursor_next: null } }),
  })
}

async function filaDe(nombre: RegExp): Promise<HTMLElement> {
  const filas = await screen.findAllByTestId("student-row")
  const fila = filas.find((f) => nombre.test(f.textContent ?? ""))
  if (!fila) throw new Error(`no hay fila para ${nombre}`)
  return fila
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  localStorage.clear()
})

describe("HU-113 · «Cómo avanza la clase»", () => {
  it("C01: cuenta ejercicios cerrados y lo aclara", async () => {
    mockPanel([])
    renderWithRouter(<ProgressionView comisionId={COM} getToken={async () => "t"} />)
    const ana = await filaDe(/Ana Pérez/)
    expect(ana).toHaveTextContent(/10 ejercicios cerrados/)
    expect(ana).not.toHaveTextContent(/trabajos?\b/)
    expect(await filaDe(/Beto Ruiz/)).toHaveTextContent(/3 ejercicios cerrados/)
    expect(
      screen.getByText(/cuenta los ejercicios que el alumno ya cerró/i),
    ).toBeInTheDocument()
  })

  it("C02: dice en palabras quién entregó y quién tiene nota, sin siglas", async () => {
    mockPanel([
      entrega("e1", ANA, "submitted"),
      entrega("e2", BETO, "graded"),
      entrega("e3", BETO, "returned"),
    ])
    renderWithRouter(<ProgressionView comisionId={COM} getToken={async () => "t"} />)
    const ana = await filaDe(/Ana Pérez/)
    expect(await within(ana).findByText(/Entregó el TP · falta corregir/)).toBeInTheDocument()
    const beto = await filaDe(/Beto Ruiz/)
    expect(within(beto).getByText(/2 TP corregidos/)).toBeInTheDocument()
    for (const fila of screen.getAllByTestId("student-row")) {
      expect(fila.textContent ?? "").not.toMatch(/\b\d+[pc]\b/)
    }
    expect(screen.queryByText(/Pendientes = /)).toBeNull()
  })

  it("C02: con dos TP entregados sin corregir lo dice con el número", async () => {
    mockPanel([entrega("e1", ANA, "submitted"), entrega("e2", ANA, "submitted")])
    renderWithRouter(<ProgressionView comisionId={COM} getToken={async () => "t"} />)
    const ana = await filaDe(/Ana Pérez/)
    expect(await within(ana).findByText(/Entregó 2 TP · falta corregir/)).toBeInTheDocument()
  })

  it("C02: un TP corregido va en singular", async () => {
    mockPanel([entrega("e1", ANA, "graded")])
    renderWithRouter(<ProgressionView comisionId={COM} getToken={async () => "t"} />)
    const ana = await filaDe(/Ana Pérez/)
    expect(await within(ana).findByText(/^TP corregido$/)).toBeInTheDocument()
  })

  it("C03 y N03: resume en cuántos ejercicios usó el tutor", async () => {
    mockPanel([])
    renderWithRouter(<ProgressionView comisionId={COM} getToken={async () => "t"} />)
    expect(await filaDe(/Ana Pérez/)).toHaveTextContent(/usó el tutor en 9 de 10/i)
    expect(await filaDe(/Beto Ruiz/)).toHaveTextContent(/usó el tutor en 0 de 3/i)
  })

  it("N02: la tendencia sigue en la fila", async () => {
    mockPanel([])
    renderWithRouter(<ProgressionView comisionId={COM} getToken={async () => "t"} />)
    expect(await filaDe(/Ana Pérez/)).toHaveTextContent(/En riesgo/)
    expect(await filaDe(/Beto Ruiz/)).toHaveTextContent(/Mejorando/)
  })
})

describe("HU-113 · «Cómo va cada alumno», elegir alumno", () => {
  it("C04: resume al alumno en vez de mostrar el veredicto del último ejercicio", async () => {
    mockPanel([])
    renderWithRouter(<StudentLongitudinalView getToken={async () => "t"} initialComisionId={COM} />)
    const lista = await screen.findByRole("list", { name: /alumnos de la comisión/i })
    const ana = await within(lista).findByRole("link", { name: /Ana Pérez/ })
    expect(ana).toHaveTextContent(/10 ejercicios cerrados/)
    expect(ana).toHaveTextContent(/usó el tutor en 9 de 10/i)
    // El último ejercicio de Ana fue autónomo: no tiene que aparecer como su etiqueta.
    expect(ana).not.toHaveTextContent(/Autónomo/)
    expect(within(lista).getByRole("link", { name: /Beto Ruiz/ })).not.toHaveTextContent(
      /Autónomo/,
    )
    expect(screen.getByText(/en cuántos usó el tutor/i)).toBeInTheDocument()
    expect(screen.queryByText(/último veredicto/i)).toBeNull()
  })

  it("N01: sin ejercicios cerrados no dice «0 de 0»", async () => {
    mockPanel([])
    renderWithRouter(<StudentLongitudinalView getToken={async () => "t"} initialComisionId={COM} />)
    const lista = await screen.findByRole("list", { name: /alumnos de la comisión/i })
    const carla = await within(lista).findByRole("link", { name: /Carla Sosa/ })
    expect(carla).toHaveTextContent(/Sin ejercicios cerrados todavía/)
    expect(carla).not.toHaveTextContent(/0 de 0/)
  })
})
