/**
 * Aceptación HU-089, lado alumno (orquestador, antes de construir; el
 * constructor no la modifica). El lado servidor está en
 * `apps/evaluation-service/tests/hu089/` y `apps/tutor-service/tests/hu089/`.
 *
 * HU-085 bloqueaba los TP sin la declaración «¿Estás listo para el TP?» sólo
 * en el campus. Con la URL directa (`/materia/<materia>?tareaId=<tp>`) el
 * alumno creaba la entrega y el TP quedaba «empezado» para siempre. Ahora el
 * servidor responde 403 con
 *   `{"detail": {"code": "declaracion_pendiente", "unidad_id": "<uuid>",
 *                "message": "<MENSAJE>"}}`
 * al crear la entrega (POST /api/v1/entregas, TP con ejercicios: lo dispara
 * `ExerciseListView` al montar) y al abrir el episodio (POST /api/v1/episodes,
 * TP monolítico). La página del TP tiene que mostrarlo bien.
 *
 * DISEÑO PEDIDO
 * -------------
 * - `src/lib/api.ts`: `ApiError` conserva también el `code` y la `unidad_id`
 *   cuando el `detail` del servidor es un objeto (hoy sólo guarda `detail` si
 *   es string). `createOrGetEntrega` tira `ApiError` (hoy tira un `Error`).
 * - En `/materia/$id?tareaId=`, ante ese 403 (venga de crear la entrega o de
 *   abrir el episodio) se muestra el aviso «Antes de empezar, completá «¿Estás
 *   listo para el TP?» en la Introducción de la unidad.» con un link a la
 *   unidad: `/curso/<comision_id>/unidad/<unidad_id>` (con o sin
 *   `?pestana=introduccion`, que es la pestaña por defecto). No el «No pudimos
 *   cargar la entrega.» ni el «no tenés permiso».
 * - Cualquier otro 403 se muestra como hoy.
 *
 * C05  TP con ejercicios: el 403 de crear la entrega muestra el aviso con el
 *      link a la Introducción de la unidad.
 * C05b TP monolítico: el 403 de abrir el episodio muestra lo mismo.
 * N04  Otro 403 (permiso) NO muestra el aviso de la declaración.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { RouterProvider, createMemoryHistory, createRouter } from "@tanstack/react-router"
import { cleanup, render, screen, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const COM = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
const MAT = "99999999-9999-9999-9999-999999999999"
const TP = "77777777-7777-7777-7777-777777777777"
const U1 = "11111111-1111-1111-1111-111111111111"

const AVISO =
  "Antes de empezar, completá «¿Estás listo para el TP?» en la Introducción de la unidad."

const DECLARACION_PENDIENTE = {
  detail: { code: "declaracion_pendiente", unidad_id: U1, message: AVISO },
}
const SIN_PERMISO = { detail: "Permiso denegado: create sobre entrega" }

const materia = {
  materia_id: MAT,
  codigo: "P1",
  nombre: "Programación 1",
  comision_id: COM,
  comision_codigo: "A",
  comision_nombre: "A",
  horario_resumen: null,
  periodo_id: "p",
  periodo_codigo: "2027-1",
  inscripcion_id: "i",
  fecha_inscripcion: "2027-03-01",
}

const tarea = {
  id: TP,
  comision_id: COM,
  codigo: "COND-2027",
  titulo: "Condicionales 2027",
  enunciado: "x",
  fecha_inicio: null,
  fecha_fin: null,
  estado: "published",
  unidad_id: U1,
  version: 1,
  language: "python",
}

const ejercicioTp = (orden: number, titulo: string) => ({
  id: `p${orden}`,
  tarea_practica_id: TP,
  ejercicio_id: `x${orden}`,
  orden,
  peso_en_tp: "0.5",
  ejercicio: {
    id: `x${orden}`,
    titulo,
    enunciado_md: "x",
    inicial_codigo: null,
    test_cases: [],
    tags: [],
    language: "python",
    unidad_tematica: null,
    dificultad: null,
  },
})

interface Escenario {
  conEjercicios: boolean
  postEntrega?: { status: number; body: unknown }
  postEpisodio?: { status: number; body: unknown }
}

function respuesta(status: number, body: unknown): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
    text: async () => JSON.stringify(body),
  } as Response
}

function datos(esc: Escenario) {
  const posts: string[] = []
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString()
      const metodo = (init?.method ?? "GET").toUpperCase()
      if (metodo === "POST") posts.push(url)
      if (url.includes("/api/v1/materias/mias")) return respuesta(200, { data: [materia] })
      if (url.includes(`/api/v1/tareas-practicas/${TP}/ejercicios`))
        return respuesta(
          200,
          esc.conEjercicios ? [ejercicioTp(1, "Mayor de dos"), ejercicioTp(2, "Par o impar")] : [],
        )
      if (url.includes(`/api/v1/tareas-practicas/${TP}`)) return respuesta(200, tarea)
      if (url.includes("/api/v1/tareas-practicas"))
        return respuesta(200, { data: [tarea], meta: { cursor_next: null } })
      if (url.includes("/api/v1/entregas") && metodo === "POST") {
        const r = esc.postEntrega ?? { status: 201, body: {} }
        return respuesta(r.status, r.body)
      }
      if (url.includes("/api/v1/entregas"))
        return respuesta(200, { data: [], meta: { cursor_next: null } })
      if (url.includes("/api/v1/episodes") && metodo === "POST") {
        const r = esc.postEpisodio ?? { status: 201, body: { episode_id: "ep" } }
        return respuesta(r.status, r.body)
      }
      if (url.includes("/api/v1/analytics/student/me/episodes"))
        return respuesta(200, { episodes: [] })
      if (url.includes("/config-hashes"))
        return respuesta(200, {
          comision_id: COM,
          curso_config_hash: "c".repeat(64),
          classifier_config_hash: "d".repeat(64),
        })
      return respuesta(200, { data: [], meta: { cursor_next: null } })
    }),
  )
  return posts
}

async function montar(inicial: string) {
  vi.resetModules()
  vi.stubEnv("VITE_CLERK_PUBLISHABLE_KEY", "")
  const { routeTree } = await import("../../src/routeTree.gen")
  const { ConfirmProvider } = await import("@platform/ui")
  const router = createRouter({
    routeTree,
    history: createMemoryHistory({ initialEntries: [inicial] }),
    context: { getToken: async () => null },
  })
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <ConfirmProvider>
        <RouterProvider router={router} />
      </ConfirmProvider>
    </QueryClientProvider>,
  )
  return router
}

const LINK_UNIDAD = new RegExp(`^/curso/${COM}/unidad/${U1}(\\?pestana=introduccion)?$`)

function linksALaUnidad(): HTMLAnchorElement[] {
  return Array.from(document.querySelectorAll("a")).filter((a) =>
    LINK_UNIDAD.test(a.getAttribute("href") ?? ""),
  )
}

async function esperarAviso() {
  await waitFor(() => expect(document.body.textContent ?? "").toContain(AVISO), {
    timeout: 4000,
  })
}

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn()
  window.sessionStorage.clear()
  window.localStorage.setItem("onboarding-alumno-visto", "1")
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
  window.localStorage.clear()
})

describe("HU-089 · la página del TP ante el 403 «declaracion_pendiente»", () => {
  it("C05 · TP con ejercicios: crear la entrega rechazada muestra el aviso con link a la unidad", async () => {
    const posts = datos({
      conEjercicios: true,
      postEntrega: { status: 403, body: DECLARACION_PENDIENTE },
    })
    await montar(`/materia/${MAT}?tareaId=${TP}`)
    await esperarAviso()
    expect(posts.some((u) => u.includes("/api/v1/entregas"))).toBe(true)
    expect(linksALaUnidad().length).toBeGreaterThan(0)
    expect(screen.queryByText(/No pudimos cargar la entrega/)).toBeNull()
  }, 15000)

  it("C05b · TP monolítico: abrir el episodio rechazado muestra el aviso con link a la unidad", async () => {
    const posts = datos({
      conEjercicios: false,
      postEpisodio: { status: 403, body: DECLARACION_PENDIENTE },
    })
    await montar(`/materia/${MAT}?tareaId=${TP}`)
    await esperarAviso()
    expect(posts.some((u) => u.includes("/api/v1/episodes"))).toBe(true)
    expect(linksALaUnidad().length).toBeGreaterThan(0)
    expect(document.body.textContent ?? "").not.toMatch(/no tenés permiso/i)
  }, 15000)

  it("N04 · otro 403 al crear la entrega no muestra el aviso de la declaración", async () => {
    const posts = datos({
      conEjercicios: true,
      postEntrega: { status: 403, body: SIN_PERMISO },
    })
    await montar(`/materia/${MAT}?tareaId=${TP}`)
    expect(
      await screen.findByText(/No pudimos cargar la entrega/, {}, { timeout: 4000 }),
    ).toBeTruthy()
    expect(posts.some((u) => u.includes("/api/v1/entregas"))).toBe(true)
    expect(document.body.textContent ?? "").not.toContain("¿Estás listo para el TP?")
    expect(linksALaUnidad()).toHaveLength(0)
  }, 15000)

  it("N04b · otro 403 al abrir el episodio sigue diciendo lo de siempre", async () => {
    datos({
      conEjercicios: false,
      postEpisodio: { status: 403, body: { detail: "Tarea práctica de otro tenant" } },
    })
    await montar(`/materia/${MAT}?tareaId=${TP}`)
    await waitFor(
      () => expect(document.body.textContent ?? "").toMatch(/no tenés permiso para abrirlo/i),
      { timeout: 4000 },
    )
    expect(document.body.textContent ?? "").not.toContain("¿Estás listo para el TP?")
  }, 15000)
})
