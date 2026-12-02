/**
 * Aceptación HU-076 · lado docente (orquestador, antes de construir; el
 * constructor no la modifica).
 *
 * C03  El menú, la página y la portada dicen «Errores de la plataforma» /
 *      «errores sin responder». La ruta sigue siendo `/pedidos-ayuda`.
 * C04  Los pedidos viejos con otro motivo (duda, no puedo avanzar) se siguen
 *      viendo, con su motivo.
 * N02  Ni el menú, ni la portada, ni la página, ni la tarjeta de comisión, ni
 *      la ayuda (botón ?) dicen «pedido de ayuda» ni «Pedir ayuda a tu docente».
 *      La frase «sin pedir ayuda» de otras pantallas (habla del tutor) no cuenta.
 */
import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react"
import { render } from "@testing-library/react"
import type { ReactNode } from "react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { helpContent } from "../../src/utils/helpContent"
import { HomeView } from "../../src/views/HomeView"
import { PedidosAyudaView } from "../../src/views/PedidosAyudaView"
import { renderWithRouter, setupFetchMock } from "../_mocks"
import { montarPanel } from "../hu075/_hu075"

const NOMBRE_VIEJO = /pedidos? de ayuda|pedir ayuda a tu docente/i
const COM = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
const TP_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
const ALUMNO = "b1b1b1b1-0001-0001-0001-000000000001"
const hace1h = new Date(Date.now() - 3600 * 1000).toISOString()

function pedido(id: string, categoria: string, mensaje: string) {
  return {
    id,
    comision_id: COM,
    student_pseudonym: ALUMNO,
    tarea_practica_id: TP_ID,
    entrega_id: null,
    ejercicio_orden: 1,
    episode_id: null,
    categoria,
    mensaje,
    contexto: { pantalla: "episodio" },
    estado: "pendiente",
    resuelto_por: null,
    resuelto_at: null,
    created_at: hace1h,
  }
}

const comision = {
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
}

const PEDIDOS = [
  pedido("p1", "error_plataforma", "Probar no responde"),
  pedido("p2", "duda_consigna", "No entiendo la consigna"),
  pedido("p3", "no_puedo_avanzar", "Me trabé con el while"),
]

function mocks() {
  setupFetchMock({
    "/api/v1/interrater/estudios/mis-membresias": () => [],
    "/api/v1/comisiones/mis": () => ({ data: [comision], meta: { cursor_next: null } }),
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
    "/api/v1/pedidos-ayuda": () => ({
      data: PEDIDOS,
      meta: { pendientes: PEDIDOS.length, total: PEDIDOS.length },
    }),
    "/api/v1/entregas/conteos": () => ({
      draft: 0,
      submitted: 0,
      graded: 0,
      returned: 0,
      reentregas: 0,
    }),
    "/api/v1/tareas-practicas": () => ({
      data: [{ id: TP_ID, codigo: "TP2", titulo: "Agenda de turnos" }],
      meta: { cursor_next: null },
    }),
  })
}

beforeEach(() => {
  window.localStorage.clear()
  window.localStorage.setItem("selectedComisionId", COM)
  mocks()
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe("HU-076 C03 · el docente ve «Errores de la plataforma»", () => {
  it("C03 el menú tiene «Errores de la plataforma» y lleva a la ruta de siempre", async () => {
    const router = montarPanel("/")
    const menu = await screen.findByRole("navigation")
    const item =
      within(menu).queryByRole("link", { name: /Errores de la plataforma/i }) ??
      within(menu).queryByRole("button", { name: /Errores de la plataforma/i })
    expect(item, "falta «Errores de la plataforma» en el menú").not.toBeNull()
    fireEvent.click(item as HTMLElement)
    await waitFor(() => expect(router.state.location.pathname).toBe("/pedidos-ayuda"))
  })

  it("C03 la página se titula «Errores de la plataforma»", async () => {
    renderWithRouter(<PedidosAyudaView comisionId={COM} getToken={async () => "t"} />)
    expect(
      await screen.findByRole("heading", { level: 1, name: /Errores de la plataforma/i }),
    ).toBeInTheDocument()
  })

  it("C03 la portada dice «errores sin responder» en «Para atender hoy»", async () => {
    renderWithRouter(<HomeView getToken={async () => "t"} />)
    const recuadro = await screen.findByRole("region", { name: /Para atender hoy/i })
    await waitFor(() => expect(recuadro).toHaveTextContent(/errores? sin responder/i))
    expect(recuadro).toHaveTextContent(/\b3\b/)
  })
})

describe("HU-076 C04 · los pedidos viejos se siguen viendo", () => {
  it("C04 la página muestra los tres, cada uno con su motivo", async () => {
    renderWithRouter(<PedidosAyudaView comisionId={COM} getToken={async () => "t"} />)
    await screen.findByText(/Probar no responde/)
    expect(screen.getByText(/No entiendo la consigna/)).toBeInTheDocument()
    expect(screen.getByText(/Me trabé con el while/)).toBeInTheDocument()
    expect(document.body.textContent).toMatch(/Duda sobre la consigna/i)
    expect(document.body.textContent).toMatch(/No puedo avanzar/i)
  })
})

describe("HU-076 N02 · el docente no ve «pedido de ayuda»", () => {
  it("N02 el menú no dice «Pedidos de ayuda»", async () => {
    montarPanel("/")
    const menu = await screen.findByRole("navigation")
    expect(menu.textContent).not.toMatch(NOMBRE_VIEJO)
  })

  it("N02 la portada (recuadro y tarjeta de la comisión) no dice «pedido de ayuda»", async () => {
    renderWithRouter(<HomeView getToken={async () => "t"} />)
    const recuadro = await screen.findByRole("region", { name: /Para atender hoy/i })
    await waitFor(() => expect(recuadro).toHaveTextContent(/\b3\b/))
    await screen.findByTestId("comision-card")
    await new Promise((r) => setTimeout(r, 100))
    expect(document.body.textContent).not.toMatch(NOMBRE_VIEJO)
  })

  it("N02 la página no dice «pedido de ayuda»", async () => {
    renderWithRouter(<PedidosAyudaView comisionId={COM} getToken={async () => "t"} />)
    await screen.findByText(/Probar no responde/)
    expect(document.body.textContent).not.toMatch(NOMBRE_VIEJO)
  })

  it("N02 la ayuda del panel (botón ?) no lo nombra así", () => {
    for (const [clave, entrada] of Object.entries(helpContent)) {
      const { container } = render(<>{entrada as ReactNode}</>)
      expect(container.textContent ?? "", `helpContent.${clave}`).not.toMatch(NOMBRE_VIEJO)
      cleanup()
    }
  })
})
