/**
 * Aceptación HU-075 · C02 (orquestador, antes de construir; el constructor no
 * la modifica).
 *
 * C02  Portada «Tus comisiones» renovada: recuadro «Para atender hoy» con
 *      pedidos de ayuda abiertos (y desánimo si ya hay endpoint); por comisión,
 *      alumnos, entregas sin corregir y pedidos de ayuda. Sin el número de
 *      «adversos» en rojo.
 *
 * Contrato observable:
 *   - «Para atender hoy» es una región accesible (`role="region"` o
 *     `<section aria-label|aria-labelledby>`) con ese nombre.
 *   - Cada comisión sigue en una tarjeta `data-testid="comision-card"` (ya
 *     existía y lo usan otras pruebas).
 *   - «Entregas sin corregir» = `submitted` de `GET /entregas/conteos`, que ya
 *     existe. No hay endpoint de desánimo por comisión: esa parte no se prueba.
 */
import { cleanup, screen, waitFor } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { HomeView } from "../../src/views/HomeView"
import { renderWithRouter, setupFetchMock } from "../_mocks"
import { esperarSoloEndpointsExistentes, palabrasSinTilde } from "./_hu075"

const getToken = async () => "t"
const COM = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
const ALUMNA = "b1b1b1b1-0001-0001-0001-000000000003"

const hace1Dia = new Date(Date.now() - 24 * 3600 * 1000).toISOString()

function montar() {
  setupFetchMock({
    "/api/v1/comisiones/mis": () => ({
      data: [
        {
          id: COM,
          tenant_id: "t1",
          materia_id: "m1",
          periodo_id: "p1",
          codigo: "C1",
          nombre: "Prog 1 · Pruebas",
          cupo_maximo: 30,
          horario: { resumen: "Mar 18-20" },
          ai_budget_monthly_usd: "10.00",
          curso_config_hash: null,
          created_at: "2026-03-01T00:00:00Z",
          deleted_at: null,
        },
      ],
      meta: { cursor_next: null },
    }),
    "/progression": () => ({
      comision_id: COM,
      n_students: 23,
      n_students_with_enough_data: 10,
      mejorando: 4,
      estable: 5,
      empeorando: 1,
      insuficiente: 13,
      net_progression_ratio: 0.1,
      trajectories: [],
    }),
    "/adversarial-events": () => ({
      comision_id: COM,
      n_events_total: 43,
      counts_by_category: { overuse: 43 },
      counts_by_severity: { "1": 43 },
      counts_by_student: { [ALUMNA]: 43 },
      top_students_by_n_events: [],
      recent_events: Array.from({ length: 43 }, (_, i) => ({
        episode_id: `ep-${i}`,
        student_pseudonym: ALUMNA,
        ts: hace1Dia,
        category: "overuse",
        severity: 1,
        pattern_id: "overuse_v1_2_0_burst",
        matched_text: "burst: 6 prompts en ventana de 300s",
      })),
    }),
    "/alerts-summary": () => ({
      comision_id: COM,
      n_students_evaluated: 3,
      min_students_threshold: 5,
      insufficient_data: true,
      alerts_summary: null,
      labeler_version: "1.3.0",
    }),
    "/api/v1/pedidos-ayuda": () => ({
      data: [
        {
          id: "p1",
          comision_id: COM,
          student_pseudonym: ALUMNA,
          tarea_practica_id: "tp-3",
          entrega_id: null,
          ejercicio_orden: 3,
          episode_id: null,
          categoria: "no_puedo_avanzar",
          mensaje: "No me sale la calculadora",
          contexto: {},
          estado: "pendiente",
          resuelto_por: null,
          resuelto_at: null,
          created_at: hace1Dia,
        },
        {
          id: "p2",
          comision_id: COM,
          student_pseudonym: ALUMNA,
          tarea_practica_id: "tp-3",
          entrega_id: null,
          ejercicio_orden: 1,
          episode_id: null,
          categoria: "duda_consigna",
          mensaje: "No entiendo la consigna",
          contexto: {},
          estado: "pendiente",
          resuelto_por: null,
          resuelto_at: null,
          created_at: hace1Dia,
        },
      ],
      meta: { pendientes: 2, total: 2 },
    }),
    "/api/v1/entregas/conteos": () => ({
      draft: 17,
      submitted: 7,
      graded: 10,
      returned: 3,
      reentregas: 1,
    }),
  })
  renderWithRouter(<HomeView getToken={getToken} />)
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe("HU-075 C02 · portada «Tus comisiones»", () => {
  it("C02 hay un recuadro «Para atender hoy» con los pedidos de ayuda abiertos", async () => {
    montar()
    const recuadro = await screen.findByRole("region", { name: /Para atender hoy/i })
    await waitFor(() => expect(recuadro).toHaveTextContent(/pedidos? de ayuda/i))
    expect(recuadro).toHaveTextContent(/\b2\b/)
  })

  it("C02 cada comisión muestra alumnos, entregas sin corregir y pedidos de ayuda", async () => {
    montar()
    const card = await screen.findByTestId("comision-card")
    await waitFor(() => expect(card).toHaveTextContent(/sin corregir/i))
    const texto = card.textContent ?? ""
    expect(texto).toMatch(/23\s*alumnos|alumnos\D{0,15}23/i)
    expect(texto).toMatch(/7\s*(entregas?\s*)?sin corregir|sin corregir\D{0,15}7/i)
    expect(texto).toMatch(/2\s*pedidos? de ayuda|pedidos? de ayuda\D{0,15}2/i)
    esperarSoloEndpointsExistentes()
  })

  it("C02 la tarjeta no muestra el número de adversos", async () => {
    montar()
    const card = await screen.findByTestId("comision-card")
    await waitFor(() => expect(card).toHaveTextContent(/alumnos/i))
    await new Promise((r) => setTimeout(r, 50))
    expect(card.textContent).not.toMatch(/advers/i)
    expect(card.textContent).not.toMatch(/\b43\b/)
    // Tampoco en el resto de la portada.
    expect(document.body.textContent).not.toMatch(/\b43\b/)
  })

  it("C08 la portada no tiene palabras sin tilde", async () => {
    montar()
    await screen.findByTestId("comision-card")
    await new Promise((r) => setTimeout(r, 50))
    expect(palabrasSinTilde(document.body.textContent ?? "")).toEqual([])
  })
})
