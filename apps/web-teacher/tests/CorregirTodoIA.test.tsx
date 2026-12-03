// Contenido en espanol SIN tildes en los comentarios (encoding en Windows/cp1252).
/**
 * "Corregir todo con IA" y el lote que va una entrega por delante
 * (change corregir-todo-ia). Un caso por escenario de la spec delta
 * `correccion-asistida-por-entrega`.
 *
 * El backend falso cobra como el de verdad: cada POST con `confirmado: true`
 * gasta uno de cuota y responde 429 cuando no queda; la vista previa no gasta.
 * Lo que se afirma son los POST confirmados que salieron: eso es lo que cuesta.
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { CorregirTodoIA } from "../src/components/CorregirTodoIA"
import { MAX_EN_VUELO, useColaCorreccionIA } from "../src/hooks/useColaCorreccionIA"
import type { CorreccionIA } from "../src/lib/api"
import { CorreccionesView } from "../src/views/CorreccionesView"
import { renderWithRouter } from "./_mocks"

const getToken = () => Promise.resolve("dev-token")
const espera = (ms: number) => new Promise((r) => setTimeout(r, ms))

type Config = "ok" | "ya" | { status: number; detail: string }

interface Backend {
  /** Cada POST confirmado que salio, en orden: entrega y ejercicio. */
  confirmados: { entregaId: string; orden: number }[]
  /** Si es false, las correcciones se quedan en `pending` (para el tope de 3). */
  avanzar: boolean
}

function correccion(entregaId: string, orden: number, estado: CorreccionIA["estado"]) {
  return {
    id: `c-${entregaId}-${orden}`,
    entrega_id: entregaId,
    tp_ejercicio_id: null,
    orden,
    estado,
    rubrica_id: "nativa:x",
    nota_100: estado === "done" ? 90 : null,
    desglose: [],
    tests_snapshot: {},
    artefacto_sha256: "sha",
    error_code: null,
    error_detail: null,
    es_infraestructura: false,
    external_correccion_id: null,
    tiene_pdf: false,
    created_at: "2026-12-01T10:00:00Z",
    finished_at: null,
  } as CorreccionIA
}

const json = (status: number, body: unknown) =>
  Promise.resolve({
    ok: status >= 200 && status < 300,
    status,
    json: () => Promise.resolve(body),
    text: () => Promise.resolve(JSON.stringify(body)),
  } as Response)

/**
 * Atiende `/correccion-ia`. `config[orden]` dice como responde la vista previa
 * y el disparo de ese ejercicio; `cuota` es lo que queda; `cuotaPrevia` es lo
 * que informa la vista previa (por defecto, la cuota real). Devuelve `null`
 * para que el que llama atienda el resto de las URLs.
 */
function backendIA(opts: {
  config?: Record<number, Config>
  cuota: number
  cuotaPrevia?: number
}): { b: Backend; atender: (u: string, init?: RequestInit) => Promise<Response> | null } {
  const b: Backend = { confirmados: [], avanzar: true }
  let cuota = opts.cuota
  const vivas = new Map<string, CorreccionIA>()
  const atender = (u: string, init?: RequestInit) => {
    const m = u.match(/\/api\/v1\/entregas\/([^/]+)\/correccion-ia$/)
    if (!m) return null
    const entregaId = m[1] as string
    if ((init?.method ?? "GET") === "GET") {
      const deEsta = [...vivas.values()].filter((c) => c.entrega_id === entregaId)
      // Cada consulta avanza un paso: pending -> running -> done.
      if (b.avanzar) {
        for (const c of deEsta) {
          const sig = c.estado === "pending" ? "running" : c.estado === "running" ? "done" : null
          if (sig) vivas.set(c.id, correccion(entregaId, c.orden, sig))
        }
      }
      return json(200, {
        correcciones: [...vivas.values()].filter((c) => c.entrega_id === entregaId),
      })
    }
    const body = JSON.parse(String(init?.body)) as { ejercicio_orden: number; confirmado: boolean }
    const cfg = opts.config?.[body.ejercicio_orden] ?? "ok"
    if (typeof cfg === "object") return json(cfg.status, { detail: cfg.detail })
    if (!body.confirmado) {
      return json(200, {
        orden: body.ejercicio_orden,
        ejercicio_titulo: `Ejercicio ${body.ejercicio_orden}`,
        rubrica_id: "nativa:x",
        rubrica_estado: "sincronizado",
        rubrica_simulada: false,
        n_test_cases: 2,
        codigo_bytes: 300,
        ya_corregido: cfg === "ya",
        cuota_restante: opts.cuotaPrevia ?? cuota,
      })
    }
    b.confirmados.push({ entregaId, orden: body.ejercicio_orden })
    if (cuota <= 0) return json(429, { detail: "Llegaste a las 100 correcciones." })
    cuota -= 1
    const c = correccion(entregaId, body.ejercicio_orden, "pending")
    vivas.set(c.id, c)
    return json(202, c)
  }
  return { b, atender }
}

