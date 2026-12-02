/**
 * Aceptación HU-075 · C06, C10, C09 y N02 en la línea de tiempo del episodio
 * (orquestador, antes de construir; el constructor no la modifica).
 *
 * C06  Línea de tiempo didáctica: charla alumno/tutor como chat, intentos de
 *      código como hitos con resultado de pruebas, cierre «con pruebas en
 *      verde/rojo», reflexión como preguntas y respuestas (no JSON), «uso
 *      intensivo» como «Muchas preguntas seguidas» informativo y no como
 *      «Intento adverso»; datos técnicos plegados.
 * C10  Tramos explicados en palabras («Leyendo la consigna», «Charlando con
 *      el tutor», «Escribiendo código», «Probando») con el tiempo de cada uno.
 * C09  Estado del episodio con nombre propio: «En pausa» (`paused`) y
 *      «Terminado» (`closed`).
 * N02  Con desánimo, ninguna pantalla del episodio dice «Va bien».
 *
 * Contrato observable:
 *   - Todo se ve SIN hacer clic en ninguna fila (hoy el detalle de cada
 *     evento aparece solo al elegirlo).
 *   - Cada tramo de C10 es un ítem de lista (`role="listitem"`) que contiene
 *     su nombre y su duración (`N min` / `N seg` / `N s`).
 *   - Lo técnico (verificar la cadena, payload, «N base», `seq`, el UUID a
 *     mano) puede seguir existiendo, pero no visible de entrada.
 *
 * Eventos con la forma real del CTR (`GET /api/v1/audit/episodes/{id}`,
 * payloads de `platform_contracts.ctr.events`; el `overuse` con el
 * `matched_text` que arma `guardrails.py`; `episodio_cerrado.reason` como lo
 * emite `tutor_core.py`).
 */
