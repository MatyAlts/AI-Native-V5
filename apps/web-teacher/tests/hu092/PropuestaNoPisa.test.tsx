/**
 * Aceptación HU-092 (orquestador, antes de construir; el constructor no la
 * modifica). Nivel S.
 *
 * Contexto: HU-088 hizo que «Corregir con IA» precargue la «Devolución para
 * el alumno» con una propuesta de la IA, y agregó el botón «Proponer con la
 * IA» / «Volver a proponer». En producción (04/12/2026) se vieron dos cosas:
 *
 *   1. En «Re-calificar» de una entrega que ya tenía una devolución escrita por
 *      el docente, «Proponer con la IA» la REEMPLAZA sin preguntar. El docente
 *      pierde lo que escribió.
 *   2. Si la IA corrigió 1 de 3 ejercicios, la propuesta habla como si fuera
 *      el TP entero, y el docente no tiene cómo saberlo.
 *
 * Objetivo observable: el docente nunca pierde lo que escribió sin
 * confirmarlo, y sabe sobre qué ejercicios habla la propuesta.
 *
 * Esto es de la pantalla: el prompt de la IA NO se toca (cambiarlo exige
 * versión nueva en governance).
 *
 * DISEÑO PEDIDO
 * -------------
 * - En `CorreccionesView` (formulario de calificación), el botón
 *   `data-testid="volver-a-proponer-btn"` («Proponer con la IA» / «Volver a
 *   proponer») decide ANTES de pedir:
 *     · si el campo `feedback-input` está vacío (o sólo espacios), o es
 *       exactamente la última propuesta que trajo la IA sin tocar, pide y
 *       reemplaza directo, como hoy;
 *     · si no, abre el diálogo de confirmación PROPIO de la app (`useConfirm`
 *       de `@platform/ui`, que monta un `role="dialog"`), nunca
 *       `window.confirm`. El mensaje dice que se va a reemplazar lo escrito
 *       (contiene «reemplaz»), el botón de confirmar se llama «Reemplazar» y el
 *       de cancelar «Cancelar».
 *     · Cancelar: no hay POST a `/devolucion-propuesta` y el texto queda igual.
 *     · Reemplazar: recién ahí se hace el POST y el campo toma la propuesta.
 * - Dentro de `data-testid="devolucion-propuesta"` (junto a la propuesta), si
 *   hay ejercicios del TP sin corrección de la IA terminada, se ve el texto
 *   exacto «La IA corrigió X de Y ejercicios: la propuesta habla solo de
 *   esos.», con X = ejercicios DISTINTOS (por `orden`) con al menos una
 *   corrección `estado: "done"` e Y = cantidad de ejercicios del TP
 *   (`/tareas-practicas/{id}/ejercicios`). Dos correcciones del mismo
 *   ejercicio cuentan una vez; una corrección con error no cuenta. Si la IA
 *   corrigió todos, el aviso no aparece.
 * - La precarga automática de HU-088 queda igual: al abrir una entrega sin
 *   calificar con una corrección terminada y el campo vacío, se pide sola y
 *   sin diálogo; en una entrega ya calificada no se pide nada sola y la
 *   devolución guardada queda como está.
 *
 * CRITERIOS
 * ---------
 * C01  Con texto escrito por el docente (en «Re-calificar», o una propuesta
 *      que el docente editó), el botón abre el diálogo propio de la app antes
 *      de pedir: no hay POST todavía y no se llama a window.confirm.
 * C02  Cancelar en el diálogo: el texto queda igual y no se pide nada a la IA.
 * C03  Reemplazar en el diálogo: se hace el pedido y el campo toma la propuesta.
 * C04  Con ejercicios del TP sin corrección de la IA, junto a la propuesta se
 *      ve «La IA corrigió X de Y ejercicios: la propuesta habla solo de esos.»
 * N01  Con el campo vacío, o con la propuesta tal cual vino, no pide confirmar.
 * N02  La precarga automática de HU-088 sigue igual (sin diálogo) y nunca pisa
 *      una devolución ya guardada (ni al abrir ni al entrar a «Re-calificar»).
 * N03  Si la IA corrigió todos los ejercicios, el aviso de C04 no aparece; y
 *      el conteo no infla X con correcciones repetidas ni con las que fallaron.
 *
 * N02 es una guarda de regresión: pasa hoy y tiene que seguir pasando.
 */
import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { CorreccionesView } from "../../src/views/CorreccionesView"
import { renderWithRouter, setupFetchMock } from "../_mocks"

const COMISION_ID = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
const TAREA_ID = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
const ENTREGA_ID = "cccccccc-cccc-cccc-cccc-cccccccccccc"