function Harness({
  ordenes,
  correcciones = [],
}: {
  ordenes: number[]
  correcciones?: CorreccionIA[]
}) {
  const cola = useColaCorreccionIA(getToken, { pollMs: 15 })
  return (
    <CorregirTodoIA
      entregaId="E1"
      ordenes={ordenes}
      tituloDe={(o) => `Titulo ${o}`}
      correcciones={correcciones}
      cola={cola}
      getToken={getToken}
    />
  )
}

function montar(
  ordenes: number[],
  opts: Parameters<typeof backendIA>[0],
  correcciones: CorreccionIA[] = [],
) {
  const { b, atender } = backendIA(opts)
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string | URL | Request, init?: RequestInit) => {
      const u = typeof url === "string" ? url : url.toString()
      return atender(u, init) ?? json(404, { detail: "no" })
    }),
  )
  render(<Harness ordenes={ordenes} correcciones={correcciones} />)
  return b
}

const ordenesDe = (b: Backend) => b.confirmados.map((c) => c.orden).sort((x, y) => x - y)

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe("Corregir todos los ejercicios de una entrega con una confirmacion", () => {
  const casoDelSpec = () =>
    montar(
      [1, 2, 3, 4],
      {
        cuota: 88,
        config: {
          1: "ya",
          3: { status: 422, detail: "El alumno no entrego codigo en este ejercicio." },
        },
      },
      [correccion("E1", 1, "done")],
    )

  it("vista previa consolidada antes de gastar", async () => {
    const b = casoDelSpec()
    fireEvent.click(screen.getByTestId("corregir-todo-btn"))
    const previa = await screen.findByTestId("corregir-todo-previa")
    const tipo = (o: number) => within(previa).getByTestId(`previa-ej-${o}`).dataset.tipo
    expect([tipo(1), tipo(2), tipo(3), tipo(4)]).toEqual([
      "omite",
      "corrige",
      "no_se_puede",
      "corrige",
    ])
    expect(within(previa).getByTestId("previa-ej-3").textContent).toContain(
      "El alumno no entrego codigo en este ejercicio.",
    )
    expect(within(previa).getByTestId("previa-gasto").textContent).toBe("2")
    expect(within(previa).getByTestId("previa-cuota").textContent).toBe("88")
    expect(b.confirmados).toEqual([])
  })

  it("confirmar dispara solo los que se corrigen", async () => {
    const b = casoDelSpec()
    fireEvent.click(screen.getByTestId("corregir-todo-btn"))
    const confirmar = await screen.findByTestId("corregir-todo-confirmar")
    expect(confirmar.textContent).toBe("Corregir 2 ejercicios")
    fireEvent.click(confirmar)
    await waitFor(() => expect(b.confirmados.length).toBe(2))
    await espera(100)
    expect(ordenesDe(b)).toEqual([2, 4])
    // El rechazo de la vista previa sigue a la vista, con su motivo.
    const ej3 = screen.getByTestId("ia-estado-3").textContent ?? ""
    expect(ej3).toContain("No se puede")
    expect(ej3).toContain("El alumno no entrego codigo en este ejercicio.")
  })

  it("la cuota no alcanza: 'Corregir los primeros 2' y salen el 1 y el 2", async () => {
    const b = montar([1, 2, 3, 4, 5], { cuota: 2 })
    fireEvent.click(screen.getByTestId("corregir-todo-btn"))
    const confirmar = await screen.findByTestId("corregir-todo-confirmar")
    expect(confirmar.textContent).toBe("Corregir los primeros 2")
    expect(screen.getByTestId("previa-ej-3").dataset.tipo).toBe("sin_cuota")
    fireEvent.click(confirmar)
    await waitFor(() => expect(b.confirmados.length).toBe(2))
    await espera(100)
    expect(ordenesDe(b)).toEqual([1, 2])
  })

  it("cancelar no gasta nada", async () => {
    const b = montar([1, 2], { cuota: 50 })
    fireEvent.click(screen.getByTestId("corregir-todo-btn"))
    await screen.findByTestId("corregir-todo-previa")
    fireEvent.click(screen.getByText("Cancelar"))
    await espera(80)
    expect(b.confirmados).toEqual([])
  })
})

