/**
 * La corrección muestra el conteo de pruebas con su origen (change
 * correccion-muestra-pruebas-verificadas, ADR-066).
 */
import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { CorreccionesView } from "../src/views/CorreccionesView"
import { renderWithRouter, setupFetchMock } from "./_mocks"

const COMISION_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
const TAREA_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"

const estado = (orden: number, extra: Record<string, unknown>) => ({
  orden,
  completado: true,
  episode_id: null,
  ejercicio_id: null,
  completed_at: "2026-12-20T11:00:00Z",
  ...extra,
})

const entrega = {
  id: "cccccccc-cccc-cccc-cccc-cccccccccccc",
  tenant_id: "t1",
  tarea_practica_id: TAREA_ID,
  comision_id: COMISION_ID,
  student_pseudonym: "b1b1b1b1-0001-0001-0001-000000000001",
  estado: "submitted",
  ejercicio_estados: [
    estado(1, {
      pruebas_pasadas: 2,
      pruebas_total: 2,
      verificacion_servidor: { estado: "ok", pasadas: 2, total: 5, compila: true, motivo: null },
      pruebas_vigentes: { pasadas: 2, total: 5, origen: "verificado_por_servidor" },
    }),
    estado(2, {
      pruebas_pasadas: 3,
      pruebas_total: 3,
      verificacion_servidor: {
        estado: "sin_verificar",
        pasadas: null,
        total: null,
        compila: null,
        motivo: "falla_de_infraestructura",
      },
      pruebas_vigentes: { pasadas: 3, total: 3, origen: "declarado_por_cliente" },
    }),
    estado(3, {}),
  ],
  submitted_at: "2026-12-20T12:00:00Z",
  created_at: "2026-12-20T10:00:00Z",
  updated_at: "2026-12-20T12:00:00Z",
}

const tarea = {
  id: TAREA_ID,
  tenant_id: "t1",
  comision_id: COMISION_ID,
  codigo: "TP01",
  titulo: "Funciones basicas",
  enunciado: "Implementar funciones",
  fecha_inicio: null,
  fecha_fin: null,
  peso: "1.0",
  rubrica: null,
  estado: "published",
  version: 1,
  parent_tarea_id: null,
  template_id: null,
  has_drift: false,
  created_by: "u1",
  created_at: "2026-05-01T00:00:00Z",
  updated_at: "2026-05-01T00:00:00Z",
}

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

async function abrirEntrega() {
  setupFetchMock({
    "/correccion-ia": () => ({ correcciones: [] }),
    "/api/v1/entregas": () => ({ data: [entrega], meta: { cursor_next: null } }),
    "/ejercicios": () => [],
    "/api/v1/tareas-practicas/": () => tarea,
  })
  renderWithRouter(
    <CorreccionesView comisionId={COMISION_ID} getToken={() => Promise.resolve("dev-token")} />,
  )
  await waitFor(() => expect(screen.getByTestId("entrega-drill-btn")).toBeDefined())
  fireEvent.click(screen.getByTestId("entrega-drill-btn"))
  await waitFor(() => expect(screen.getByTestId("ejercicios-estados-list")).toBeDefined())
}

describe("CorreccionesView · origen del conteo de pruebas", () => {
  it("verificado por el servidor: muestra su conteo, en rojo si hay fallas", async () => {
    await abrirEntrega()
    const pastilla = within(screen.getByTestId("ej-estado-1")).getByTestId("pastilla-pruebas")
    expect(pastilla).toHaveAttribute("data-origen", "verificado")
    expect(pastilla).toHaveAttribute("data-tono", "mal")
    expect(pastilla).toHaveTextContent("2 de 5 pruebas")
    expect(pastilla).toHaveTextContent("Verificado por el servidor")
  })

  it("sin verificar: pastilla neutra con el conteo del alumno, sin verde ni rojo", async () => {
    await abrirEntrega()
    const pastilla = within(screen.getByTestId("ej-estado-2")).getByTestId("pastilla-pruebas")
    expect(pastilla).toHaveAttribute("data-origen", "declarado")
    expect(pastilla).toHaveTextContent("3 de 3 pruebas · sin verificar")
    expect(pastilla.className).not.toMatch(/success|danger/)
  })

  it("sin ningún conteo no hay pastilla", async () => {
    await abrirEntrega()
    expect(within(screen.getByTestId("ej-estado-3")).queryByTestId("pastilla-pruebas")).toBeNull()
  })

  it("con el ejercicio abierto, el recuadro muestra los dos conteos y el motivo", async () => {
    await abrirEntrega()
    // El primer ejercicio arranca abierto.
    const uno = within(screen.getByTestId("ej-estado-1")).getByTestId("recuadro-pruebas")
    expect(uno).toHaveTextContent("En el servidor")
    expect(uno).toHaveTextContent("2 de 5")
    expect(uno).toHaveTextContent("En el navegador del alumno")
    expect(uno).toHaveTextContent("2 de 2")

    const dos = screen.getByTestId("ej-estado-2")
    if (!within(dos).queryByTestId("recuadro-pruebas")) {
      fireEvent.click(within(dos).getAllByRole("button")[0] as HTMLElement)
    }
    const recuadro = await within(dos).findByTestId("recuadro-pruebas")
    expect(recuadro).toHaveTextContent("Sin verificar")
    expect(recuadro).toHaveTextContent("No dice nada sobre el código del alumno")
  })
})
