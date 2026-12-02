/**
 * Aceptación HU-075 · C15 (orquestador, antes de construir).
 *
 * C15  La portada «Tus comisiones» no tiene el bloque «Herramientas
 *      transversales» (Plantillas y Exportar dataset). Juani (01/12): «esto
 *      sacalo». No se pierde ninguna puerta: Plantillas se abre desde Trabajos
 *      Prácticos y Exportar vive en «Investigación».
 */
import { cleanup, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { HomeView } from "../../src/views/HomeView"
import { renderWithRouter, setupFetchMock } from "../_mocks"

const getToken = async () => "t"
const COM = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe("HU-075 C15 · portada sin «Herramientas transversales»", () => {
  it("C15 con comisiones cargadas, no aparecen Herramientas transversales, Plantillas ni Exportar dataset", async () => {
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
            horario: {},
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
        n_students: 3,
        n_students_with_enough_data: 0,
        mejorando: 0,
        estable: 0,
        empeorando: 0,
        insuficiente: 3,
        net_progression_ratio: 0,
        trajectories: [],
      }),
      "/adversarial-events": () => ({
        comision_id: COM,
        n_events_total: 0,
        counts_by_category: {},
        counts_by_severity: {},
        counts_by_student: {},
        top_students_by_n_events: [],
        recent_events: [],
      }),
      "/alerts-summary": () => ({
        comision_id: COM,
        n_students_evaluated: 3,
        min_students_threshold: 5,
        insufficient_data: true,
        alerts_summary: null,
        labeler_version: "1.3.0",
      }),
      "/api/v1/pedidos-ayuda": () => ({ data: [], meta: { pendientes: 0, total: 0 } }),
      "/api/v1/entregas/conteos": () => ({
        draft: 0,
        submitted: 1,
        graded: 0,
        returned: 0,
        reentregas: 0,
      }),
    })
    renderWithRouter(<HomeView getToken={getToken} />)
    await screen.findByTestId("comision-card")
    // Dar tiempo a que termine de cargar lo que depende de las comisiones.
    await new Promise((r) => setTimeout(r, 100))
    const texto = document.body.textContent ?? ""
    expect(texto).not.toMatch(/Herramientas transversales/)
    expect(texto).not.toMatch(/Exportar dataset/)
    expect(texto).not.toMatch(/Cat[aá]logo de TPs can[oó]nicos/)
    expect(screen.queryByRole("region", { name: /Herramientas/ })).toBeNull()
  })
})