describe("Nunca mas de tres correcciones en vuelo por pestana", () => {
  it("con 5 ejercicios salen 3, y el cuarto recien cuando uno termina", async () => {
    expect(MAX_EN_VUELO).toBe(3)
    const b = montar([1, 2, 3, 4, 5], { cuota: 100 })
    b.avanzar = false
    fireEvent.click(screen.getByTestId("corregir-todo-btn"))
    fireEvent.click(await screen.findByTestId("corregir-todo-confirmar"))
    await waitFor(() => expect(b.confirmados.length).toBe(3))
    // Con las 3 en `pending`, aunque pasen varias consultas, no sale otra.
    await espera(150)
    expect(b.confirmados.length).toBe(3)
    b.avanzar = true
    await waitFor(() => expect(b.confirmados.length).toBe(5))
    expect(ordenesDe(b)).toEqual([1, 2, 3, 4, 5])
  })
})

describe("Los resultados se ven sin desplegar los ejercicios", () => {
  it("el estado de cada ejercicio llega solo hasta 'Listo'", async () => {
    montar([1, 2], { cuota: 100 })
    fireEvent.click(screen.getByTestId("corregir-todo-btn"))
    fireEvent.click(await screen.findByTestId("corregir-todo-confirmar"))
    expect(await screen.findByTestId("corregir-todo-progreso")).toBeDefined()
    await waitFor(() => {
      expect(screen.getByTestId("ia-estado-1").textContent).toContain("Listo · 9/10")
      expect(screen.getByTestId("ia-estado-2").textContent).toContain("Listo · 9/10")
    })
    // Terminado todo, vuelve el boton.
    expect(screen.getByTestId("corregir-todo-btn")).toBeDefined()
  })

  it("un 429 frena la cola y lo que esperaba queda 'Sin cuota'", async () => {
    // La vista previa dice que alcanza, pero el servidor se queda sin cuota
    // en el segundo (otro uso en paralelo, por ejemplo).
    const b = montar([1, 2, 3, 4], { cuota: 1, cuotaPrevia: 10 })
    b.avanzar = false
    fireEvent.click(screen.getByTestId("corregir-todo-btn"))
    fireEvent.click(await screen.findByTestId("corregir-todo-confirmar"))
    expect(await screen.findByText(/Se termin. tu cuota de correcciones de hoy/)).toBeDefined()
    await espera(100)
    // Salieron 3 (el tope), uno paso y dos volvieron 429. El cuarto no salio.
    expect(b.confirmados.length).toBe(3)
    expect(screen.getByTestId("ia-estado-4").textContent).toContain("Sin cuota")
  })
})

// ─── Lote ─────────────────────────────────────────────────────────────

const COM = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
const TP = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"

function entregaLote(i: number) {
  return {
    id: `L${i}`,
    tenant_id: "t1",
    tarea_practica_id: TP,
    comision_id: COM,
    student_pseudonym: `b1b1b1b1-0001-0001-0001-00000000000${i}`,
    estado: "submitted",
    ejercicio_estados: [1, 2].map((orden) => ({
      orden,
      completado: true,
      episode_id: null,
      ejercicio_id: null,
      completed_at: null,
    })),
    submitted_at: `2026-11-2${i}T10:00:00Z`,
    created_at: "2026-11-01T10:00:00Z",
    updated_at: "2026-11-01T10:00:00Z",
    es_reentrega: false,
    nota_final: null,
    graded_at: null,
    tarea_codigo: "TP-03",
    tarea_titulo: "Estructuras repetitivas",
    artefacto_sha256: null,
    legacy: false,
  }
}

