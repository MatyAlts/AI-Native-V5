/**
 * Aceptación HU-088, lado panel docente (orquestador, antes de construir; el
 * constructor no la modifica). El lado servidor está en
 * `apps/evaluation-service/tests/hu088/`.
 *
 * Reunión docente del 03/12/2026 (pedido de Neyén): «Corregir con IA» propone
 * la nota, pero la «Devolución para el alumno» (obligatoria para calificar)
 * arranca vacía. Juani: que la IA proponga también ese texto, y que el docente
 * lo revise antes de calificar.
 *
 * DISEÑO PEDIDO
 * -------------
 * - `src/lib/api.ts` exporta
 *     `proponerDevolucion(entregaId, getToken): Promise<{ texto: string }>`
 *   que hace `POST /api/v1/entregas/{id}/devolucion-propuesta`.
 * - En `CorreccionesView`, al abrir una entrega que tiene al menos una
 *   corrección de la IA terminada (`estado: "done"`), que no está calificada y
 *   cuya devolución está vacía, se pide la propuesta y se carga en el campo
 *   «Devolución para el alumno» (`data-testid="feedback-input"`). Al lado se
 *   avisa que es una propuesta de la IA para revisar.
 * - Un botón «Volver a proponer» (o similar, con «proponer» en el nombre) pide
 *   otra y la pone en el campo.
 * - Nada se califica solo: no hay `POST .../calificar` sin que el docente
 *   apriete «Calificar».
 *
 * C05  Con una corrección terminada, el campo llega con el texto propuesto y
 *      se avisa que es una propuesta de la IA.
 * C06  «Volver a proponer» pide otra y reemplaza el texto.
 * N05  Sin correcciones terminadas no se pide nada y el campo queda vacío.
 * N06  Proponer no califica: no hay POST a /calificar.
 */
import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { CorreccionesView } from "../../src/views/CorreccionesView"
import { renderWithRouter, setupFetchMock } from "../_mocks"

const COMISION_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
const TAREA_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
const ENTREGA_ID = "cccccccc-cccc-cccc-cccc-cccccccccccc"

const entrega = {
  id: ENTREGA_ID,
  tenant_id: "t1",
  tarea_practica_id: TAREA_ID,
  comision_id: COMISION_ID,
  student_pseudonym: "b1b1b1b1-0001-0001-0001-000000000001",
  estado: "submitted",
  ejercicio_estados: [
    { orden: 1, completado: true, episode_id: "ep-1", completado_at: "2026-05-06T11:00:00Z" },
  ],
  submitted_at: "2026-05-06T12:00:00Z",
  created_at: "2026-05-06T10:00:00Z",
  updated_at: "2026-05-06T12:00:00Z",
}

const tarea = {
  id: TAREA_ID,
  tenant_id: "t1",
  comision_id: COMISION_ID,
  codigo: "TP01",
  titulo: "Condicionales",
  enunciado: "x",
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

const tpEj = {
  id: "tpej-1",
  tarea_practica_id: TAREA_ID,
  ejercicio_id: "ej-1",
  orden: 1,
  peso_en_tp: "1.00",
  ejercicio: {
    id: "ej-1",
    titulo: "Par o impar",
    rubrica: { criterios: [{ nombre: "Salida", descripcion: "", puntaje_max: "5" }] },
  },
}

const correccionHecha = {
  id: "corr-1",
  entrega_id: ENTREGA_ID,
  tp_ejercicio_id: "ej-1",
  orden: 1,
  estado: "done",
  rubrica_id: "nativa:v1",
  nota_100: 60,
  desglose: [
    { nombre: "Salida", puntaje: 3, puntaje_max: 5, justificacion: "No contempla el cero." },
  ],
  tests_snapshot: {},
  artefacto_sha256: "a".repeat(64),
  error_code: null,
  error_detail: null,
  created_at: "2026-12-03T12:00:00Z",
}

const getToken = () => Promise.resolve("dev-token")

function montar(correcciones: unknown[], textos: string[]) {
  const pedidos: { url: string; method: string }[] = []
  let n = 0
  setupFetchMock({
    "/devolucion-propuesta": () => ({ texto: textos[Math.min(n++, textos.length - 1)] }),
    "/correccion-ia": () => ({ correcciones }),
    "/ejercicios": () => [tpEj],
    "/api/v1/entregas": () => ({ data: [entrega], meta: { cursor_next: null } }),
    "/api/v1/tareas-practicas/": () => tarea,
  })
  const base = globalThis.fetch
  vi.stubGlobal("fetch", (url: string | URL | Request, init?: RequestInit) => {
    pedidos.push({ url: String(url), method: (init?.method ?? "GET").toUpperCase() })
    return (base as typeof fetch)(url as never, init)
  })
  renderWithRouter(<CorreccionesView comisionId={COMISION_ID} getToken={getToken} />)
  return pedidos
}

async function abrirEntrega() {
  await waitFor(() => expect(screen.getByTestId("entrega-drill-btn")).toBeDefined())
  fireEvent.click(screen.getByTestId("entrega-drill-btn"))
}

function campo(): HTMLTextAreaElement {
  return screen.getByTestId("feedback-input") as HTMLTextAreaElement
}

const propuestas = (p: { url: string; method: string }[]) =>
  p.filter((x) => x.method === "POST" && x.url.includes("/devolucion-propuesta"))

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe("HU-088 · la IA propone la devolución para el alumno", () => {
  it("C05 · con una corrección terminada, el campo llega con la propuesta y se avisa", async () => {
    const pedidos = montar([correccionHecha], ["Bien el uso del Si. Revisá el caso del cero."])
    await abrirEntrega()
    await waitFor(
      () => expect(campo().value).toBe("Bien el uso del Si. Revisá el caso del cero."),
      {
        timeout: 4000,
      },
    )
    expect(propuestas(pedidos).length).toBe(1)
    expect(propuestas(pedidos)[0]?.url).toContain(
      `/api/v1/entregas/${ENTREGA_ID}/devolucion-propuesta`,
    )
    expect(screen.getAllByText(/propuesta de la IA/i).length).toBeGreaterThan(0)
  })

  it("C06 · «Volver a proponer» pide otra y reemplaza el texto", async () => {
    const pedidos = montar([correccionHecha], ["Primera propuesta.", "Segunda propuesta."])
    await abrirEntrega()
    await waitFor(() => expect(campo().value).toBe("Primera propuesta."), { timeout: 4000 })
    fireEvent.click(screen.getByRole("button", { name: /proponer/i }))
    await waitFor(() => expect(campo().value).toBe("Segunda propuesta."))
    expect(propuestas(pedidos).length).toBe(2)
  })

  it("N05 · sin correcciones terminadas no se pide nada", async () => {
    const pedidos = montar([], ["no debería llegar"])
    await abrirEntrega()
    await waitFor(() => expect(screen.getByTestId("feedback-input")).toBeDefined())
    // Margen para que un pedido de más, si lo hubiera, alcance a salir.
    await new Promise((r) => setTimeout(r, 300))
    expect(propuestas(pedidos)).toHaveLength(0)
    expect(campo().value).toBe("")
  })

  it("N06 · proponer no califica", async () => {
    const pedidos = montar([correccionHecha], ["Texto propuesto."])
    await abrirEntrega()
    await waitFor(() => expect(campo().value).toBe("Texto propuesto."), { timeout: 4000 })
    await new Promise((r) => setTimeout(r, 300))
    expect(pedidos.filter((p) => p.method === "POST" && p.url.includes("/calificar"))).toHaveLength(
      0,
    )
  })
})
