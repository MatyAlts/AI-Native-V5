/**
 * Aceptación HU-075 · ajustes de la demo del 01/12 (orquestador, antes de
 * construir; el constructor no la modifica).
 *
 * C11  El menú no tiene «Active-IA», «Uso de IA» ni «Materiales», y esas tres
 *      rutas dejan de existir en el panel. La corrección con IA no depende de
 *      ellas: en producción corre el motor propio (`CORRECCION_MOTOR=nativa`).
 * C12  «Corregir entrega» no nombra a Active-IA en ninguna parte: la que
 *      corrige es «la IA».
 * C13  La respuesta del tutor en la línea de tiempo se ve con formato, como la
 *      ve el alumno: negritas, listas y código, sin asteriscos ni comillas
 *      invertidas sueltas.
 * C14  «Corregir entrega» usa todo el ancho de la pantalla: ningún contenedor
 *      entre la página y el detalle de la entrega le pone un ancho máximo.
 *
 * Contrato observable:
 *   - C11: ni botón ni enlace del menú con esos nombres; y ninguna ruta
 *     registrada con esos paths.
 *   - C13: el texto en negrita queda en un <strong>, el código en un <code>, y
 *     el texto visible de la charla no contiene «**» ni «```».
 *   - C14: desde `ej-estado-1` hacia arriba, ningún elemento tiene una clase
 *     `max-w-*` (salvo `max-w-full` y `max-w-none`).
 */
import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { CorreccionIA } from "../../src/lib/api"
import { CorreccionesView } from "../../src/views/CorreccionesView"
import { EpisodeTimelineView } from "../../src/views/EpisodeTimelineView"
import { renderWithRouter, setupFetchMock } from "../_mocks"
import { montarPanel } from "./_hu075"

const COMISION = "11111111-1111-4111-8111-111111111111"
const getToken = () => Promise.resolve("dev-token")

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

// ── C11 · menú sin Active-IA, Uso de IA ni Materiales ─────────────────────────

const SACADAS: ReadonlyArray<[RegExp, string]> = [
  [/Active-?IA/i, "/activeia"],
  [/Uso de IA/i, "/uso-ia"],
  [/Materiales/i, "/materiales"],
]

