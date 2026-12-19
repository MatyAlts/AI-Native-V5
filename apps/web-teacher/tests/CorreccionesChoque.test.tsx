/**
 * Dos docentes calificando la misma entrega (change concurrencia-correcciones-docentes).
 *
 * Spec `correccion-grading`, "Grading view never overwrites another teacher's
 * grade silently": ante el 409 con la calificacion vigente, el formulario
 * pregunta si la nota es de otro docente que corrigio ESTA version, y la
 * actualiza sin preguntar si es la nota vieja de una re-entrega.
 *
 * Se stubea fetch a mano porque el punto es POST vs PATCH sobre la misma URL y
 * el `expected_version` que viaja en el body.
 */
import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { CorreccionesView } from "../src/views/CorreccionesView"
import { renderWithRouter } from "./_mocks"

const COMISION_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
const TAREA_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
const ENTREGA_ID = "cccccccc-cccc-cccc-cccc-cccccccccccc"
const STUDENT_ID = "b1b1b1b1-0001-0001-0001-000000000001"
const getToken = () => Promise.resolve("dev-token")

const entregaSubmitted = {
  id: ENTREGA_ID,
  tenant_id: "t1",
  tarea_practica_id: TAREA_ID,
  comision_id: COMISION_ID,
  student_pseudonym: STUDENT_ID,
  estado: "submitted",
  ejercicio_estados: [],
  submitted_at: "2026-12-14T20:00:00Z",
  created_at: "2026-12-14T19:00:00Z",
  updated_at: "2026-12-14T20:00:00Z",
}
const entregaGraded = { ...entregaSubmitted, estado: "graded" }

const tarea = {
  id: TAREA_ID,
  tenant_id: "t1",
  comision_id: COMISION_ID,
  codigo: "TP02",
  titulo: "Condicionales",
  enunciado: "x",
  fecha_inicio: null,
  fecha_fin: null,
  peso: 1,
  rubrica: null,
  estado: "published",
  version: 1,
  parent_tarea_id: null,
  template_id: null,
  has_drift: false,
  created_by: "d",
  created_at: "2026-12-01T00:00:00Z",
}

// La nota de Ana: posterior a la entrega del alumno (corrigio ESTA version).
const deAna = {
  nota_final: 7,
  version: 1,
  graded_by_email: "ana.perez@frm.utn.edu.ar",
  graded_at: "2026-12-14T21:00:00Z",
  updated_at: null,
  feedback_general: "Muy bien resuelto",
}
// Una nota anterior a la ultima entrega: la vieja de una re-entrega.
const vieja = { ...deAna, graded_at: "2026-12-10T10:00:00Z", graded_by_email: null }

interface Llamada {
  method: string
  url: string
  body: Record<string, unknown> | null
}

type Resp = { status: number; body: unknown }

function stubFetch(opts: {
  entrega: typeof entregaSubmitted
  getCalificacion?: Resp
  post?: Resp
  patch?: Resp[]
}): Llamada[] {
  const llamadas: Llamada[] = []
  const patches = [...(opts.patch ?? [{ status: 200, body: { ...deAna, nota_final: 4 } }])]
  const json = (status: number, body: unknown) =>
    Promise.resolve({
      ok: status >= 200 && status < 300,
      status,
      json: () => Promise.resolve(body),
      text: () => Promise.resolve(JSON.stringify(body)),
    } as Response)
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string | URL | Request, init?: RequestInit) => {
      const u = typeof url === "string" ? url : url.toString()
      const method = init?.method ?? "GET"
      const body = typeof init?.body === "string" ? JSON.parse(init.body) : null
      llamadas.push({ method, url: u, body })
      if (u.includes("/presencia")) return json(200, { otros: [] })
      if (u.includes("/correccion-ia")) return json(200, { correcciones: [] })
      if (u.includes("/ejercicios")) return json(200, [])
      if (u.includes("/api/v1/tareas-practicas/")) return json(200, tarea)
      if (u.endsWith("/calificar")) {
        const r = opts.post ?? { status: 201, body: deAna }
        return json(r.status, r.body)
      }
      if (u.endsWith("/calificacion")) {
        if (method === "PATCH") {
          const r = patches.shift() ?? { status: 200, body: deAna }
          return json(r.status, r.body)
        }
        const r = opts.getCalificacion ?? { status: 404, body: { detail: "no hay" } }
        return json(r.status, r.body)
      }
      if (u.includes(`/api/v1/entregas/${ENTREGA_ID}`)) return json(200, entregaGraded)
      return json(200, { data: [opts.entrega], meta: { cursor_next: null } })
    }),
  )
  return llamadas
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

async function abrirEntrega(opciones: { corregida?: boolean } = {}) {
  renderWithRouter(<CorreccionesView comisionId={COMISION_ID} getToken={getToken} />)
  // "Corregido" arranca cerrada (correcciones-lista-secciones).
  if (opciones.corregida) fireEvent.click(await screen.findByTestId("resumen-corregidos"))
  await waitFor(() => expect(screen.getByTestId("entrega-drill-btn")).toBeDefined())
  fireEvent.click(screen.getByTestId("entrega-drill-btn"))
}