const GUARDADA = "Lo escribí yo: muy bien el Si, ojo con el caso del cero."

function entrega(estado: "submitted" | "graded", ordenes: number[]) {
  return {
    id: ENTREGA_ID,
    tenant_id: "t1",
    tarea_practica_id: TAREA_ID,
    comision_id: COMISION_ID,
    student_pseudonym: "b1b1b1b1-0001-0001-0001-000000000001",
    estado,
    ejercicio_estados: ordenes.map((orden) => ({
      orden,
      completado: true,
      episode_id: `ep-${orden}`,
      completado_at: "2026-05-06T11:00:00Z",
    })),
    submitted_at: "2026-05-06T12:00:00Z",
    created_at: "2026-05-06T10:00:00Z",
    updated_at: "2026-05-06T12:00:00Z",
  }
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

function tpEj(orden: number) {
  return {
    id: `tpej-${orden}`,
    tarea_practica_id: TAREA_ID,
    ejercicio_id: `ej-${orden}`,
    orden,
    peso_en_tp: "1.00",
    ejercicio: {
      id: `ej-${orden}`,
      titulo: `Ejercicio ${orden}`,
      rubrica: { criterios: [{ nombre: "Salida", descripcion: "", puntaje_max: "5" }] },
    },
  }
}

function correccion(
  orden: number,
  estado: "done" | "error",
  id = `corr-${orden}-${estado}`,
  created_at = "2026-12-03T12:00:00Z",
) {
  return {
    id,
    entrega_id: ENTREGA_ID,
    tp_ejercicio_id: `tpej-${orden}`,
    orden,
    estado,
    rubrica_id: "nativa:v1",
    nota_100: estado === "done" ? 60 : null,
    desglose:
      estado === "done"
        ? [{ nombre: "Salida", puntaje: 3, puntaje_max: 5, justificacion: "No contempla el cero." }]
        : [],
    tests_snapshot: {},
    artefacto_sha256: "a".repeat(64),
    error_code: estado === "error" ? "timeout" : null,
    error_detail: null,
    created_at,
  }
}

const calificacionGuardada = {
  id: "calif-1",
  entrega_id: ENTREGA_ID,
  nota_final: 7,
  feedback_general: GUARDADA,
  detalle_criterios: [],
  graded_at: "2026-12-03T13:00:00Z",
  graded_by: "docente-1",
}

const getToken = () => Promise.resolve("dev-token")

interface Escenario {
  estado: "submitted" | "graded"
  ordenes: number[]
  correcciones: unknown[]
  textos: string[]
}

function montar({ estado, ordenes, correcciones, textos }: Escenario) {
  const pedidos: { url: string; method: string }[] = []
  let n = 0
  const ent = entrega(estado, ordenes)
  setupFetchMock({
    // Lo específico arriba: "/api/v1/entregas" matchea todo por `includes`.
    "/devolucion-propuesta": () => ({ texto: textos[Math.min(n++, textos.length - 1)] }),
    "/calificacion": () => calificacionGuardada,
    "/correccion-ia": () => ({ correcciones }),
    "/ejercicios": () => ordenes.map(tpEj),
    [`/api/v1/entregas/${ENTREGA_ID}`]: () => ent,
    "/api/v1/entregas": () => ({ data: [ent], meta: { cursor_next: null } }),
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
  // Las calificadas viven en la sección «Corregido», que arranca cerrada.
  const corregidos = screen.queryByTestId("resumen-corregidos")
  if (corregidos) fireEvent.click(corregidos)
  else {
    await waitFor(() =>
      expect(
        screen.queryByTestId("entrega-drill-btn") ?? screen.queryByTestId("resumen-corregidos"),
      ).not.toBeNull(),
    )
    const tarde = screen.queryByTestId("resumen-corregidos")
    if (tarde && !screen.queryByTestId("entrega-drill-btn")) fireEvent.click(tarde)
  }
  await waitFor(() => expect(screen.getByTestId("entrega-drill-btn")).toBeDefined())
  fireEvent.click(screen.getByTestId("entrega-drill-btn"))
}

async function abrirYRecalificar() {
  await abrirEntrega()
  await waitFor(() => expect(campo().value).toBe(GUARDADA), { timeout: 4000 })
  fireEvent.click(await screen.findByTestId("reeditar-btn"))
  await waitFor(() => expect(screen.getByTestId("volver-a-proponer-btn")).toBeDefined())
}

function campo(): HTMLTextAreaElement {
  return screen.getByTestId("feedback-input") as HTMLTextAreaElement
}

function botonProponer(): HTMLElement {
  return screen.getByTestId("volver-a-proponer-btn")
}

const propuestas = (p: { url: string; method: string }[]) =>
  p.filter((x) => x.method === "POST" && x.url.includes("/devolucion-propuesta"))

/** Margen para que un pedido o un diálogo de más, si los hubiera, aparezcan. */
const margen = () => new Promise((r) => setTimeout(r, 300))

const AVISO_RE = /La IA corrigió (\d+) de (\d+) ejercicios: la propuesta habla solo de esos\./

let confirmSpy: ReturnType<typeof vi.spyOn>

beforeEach(() => {
  // Si alguien usa el confirm nativo, que "acepte": así un window.confirm no
  // queda escondido detrás de un reemplazo que igual ocurre.
  confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true)
})

afterEach(() => {
  cleanup()
  confirmSpy.mockRestore()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe("HU-092 · la propuesta de la IA no pisa lo que escribió el docente", () => {
  it("C01 · en Re-calificar con devolución guardada, proponer abre el diálogo propio y no pide nada todavía", async () => {
    const pedidos = montar({
      estado: "graded",
      ordenes: [1],
      correcciones: [correccion(1, "done")],
      textos: ["Propuesta nueva de la IA."],
    })
    await abrirYRecalificar()
    fireEvent.click(botonProponer())

    const dialogo = await screen.findByRole("dialog")
    expect(dialogo.textContent ?? "").toMatch(/reemplaz/i)
    expect(within(dialogo).getByRole("button", { name: "Reemplazar" })).toBeDefined()
    expect(within(dialogo).getByRole("button", { name: "Cancelar" })).toBeDefined()
    expect(confirmSpy).not.toHaveBeenCalled()
    await margen()
    expect(propuestas(pedidos)).toHaveLength(0)
    expect(campo().value).toBe(GUARDADA)
  })

  it("C01 · también con una propuesta que el docente editó", async () => {
    const pedidos = montar({
      estado: "submitted",
      ordenes: [1],
      correcciones: [correccion(1, "done")],
      textos: ["Primera propuesta.", "Segunda propuesta."],
    })
    await abrirEntrega()
    await waitFor(() => expect(campo().value).toBe("Primera propuesta."), { timeout: 4000 })
    fireEvent.change(campo(), { target: { value: "Primera propuesta. Y le agrego lo mío." } })
    fireEvent.click(botonProponer())

    await screen.findByRole("dialog")
    expect(confirmSpy).not.toHaveBeenCalled()
    await margen()
    expect(propuestas(pedidos)).toHaveLength(1) // sólo la automática
    expect(campo().value).toBe("Primera propuesta. Y le agrego lo mío.")
  })

  it("C02 · cancelar deja el texto igual y no pide nada a la IA", async () => {
    const pedidos = montar({
      estado: "graded",
      ordenes: [1],
      correcciones: [correccion(1, "done")],
      textos: ["Propuesta nueva de la IA."],
    })
    await abrirYRecalificar()
    fireEvent.click(botonProponer())
    const dialogo = await screen.findByRole("dialog")
    fireEvent.click(within(dialogo).getByRole("button", { name: "Cancelar" }))

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull())
    await margen()
    expect(propuestas(pedidos)).toHaveLength(0)
    expect(campo().value).toBe(GUARDADA)
    expect(confirmSpy).not.toHaveBeenCalled()
  })

  it("C03 · confirmar reemplaza por la propuesta", async () => {
    const pedidos = montar({
      estado: "graded",
      ordenes: [1],
      correcciones: [correccion(1, "done")],
      textos: ["Propuesta nueva de la IA."],
    })
    await abrirYRecalificar()
    fireEvent.click(botonProponer())
    const dialogo = await screen.findByRole("dialog")
    expect(propuestas(pedidos)).toHaveLength(0)
    fireEvent.click(within(dialogo).getByRole("button", { name: "Reemplazar" }))

    await waitFor(() => expect(campo().value).toBe("Propuesta nueva de la IA."))
    expect(propuestas(pedidos)).toHaveLength(1)
    expect(propuestas(pedidos)[0]?.url).toContain(
      `/api/v1/entregas/${ENTREGA_ID}/devolucion-propuesta`,
    )
  })

  it("N01 · con la propuesta tal cual vino, «Volver a proponer» no pide confirmar", async () => {
    const pedidos = montar({
      estado: "submitted",
      ordenes: [1],
      correcciones: [correccion(1, "done")],
      textos: ["Primera propuesta.", "Segunda propuesta."],
    })
    await abrirEntrega()
    await waitFor(() => expect(campo().value).toBe("Primera propuesta."), { timeout: 4000 })
    fireEvent.click(botonProponer())

    await waitFor(() => expect(campo().value).toBe("Segunda propuesta."))
    expect(screen.queryByRole("dialog")).toBeNull()
    expect(propuestas(pedidos)).toHaveLength(2)
  })

  it("N01 · con el campo vacío, proponer no pide confirmar", async () => {
    const pedidos = montar({
      estado: "submitted",
      ordenes: [1],
      correcciones: [correccion(1, "done")],
      textos: ["Primera propuesta.", "Segunda propuesta."],
    })
    await abrirEntrega()
    await waitFor(() => expect(campo().value).toBe("Primera propuesta."), { timeout: 4000 })
    fireEvent.change(campo(), { target: { value: "   " } })
    fireEvent.click(botonProponer())

    await waitFor(() => expect(campo().value).toBe("Segunda propuesta."))
    expect(screen.queryByRole("dialog")).toBeNull()
    expect(propuestas(pedidos)).toHaveLength(2)
  })

  it("N02 · la precarga automática sigue igual y sin diálogo", async () => {
    const pedidos = montar({
      estado: "submitted",
      ordenes: [1],
      correcciones: [correccion(1, "done")],
      textos: ["Propuesta automática."],
    })
    await abrirEntrega()
    await waitFor(() => expect(campo().value).toBe("Propuesta automática."), { timeout: 4000 })
    await margen()
    expect(screen.queryByRole("dialog")).toBeNull()
    expect(propuestas(pedidos)).toHaveLength(1)
    expect(screen.getAllByText(/propuesta de la IA/i).length).toBeGreaterThan(0)
  })

  it("N02 · una devolución ya guardada no se pisa sola, ni al abrir ni al re-calificar", async () => {
    const pedidos = montar({
      estado: "graded",
      ordenes: [1],
      correcciones: [correccion(1, "done")],
      textos: ["No debería llegar al campo."],
    })
    await abrirYRecalificar()
    await margen()
    expect(propuestas(pedidos)).toHaveLength(0)
    expect(campo().value).toBe(GUARDADA)
    expect(screen.queryByRole("dialog")).toBeNull()
  })

  it("C04 · si la IA corrigió 1 de 3 ejercicios, se avisa junto a la propuesta", async () => {
    montar({
      estado: "submitted",
      ordenes: [1, 2, 3],
      // Ejercicio 1 corregido dos veces (cuenta una), ejercicio 2 con error
      // (no cuenta), ejercicio 3 sin corrección.
      correcciones: [
        correccion(1, "done", "corr-1a", "2026-12-03T12:00:00Z"),
        correccion(1, "done", "corr-1b", "2026-12-03T12:30:00Z"),
        correccion(2, "error"),
      ],
      textos: ["Propuesta sobre el ejercicio 1."],
    })
    await abrirEntrega()
    await waitFor(() => expect(campo().value).toBe("Propuesta sobre el ejercicio 1."), {
      timeout: 4000,
    })
    const zona = screen.getByTestId("devolucion-propuesta")
    await waitFor(() =>
      expect(zona.textContent ?? "").toContain(
        "La IA corrigió 1 de 3 ejercicios: la propuesta habla solo de esos.",
      ),
    )
  })

  it("C04 · el aviso también se ve en Re-calificar (2 de 3)", async () => {
    montar({
      estado: "graded",
      ordenes: [1, 2, 3],
      correcciones: [correccion(1, "done"), correccion(3, "done")],
      textos: ["x"],
    })
    await abrirYRecalificar()
    await waitFor(() =>
      expect(screen.getByTestId("devolucion-propuesta").textContent ?? "").toContain(
        "La IA corrigió 2 de 3 ejercicios: la propuesta habla solo de esos.",
      ),
    )
  })

  it("N03 · si la IA corrigió todos los ejercicios, no hay aviso", async () => {
    montar({
      estado: "submitted",
      ordenes: [1, 2],
      correcciones: [correccion(1, "done"), correccion(2, "done")],
      textos: ["Propuesta completa."],
    })
    await abrirEntrega()
    await waitFor(() => expect(campo().value).toBe("Propuesta completa."), { timeout: 4000 })
    // La zona existe (si no, el "no hay aviso" no mediría nada).
    const zona = screen.getByTestId("devolucion-propuesta")
    expect(within(zona).getByTestId("volver-a-proponer-btn")).toBeDefined()
    await margen()
    expect(zona.textContent ?? "").not.toMatch(AVISO_RE)
    expect(screen.queryByText(AVISO_RE)).toBeNull()
  })
})