describe("HU-075 C11 · el menú sin Active-IA, Uso de IA ni Materiales", () => {
  beforeEach(() => {
    window.localStorage.clear()
    window.localStorage.setItem("selectedComisionId", COMISION)
    setupFetchMock({
      "/api/v1/interrater/estudios/mis-membresias": () => [],
      "/api/v1/comisiones/mis": () => ({
        data: [
          {
            id: COMISION,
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
    })
  })

  it("C11 ninguno de los tres está en el menú, ni con Investigación desplegada", async () => {
    montarPanel("/")
    const menu = await screen.findByRole("navigation")
    const inv = within(menu).queryByRole("button", { name: /Investigaci[oó]n/ })
    if (inv && inv.getAttribute("aria-expanded") !== "true") fireEvent.click(inv)
    for (const [nombre] of SACADAS) {
      expect(
        within(menu).queryByRole("link", { name: nombre }) ??
          within(menu).queryByRole("button", { name: nombre }),
        `«${nombre.source}» sigue en el menú`,
      ).toBeNull()
    }
  })

  for (const [, ruta] of SACADAS) {
    it(`C11 la ruta ${ruta} ya no existe en el panel`, async () => {
      const router = montarPanel(`${ruta}?comisionId=${COMISION}`)
      await waitFor(() => expect(router.state.status).toBe("idle"))
      expect(router.state.matches.some((m) => m.fullPath === ruta)).toBe(false)
    })
  }
})

// ── C12 y C14 · Corregir entrega ──────────────────────────────────────────────

const COM = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
const TAREA = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
const ENTREGA = "cccccccc-cccc-cccc-cccc-cccccccccccc"
const ALUMNA = "b1b1b1b1-0001-0001-0001-000000000003"
const EP1 = "e1e1e1e1-0000-4000-8000-000000000001"

const entrega = {
  id: ENTREGA,
  tenant_id: "t1",
  tarea_practica_id: TAREA,
  comision_id: COM,
  student_pseudonym: ALUMNA,
  estado: "submitted",
  ejercicio_estados: [
    {
      orden: 1,
      completado: true,
      episode_id: EP1,
      ejercicio_id: "ej-1",
      completed_at: "2026-12-01T17:40:00Z",
      pruebas_pasadas: 2,
      pruebas_total: 2,
    },
  ],
  submitted_at: "2026-12-01T17:50:00Z",
  artefacto_sha256: null,
  legacy: false,
  created_at: "2026-12-01T17:00:00Z",
  updated_at: "2026-12-01T17:50:00Z",
  es_reentrega: false,
  nota_final: null,
  graded_at: null,
  tarea_codigo: "TP 3",
  tarea_titulo: "Estructuras condicionales",
}

const tarea = {
  id: TAREA,
  tenant_id: "t1",
  comision_id: COM,
  codigo: "TP 3",
  titulo: "Estructuras condicionales",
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
  created_at: "2026-11-01T00:00:00Z",
  updated_at: "2026-11-01T00:00:00Z",
}

const tpEj = {
  id: "tpej-1",
  tarea_practica_id: TAREA,
  ejercicio_id: "ej-1",
  orden: 1,
  peso_en_tp: "1.00",
  ejercicio: {
    id: "ej-1",
    titulo: "Par o impar",
    rubrica: {
      criterios: [
        { nombre: "Condición correcta", descripcion: "", puntaje_max: "5" },
        { nombre: "Salida esperada", descripcion: "", puntaje_max: "5" },
      ],
    },
  },
}

const correccion = {
  id: "corr-1",
  entrega_id: ENTREGA,
  tp_ejercicio_id: "ej-1",
  orden: 1,
  estado: "done",
  rubrica_id: "nativa:v1",
  nota_100: 70,
  desglose: [
    { nombre: "Condición correcta", puntaje: 3, max_puntaje: 5, justificacion: "Usa bien el resto" },
    { nombre: "Salida esperada", puntaje: 4, max_puntaje: 5, justificacion: "Falta el texto final" },
  ],
  tests_snapshot: { compila: true, ejecutado: true, total: 2, passed: 2 },
  artefacto_sha256: "a".repeat(64),
  error_code: null,
  error_detail: null,
  es_infraestructura: false,
  external_correccion_id: null,
  tiene_pdf: false,
  created_at: "2026-12-01T17:55:00Z",
  finished_at: "2026-12-01T17:55:10Z",
} as unknown as CorreccionIA

function montarCorreccion() {
  setupFetchMock({
    "/correccion-ia": () => ({ correcciones: [correccion] }),
    "/calificacion": { ok: false, status: 404, body: () => ({ detail: "no" }) },
    "/artefacto": () => ({
      entrega_id: ENTREGA,
      tarea_practica_id: TAREA,
      student_pseudonym: ALUMNA,
      submitted_at: entrega.submitted_at,
      artefacto_sha256: null,
      legacy: false,
      artefactos: [],
    }),
    "/students/profiles": () => [
      { student_pseudonym: ALUMNA, full_name: "Carla Gómez", email: "c@utn.edu.ar", updated_at: null },
    ],
    "/api/v1/classifications/": { ok: false, status: 404, body: () => ({ detail: "no" }) },
    "/n-level-distribution": { ok: false, status: 404, body: () => ({ detail: "no" }) },
    "/episodes?comision_id": () => ({
      student_pseudonym: ALUMNA,
      comision_id: COM,
      n_episodes: 0,
      episodes: [],
    }),
    "/api/v1/audit/episodes/": () => ({ id: EP1, estado: "closed", events: [] }),
    "/ejercicios": () => [tpEj],
    "/api/v1/entregas/conteos": () => ({
      draft: 0,
      submitted: 1,
      graded: 0,
      returned: 0,
      reentregas: 0,
    }),
    "/api/v1/entregas": () => ({ data: [entrega], meta: { cursor_next: null } }),
    "/api/v1/tareas-practicas/": () => tarea,
  })
  renderWithRouter(<CorreccionesView comisionId={COM} getToken={getToken} />)
}

async function abrirEntrega() {
  fireEvent.click(await screen.findByTestId("entrega-drill-btn"))
  return screen.findByTestId("ej-estado-1")
}

describe("HU-075 C12 · Corregir entrega no nombra a Active-IA", () => {
  beforeEach(() => window.localStorage.clear())

  it("C12 con la corrección de la IA lista, no aparece «Active-IA» en la pantalla", async () => {
    montarCorreccion()
    await abrirEntrega()
    // Que la corrección de la IA ya esté en pantalla (su nota sobre 100 o un
    // puntaje por criterio) antes de mirar el texto.
    await waitFor(() => expect(document.body.textContent).toMatch(/Usa bien el resto|70/))
    // Abrir todo lo plegado: lo que el docente puede desplegar también cuenta.
    for (const d of Array.from(document.querySelectorAll("details"))) d.open = true
    expect(document.body.textContent).not.toMatch(/Active[- ]?IA/i)
  })
})

describe("HU-075 C14 · Corregir entrega usa todo el ancho", () => {
  beforeEach(() => window.localStorage.clear())

  it("C14 ningún contenedor del detalle le pone un ancho máximo", async () => {
    montarCorreccion()
    const ej = await abrirEntrega()
    const limitantes: string[] = []
    for (let el: HTMLElement | null = ej; el && el !== document.body; el = el.parentElement) {
      const clases = (el.getAttribute("class") ?? "").split(/\s+/)
      for (const c of clases) {
        if (/(^|:)max-w-/.test(c) && !/max-w-(full|none)$/.test(c)) {
          limitantes.push(`<${el.tagName.toLowerCase()}> ${c}`)
        }
      }
    }
    expect(limitantes, `contenedores con ancho máximo: ${limitantes.join(", ")}`).toEqual([])
  })
})

// ── C13 · la respuesta del tutor con formato ─────────────────────────────────

const EP = "45799df8-0000-4000-8000-000000000013"
const H = "a".repeat(64)
const RESPUESTA_MD =
  "Vas bien. Fijate en **la condición del Si**:\n\n- ¿qué pasa si el número es 0?\n- ¿y si es negativo?\n\nProbá con algo así:\n\n```\nSi n MOD 2 = 0 Entonces\n  Escribir \"par\"\nFinSi\n```\n\nY mirá qué hace `MOD` con un negativo."

function ev(seq: number, minuto: number, event_type: string, payload: Record<string, unknown>) {
  const ts = new Date(Date.UTC(2026, 11, 1, 20, minuto, 0)).toISOString()
  return { seq, ts, event_type, payload }
}

function montarEpisodio() {
  setupFetchMock({
    "/api/v1/audit/episodes/": () => ({
      id: EP,
      estado: "closed",
      events: [
        ev(0, 0, "episodio_abierto", {
          student_pseudonym: "b1b1b1b1-0001-0001-0001-000000000003",
          problema_id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
          comision_id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
          curso_config_hash: H,
          ejercicio_id: "e3e3e3e3-0000-4000-8000-000000000003",
          ejercicio_orden: 1,
          language: "pseint",
        }),
        ev(1, 1, "prompt_enviado", {
          content: "no me sale lo de par o impar",
          prompt_kind: "solicitud_directa",
        }),
        ev(2, 2, "tutor_respondio", { content: RESPUESTA_MD, model_used: "m" }),
        ev(3, 5, "episodio_cerrado", { reason: "student_finished", total_events: 4 }),
      ],
    }),
    "/n-level-distribution": { ok: false, status: 404, body: () => ({ detail: "no" }) },
    "/api/v1/classifications/": { ok: false, status: 404, body: () => ({ detail: "no" }) },
  })
  renderWithRouter(<EpisodeTimelineView getToken={getToken} initialEpisodeId={EP} />)
}

describe("HU-075 C13 · la respuesta del tutor se ve con formato", () => {
  beforeEach(() => window.localStorage.clear())

  it("C13 la negrita, la lista y el código se ven con formato", async () => {
    montarEpisodio()
    await waitFor(() => expect(document.body.textContent).toMatch(/la condición del Si/))
    const fuerte = Array.from(document.querySelectorAll("strong")).find((s) =>
      /la condición del Si/.test(s.textContent ?? ""),
    )
    expect(fuerte, "la negrita no quedó en un <strong>").toBeTruthy()
    const items = Array.from(document.querySelectorAll("li")).filter((li) =>
      /el número es 0|si es negativo/.test(li.textContent ?? ""),
    )
    expect(items.length, "la lista del tutor no quedó como lista").toBeGreaterThanOrEqual(2)
    const codigo = Array.from(document.querySelectorAll("code")).find((c) =>
      /MOD 2 = 0/.test(c.textContent ?? ""),
    )
    expect(codigo, "el bloque de código no quedó en un <code>").toBeTruthy()
  })

  it("C13 no quedan asteriscos ni comillas invertidas sueltas", async () => {
    montarEpisodio()
    await waitFor(() => expect(document.body.textContent).toMatch(/la condición del Si/))
    const texto = document.body.textContent ?? ""
    expect(texto).not.toMatch(/\*\*/)
    expect(texto).not.toMatch(/```/)
    expect(texto).not.toMatch(/`MOD`/)
  })
})