const tarea = {
  id: TP,
  tenant_id: "t1",
  comision_id: COM,
  codigo: "TP-03",
  titulo: "Estructuras repetitivas",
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

async function abrirLote(cuota: number) {
  const entregas = [1, 2, 3, 4].map(entregaLote)
  const { b, atender } = backendIA({ cuota })
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string | URL | Request, init?: RequestInit) => {
      const u = typeof url === "string" ? url : url.toString()
      const ia = atender(u, init)
      if (ia) return ia
      if (u.includes("/entregas/conteos")) return json(200, { submitted: entregas.length })
      if (u.endsWith("/calificacion")) return json(404, { detail: "no hay" })
      if (u.includes("/ejercicios")) return json(200, [])
      if (u.includes("/api/v1/tareas-practicas/")) return json(200, tarea)
      const una = u.match(/\/api\/v1\/entregas\/(L\d)(\?|$)/)
      if (una)
        return json(
          200,
          entregas.find((e) => e.id === una[1]),
        )
      if (u.startsWith("/api/v1/entregas?")) {
        const estado = new URL(u, "http://x").searchParams.get("estado")
        return json(200, {
          data: estado === "submitted" ? entregas : [],
          meta: { cursor_next: null },
        })
      }
      return json(200, { data: [], meta: { cursor_next: null } })
    }),
  )
  renderWithRouter(<CorreccionesView comisionId={COM} getToken={getToken} />)
  fireEvent.click(await screen.findByTestId("corregir-en-lote-btn"))
  await screen.findByTestId("batch-grading-view")
  return b
}

describe("El lote corrige con IA una entrega por delante", () => {
  it("arranca apagado y prenderlo muestra antes el costo de la cola", async () => {
    const b = await abrirLote(86)
    const sw = screen.getByTestId("lote-ia-switch")
    expect(sw.getAttribute("aria-checked")).toBe("false")
    fireEvent.click(sw)
    const previa = await screen.findByTestId("lote-ia-previa")
    expect(within(previa).getByTestId("lote-ia-ejercicios").textContent).toBe("8")
    expect(within(previa).getByTestId("lote-ia-cuota").textContent).toBe("86")
    expect(b.confirmados).toEqual([])
  })

  it("una entrega por delante: solo la 1 y la 2, nunca la 3", async () => {
    const b = await abrirLote(86)
    b.avanzar = false
    fireEvent.click(screen.getByTestId("lote-ia-switch"))
    fireEvent.click(await screen.findByTestId("lote-ia-prender"))
    // L1 tiene 2 ejercicios y salen; con lugar libre, entra L2 (sale 1, tope 3).
    await waitFor(() => expect(b.confirmados.length).toBe(3))
    await espera(200)
    const entregasQueSalieron = new Set(b.confirmados.map((c) => c.entregaId))
    expect([...entregasQueSalieron].sort()).toEqual(["L1", "L2"])
    // Las de L1 salieron antes que cualquiera de L2.
    expect(b.confirmados.slice(0, 2).every((c) => c.entregaId === "L1")).toBe(true)
  })

  it("apagar y volver a prender retoma lo que habia quedado esperando, sin repetir", async () => {
    const b = await abrirLote(86)
    b.avanzar = false
    fireEvent.click(screen.getByTestId("lote-ia-switch"))
    fireEvent.click(await screen.findByTestId("lote-ia-prender"))
    // Salen L1:1, L1:2 y L2:1; L2:2 queda esperando (tope 3).
    await waitFor(() => expect(b.confirmados.length).toBe(3))
    // Apagar descarta lo que esperaba (L2:2).
    fireEvent.click(screen.getByTestId("lote-ia-switch"))
    await espera(50)
    // Volver a prender: L2:2 tiene que salir cuando se libere un lugar (el
    // lote consulta cada 3 s, por eso las esperas largas). Lo que ya salio, no
    // otra vez.
    b.avanzar = true
    fireEvent.click(screen.getByTestId("lote-ia-switch"))
    fireEvent.click(await screen.findByTestId("lote-ia-prender"))
    await waitFor(
      () => expect(b.confirmados.some((c) => c.entregaId === "L2" && c.orden === 2)).toBe(true),
      { timeout: 10000 },
    )
    await espera(200)
    const claves = b.confirmados.map((c) => `${c.entregaId}:${c.orden}`)
    expect(claves.length).toBe(new Set(claves).size)
  }, 15000)

  it("se acaba la cuota: se apaga y avisa, y no salen mas pedidos", async () => {
    const b = await abrirLote(2)
    fireEvent.click(screen.getByTestId("lote-ia-switch"))
    fireEvent.click(await screen.findByTestId("lote-ia-prender"))
    expect(await screen.findByTestId("lote-ia-sin-cuota")).toBeDefined()
    expect(screen.getByTestId("lote-ia-switch").getAttribute("aria-checked")).toBe("false")
    const hasta = b.confirmados.length
    await espera(200)
    expect(b.confirmados.length).toBe(hasta)
    expect(b.confirmados.some((c) => c.entregaId === "L3")).toBe(false)
  })
})