async function publicar(nota = "4") {
  await waitFor(() => expect(screen.getByTestId("calificar-btn")).toBeDefined())
  fireEvent.change(screen.getByTestId("nota-final-input"), { target: { value: nota } })
  fireEvent.change(screen.getByTestId("feedback-input"), { target: { value: "Revisá el Si" } })
  fireEvent.click(screen.getByTestId("calificar-btn"))
  fireEvent.click(await screen.findByTestId("confirmar-publicar-btn"))
}

const escrituras = (ll: Llamada[]) =>
  ll
    .filter((l) => l.method === "POST" || l.method === "PATCH")
    .filter((l) => l.url.includes("/calific"))

const conflicto = (code: string, calificacion: unknown) => ({
  status: 409,
  body: { detail: { code, message: "x", calificacion } },
})

describe("Choque al publicar la primera nota", () => {
  it("otro docente ya corrigio esta version: muestra el aviso y no guarda", async () => {
    const ll = stubFetch({
      entrega: entregaSubmitted,
      post: conflicto("calificacion_existente", deAna),
    })
    await abrirEntrega()
    await publicar()
    const aviso = await screen.findByTestId("choque-calificacion")
    expect(aviso.textContent).toContain("ana.perez@frm.utn.edu.ar")
    expect(aviso.textContent).toContain("7")
    expect(aviso.textContent).toContain("4")
    expect(escrituras(ll).map((l) => l.method)).toEqual(["POST"])
  })

  it("'Reemplazar con mi nota' manda el PATCH con la version del 409", async () => {
    const ll = stubFetch({
      entrega: entregaSubmitted,
      post: conflicto("calificacion_existente", deAna),
    })
    await abrirEntrega()
    await publicar()
    fireEvent.click(await screen.findByTestId("choque-reemplazar-btn"))
    await waitFor(() => expect(screen.queryByTestId("choque-calificacion")).toBeNull())
    const w = escrituras(ll)
    expect(w.map((l) => l.method)).toEqual(["POST", "PATCH"])
    expect(w[1].body).toMatchObject({ nota_final: 4, expected_version: 1 })
  })

  it("'Dejar su nota' no escribe nada y cierra el aviso", async () => {
    const ll = stubFetch({
      entrega: entregaSubmitted,
      post: conflicto("calificacion_existente", deAna),
    })
    await abrirEntrega()
    await publicar()
    fireEvent.click(await screen.findByTestId("choque-dejar-btn"))
    await waitFor(() => expect(screen.queryByTestId("choque-calificacion")).toBeNull())
    expect(escrituras(ll).map((l) => l.method)).toEqual(["POST"])
  })

  it("nota vieja de una re-entrega: actualiza sin preguntar, con su version", async () => {
    const ll = stubFetch({
      entrega: entregaSubmitted,
      post: conflicto("calificacion_existente", vieja),
    })
    await abrirEntrega()
    await publicar()
    await waitFor(() => expect(escrituras(ll)).toHaveLength(2))
    expect(screen.queryByTestId("choque-calificacion")).toBeNull()
    expect(escrituras(ll)[1].body).toMatchObject({ expected_version: 1 })
  })

  it("back viejo (409 sin datos): busca la nota y decide con ella", async () => {
    const opts: Parameters<typeof stubFetch>[0] = {
      entrega: entregaSubmitted,
      post: { status: 409, body: { detail: "Esta entrega ya tiene una calificacion" } },
    }
    const ll = stubFetch(opts)
    await abrirEntrega()
    await waitFor(() => expect(screen.getByTestId("calificar-btn")).toBeDefined())
    // Al abrir no habia nota; cuando publica, Ana ya la puso.
    opts.getCalificacion = { status: 200, body: { ...deAna, id: "c", entrega_id: ENTREGA_ID } }
    await publicar()
    expect(await screen.findByTestId("choque-calificacion")).toBeDefined()
    expect(escrituras(ll).map((l) => l.method)).toEqual(["POST"])
  })
})

describe("Choque al re-calificar", () => {
  it("manda la version que cargo y, si cambio, muestra el aviso", async () => {
    const ll = stubFetch({
      entrega: entregaGraded,
      getCalificacion: { status: 200, body: { ...deAna, id: "c", entrega_id: ENTREGA_ID } },
      patch: [conflicto("calificacion_modificada", { ...deAna, nota_final: 9, version: 2 })],
    })
    await abrirEntrega({ corregida: true })
    fireEvent.click(await screen.findByTestId("reeditar-btn"))
    fireEvent.change(screen.getByTestId("nota-final-input"), { target: { value: "4" } })
    fireEvent.click(screen.getByTestId("guardar-recalificacion-btn"))
    const aviso = await screen.findByTestId("choque-calificacion")
    expect(aviso.textContent).toContain("9")
    const w = escrituras(ll)
    expect(w).toHaveLength(1)
    expect(w[0].body).toMatchObject({ nota_final: 4, expected_version: 1 })
  })
})