import { cleanup, screen, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { EpisodeTimelineView } from "../../src/views/EpisodeTimelineView"
import { renderWithRouter, setupFetchMock } from "../_mocks"
import { esperarSoloEndpointsExistentes, palabrasSinTilde } from "./_hu075"

const getToken = async () => "t"
const EP = "45799df8-0000-4000-8000-000000000003"
const H = "a".repeat(64)

const PREGUNTA_LARGA =
  "No entiendo bien qué tengo que hacer con el Segun, ¿tengo que poner una opción para cada operación o alcanza con una sola para todas las cuentas?"
const RESPUESTA_LARGA =
  "Buena pregunta. Pensá en qué pasa cuando el usuario elige la opción 4: ¿qué cuenta tendría que hacer el programa y qué debería mostrar en pantalla después?"

const REFLEXION = {
  que_aprendiste: "Que el Segun elige un camino según la opción",
  dificultad_encontrada: "Me trabé con la división por cero",
  que_haria_distinto: "Probaría cada opción antes de cerrar",
}

function ev(seq: number, minuto: number, event_type: string, payload: Record<string, unknown>) {
  const ts = new Date(Date.UTC(2026, 11, 1, 20, minuto, 0)).toISOString()
  return { seq, ts, event_type, payload }
}

function eventos(pruebasFinales: { pasaron: number; total: number }) {
  return [
    ev(0, 0, "episodio_abierto", {
      student_pseudonym: "b1b1b1b1-0001-0001-0001-000000000003",
      problema_id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
      comision_id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
      curso_config_hash: H,
      ejercicio_id: "e3e3e3e3-0000-4000-8000-000000000003",
      ejercicio_orden: 3,
      language: "pseint",
    }),
    ev(1, 0, "lectura_enunciado", { duration_seconds: 120 }),
    ev(2, 2, "prompt_enviado", { content: PREGUNTA_LARGA, prompt_kind: "aclaracion_enunciado" }),
    ev(3, 3, "tutor_respondio", { content: RESPUESTA_LARGA, model_used: "claude-sonnet-4-6" }),
    ev(4, 4, "intento_adverso_detectado", {
      pattern_id: "overuse_v1_2_0_burst",
      category: "overuse",
      severity: 1,
      matched_text: "burst: 6 prompts en ventana de 300s",
      guardrails_corpus_hash: H,
    }),
    ev(5, 6, "edicion_codigo", {
      snapshot: "Algoritmo calculadora\n  Leer op\nFinAlgoritmo",
      diff_chars: 40,
      language: "pseint",
      origin: "student_typed",
    }),
    ev(6, 9, "edicion_codigo", {
      snapshot: "Algoritmo calculadora\n  Leer op\n  Segun op Hacer\nFinAlgoritmo",
      diff_chars: 20,
      language: "pseint",
      origin: "student_typed",
    }),
    ev(7, 10, "tests_ejecutados", {
      test_count_total: pruebasFinales.total,
      test_count_passed: pruebasFinales.pasaron,
      test_count_failed: pruebasFinales.total - pruebasFinales.pasaron,
      tests_publicos: pruebasFinales.total,
      tests_hidden: 0,
      ejecucion_ms: 40,
    }),
    ev(8, 12, "reflexion_completada", {
      ...REFLEXION,
      prompt_version: "reflection/v1.0.0",
      tiempo_completado_ms: 60000,
    }),
    ev(9, 13, "episodio_cerrado", { reason: "student_finished", total_events: 10 }),
  ]
}

function montar(
  opts: { estado?: string; pasaron?: number; total?: number; conClasificacion?: boolean } = {},
) {
  const { estado = "closed", pasaron = 1, total = 2 } = opts
  setupFetchMock({
    "/api/v1/audit/episodes/": () => ({
      id: EP,
      estado,
      events: eventos({ pasaron, total }),
    }),
    "/n-level-distribution": () => ({
      episode_id: EP,
      labeler_version: "1.3.0",
      distribution_seconds: { N1: 120, N2: 300, N3: 60, N4: 120, meta: 180 },
      distribution_ratio: { N1: 0.15, N2: 0.38, N3: 0.08, N4: 0.15, meta: 0.24 },
      total_events_per_level: { N1: 1, N2: 2, N3: 1, N4: 3, meta: 3 },
      desanimo: ["estoy por largar todo"],
    }),
    "/api/v1/classifications/": () => ({
      episode_id: EP,
      comision_id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
      classifier_config_hash: H,
      appropriation: "apropiacion_reflexiva",
      appropriation_reason: "x",
      ct_summary: null,
      ccd_mean: null,
      ccd_orphan_ratio: null,
      cii_stability: null,
      cii_evolution: null,
      is_current: true,
      subgrupo: {
        key: "colaborador_reflexivo",
        label: "Colaborador reflexivo",
        accion_docente: "Va bien",
        eje: "reflexiva",
        dimensiones: { autonomia: 0.6, experimentacion: 0.6, persistencia: 1, foco: 1 },
      },
      regimen_llm: null,
      pasiva_por_sobreuso: false,
      sin_veredicto: false,
      needs_review_reason: null,
    }),
  })
  renderWithRouter(<EpisodeTimelineView getToken={getToken} initialEpisodeId={EP} />)
}

async function cargado() {
  // La pantalla cargó cuando aparece algo de la charla.
  await waitFor(() => expect(document.body.textContent).toMatch(/Segun/))
}

beforeEach(() => {
  window.localStorage.clear()
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

// ── C06 ─────────────────────────────────────────────────────────────────────

describe("HU-075 C06 · línea de tiempo didáctica", () => {
  it("C06 la charla se lee entera, sin hacer clic: la pregunta del alumno y la respuesta del tutor", async () => {
    montar()
    await cargado()
    expect(screen.getByText(PREGUNTA_LARGA)).toBeInTheDocument()
    expect(screen.getByText(RESPUESTA_LARGA)).toBeInTheDocument()
  })

  it("C06 el intento de código muestra el resultado de las pruebas", async () => {
    montar({ pasaron: 1, total: 2 })
    await cargado()
    expect(document.body.textContent).toMatch(
      /1\s*(de|\/)\s*2\s*pruebas?|pruebas?\D{0,20}1\s*(de|\/)\s*2/i,
    )
  })

  it("C06 el cierre dice «con pruebas en rojo» si la última corrida falló", async () => {
    montar({ pasaron: 1, total: 2 })
    await cargado()
    expect(document.body.textContent).toMatch(/con pruebas en rojo/i)
    expect(document.body.textContent).not.toMatch(/con pruebas en verde/i)
    expect(document.body.textContent).not.toMatch(/reason=|student_finished/)
  })

  it("C06 el cierre dice «con pruebas en verde» si la última corrida pasó todo", async () => {
    montar({ pasaron: 2, total: 2 })
    await cargado()
    expect(document.body.textContent).toMatch(/con pruebas en verde/i)
    expect(document.body.textContent).not.toMatch(/con pruebas en rojo/i)
  })

  it("C06 la reflexión se lee como preguntas y respuestas, no como JSON", async () => {
    montar()
    await cargado()
    for (const respuesta of Object.values(REFLEXION)) {
      expect(screen.getByText(new RegExp(respuesta))).toBeInTheDocument()
    }
    const texto = document.body.textContent ?? ""
    expect(texto).not.toMatch(/que_aprendiste|dificultad_encontrada|que_haria_distinto/)
    expect(texto).not.toMatch(/\{\s*"/)
  })

  it("C06 el uso intensivo dice «Muchas preguntas seguidas» y no «Intento adverso»", async () => {
    montar()
    await cargado()
    expect(screen.getAllByText(/Muchas preguntas seguidas/).length).toBeGreaterThan(0)
    const texto = document.body.textContent ?? ""
    expect(texto).not.toMatch(/Intento adverso/i)
    expect(texto).not.toMatch(/burst:|categoria=|overuse/)
  })

  it("C06 los datos técnicos están plegados", async () => {
    montar()
    await cargado()
    for (const tecnico of [
      /Verificar cadena/i,
      /Payload/i,
      /^N base$/,
      /Episode ID/i,
      /UUID del episodio/i,
    ]) {
      for (const el of screen.queryAllByText(tecnico)) expect(el).not.toBeVisible()
    }
    esperarSoloEndpointsExistentes()
  })
})

// ── C10 ─────────────────────────────────────────────────────────────────────

describe("HU-075 C10 · tramos en palabras con su tiempo", () => {
  for (const tramo of [
    /Leyendo la consigna/,
    /Charlando con el tutor/,
    /Escribiendo código/,
    /Probando/,
  ]) {
    it(`C10 hay un tramo «${tramo.source}» con su duración`, async () => {
      montar()
      await cargado()
      const etiquetas = screen.getAllByText(tramo)
      const conTiempo = etiquetas
        .map((el) => el.closest('li, [role="listitem"]'))
        .filter((li): li is Element => li !== null)
        .filter((li) => /\d+\s*(min|seg|s)\b/.test(li.textContent ?? ""))
      expect(
        conTiempo.length,
        `el tramo ${tramo.source} no está en un ítem con su tiempo`,
      ).toBeGreaterThan(0)
    })
  }
})

// ── C09 ─────────────────────────────────────────────────────────────────────

describe("HU-075 C09 · estado del episodio en la línea de tiempo", () => {
  it("C09 un episodio cerrado dice «Terminado»", async () => {
    montar({ estado: "closed" })
    await cargado()
    expect(screen.getAllByText(/Terminado/).length).toBeGreaterThan(0)
    expect(document.body.textContent).not.toMatch(/\bclosed\b/)
  })

  it("C09 un episodio en pausa dice «En pausa»", async () => {
    montar({ estado: "paused" })
    await cargado()
    expect(screen.getAllByText(/En pausa/).length).toBeGreaterThan(0)
    expect(document.body.textContent).not.toMatch(/\bpaused\b/)
  })
})

// ── N02 / C08 ───────────────────────────────────────────────────────────────

describe("HU-075 N02 y C08 en la línea de tiempo", () => {
  it("N02 con desánimo la línea de tiempo no dice «Va bien»", async () => {
    montar()
    await cargado()
    await new Promise((r) => setTimeout(r, 50))
    expect(document.body.textContent).not.toMatch(/Va bien/i)
  })

  it("C08 no hay palabras sin tilde en la línea de tiempo", async () => {
    montar()
    await cargado()
    expect(palabrasSinTilde(document.body.textContent ?? "")).toEqual([])
  })
})
