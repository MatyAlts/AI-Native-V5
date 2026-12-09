/**
 * HU-075 (ajuste de la demo, 01/12): «Cómo va cada alumno» desde el menú llega
 * con la comisión y sin alumno. En vez de «No hay ningún alumno elegido», la
 * pantalla lista los alumnos de la comisión para elegir, cada uno con un
 * resumen corto, con los endpoints que ya existían (`/progression` y
 * `/students/profiles`). Desde HU-113 (08/12/2026) el resumen ya no es el
 * veredicto del último ejercicio sino cuántos ejercicios cerró y en cuántos
 * usó el tutor.
 */
import { cleanup, screen, within } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { StudentLongitudinalView } from "../src/views/StudentLongitudinalView"
import { renderWithRouter, setupFetchMock } from "./_mocks"
import { esperarSoloEndpointsExistentes } from "./hu075/_hu075"

const COM = "6db61a0f-9b5a-43d6-badf-2502c3dee866"
const ANA = "b1b1b1b1-0001-0001-0001-000000000001"
const BETO = "b1b1b1b1-0001-0001-0001-000000000002"

let seq = 0
const punto = (appropriation: string) => ({
  episode_id: `ep-${++seq}`,
  classified_at: "2026-12-01T10:00:00Z",
  appropriation,
  pasiva_por_sobreuso: false,
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe("HU-075 · elegir alumno en «Cómo va cada alumno»", () => {
  it("sin alumno elegido lista los alumnos de la comisión con su resumen", async () => {
    setupFetchMock({
      "/progression": () => ({
        comision_id: COM,
        n_students: 2,
        n_students_with_enough_data: 0,
        mejorando: 0,
        estable: 0,
        empeorando: 0,
        insuficiente: 2,
        net_progression_ratio: 0,
        trajectories: [
          {
            student_pseudonym: ANA,
            n_episodes: 3,
            first_classification: "apropiacion_superficial",
            last_classification: "autonomo",
            max_appropriation_reached: "apropiacion_reflexiva",
            progression_label: "insuficiente",
            tercile_means: null,
            points: [
              punto("apropiacion_superficial"),
              punto("apropiacion_reflexiva"),
              punto("autonomo"),
            ],
          },
          {
            student_pseudonym: BETO,
            n_episodes: 1,
            first_classification: "delegacion_pasiva",
            last_classification: "delegacion_pasiva",
            max_appropriation_reached: "delegacion_pasiva",
            progression_label: "insuficiente",
            tercile_means: null,
            points: [punto("delegacion_pasiva")],
          },
        ],
      }),
      "/students/profiles": () => [
        { student_pseudonym: ANA, full_name: "Ana Pérez", email: "a@utn.edu.ar", updated_at: null },
        { student_pseudonym: BETO, full_name: "Beto Ruiz", email: "b@utn.edu.ar", updated_at: null },
      ],
    })
    renderWithRouter(<StudentLongitudinalView getToken={async () => "t"} initialComisionId={COM} />)
    const lista = await screen.findByRole("list", { name: /alumnos de la comisión/i })
    const ana = await within(lista).findByRole("link", { name: /Ana Pérez/ })
    expect(ana).toHaveTextContent(/3 ejercicios cerrados · usó el tutor en 2 de 3/)
    expect(ana).not.toHaveTextContent(/Reflexiva|Autónomo/)
    const beto = within(lista).getByRole("link", { name: /Beto Ruiz/ })
    expect(beto).toHaveTextContent(/1 ejercicio cerrado · usó el tutor en 1 de 1/)
    expect(beto).not.toHaveTextContent(/Delegación pasiva/)
    expect(screen.queryByText(/No hay ningún alumno elegido/)).toBeNull()
    esperarSoloEndpointsExistentes()
  })
})
