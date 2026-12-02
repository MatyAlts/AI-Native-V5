/**
 * Aceptación HU-075 · C05, C05b y N02 en la pantalla del episodio
 * (orquestador, antes de construir; el constructor no la modifica).
 *
 * C05  Episodio («Cómo trabajó en este ejercicio»): una escala visible
 *      Delegación pasiva · Superficial · Reflexiva con la del juez resaltada;
 *      si no hay veredicto, «Todavía sin veredicto del juez» y nunca la
 *      etiqueta del contador en su lugar; las cuatro preguntas del juez en
 *      palabras simples con sus citas; un solo bloque de veredicto.
 * C05b Cinco casos con nombre y frase: «Delegación pasiva», «Superficial»,
 *      «Reflexiva», «Autónomo» (trabajó sin usar el tutor) y «Sin poder
 *      evaluar» con su motivo («hubo pocos datos» o «el juez no pudo
 *      decidir»). Las dimensiones del juez (explicó, probó, justificó, cómo
 *      usó al tutor) sin términos técnicos.
 * N02  Si hay desánimo, ninguna pantalla del episodio dice «Va bien».
 *
 * Contrato observable que fija esta prueba:
 *   - La escala es una lista accesible (`role="list"`) cuyo nombre contiene
 *     «escala», con tres ítems en este orden: «Delegación pasiva»,
 *     «Superficial», «Reflexiva». El ítem del veredicto del juez lleva
 *     `aria-current="true"`; los otros no llevan `aria-current` (o "false").
 *   - Sigue existiendo un único `data-testid="veredicto-principal"` (de
 *     HU-068), que contiene la escala y el nombre del caso. Todo texto de la
 *     pantalla que diga «veredicto» está adentro de ese bloque.
 *   - El desánimo sigue en `data-testid="senales-desanimo"` (HU-072).
 *
 * Mapeo de los casos a datos reales del classifier (`GET /classifications`):
 *   - régimen del juez `PASIVA` / `SUPERFICIAL` / `REFLEXIVA` con estado `ok`
 *     → Delegación pasiva / Superficial / Reflexiva;
 *   - `appropriation = "autonomo"` (el eje autónomo no pasa por el juez)
 *     → Autónomo;
 *   - `appropriation = "sin_clasificar"` sin `sin_veredicto` (el árbol no
 *     pudo decidir: episodio corto, subgrupo `indeterminado`) → Sin poder
 *     evaluar · hubo pocos datos;
 *   - `sin_veredicto = true` con `needs_review_reason = "juez_v3_…"`
 *     (inconsistente, abstención o error del juez) → Sin poder evaluar · el
 *     juez no pudo decidir.
 *
 * Decisión del orquestador (01/12, resuelve C05 vs C05b):
 *   - el juez falló o fue inconsistente (`sin_veredicto`), o hubo pocos datos
 *     (`sin_clasificar`) → «Sin poder evaluar» con su motivo («el juez no pudo
 *     decidir» / «hubo pocos datos»); NO se exige «Todavía sin veredicto del
 *     juez»;
 *   - el episodio todavía no tiene clasificación (`GET /classifications/{id}`
 *     responde 404: pendiente, sin respuesta del classifier) → «Todavía sin
 *     veredicto del juez».
 *   En los dos casos la escala no resalta ningún punto y no aparece la
 *   etiqueta del contador.
 *
 * La pantalla se monta SIN `analytics-view-mode` en localStorage (un solo
 * modo, C01) y, en un caso, con el valor viejo «investigador» guardado: un
 * docente que había dejado el interruptor ahí no puede perder el desánimo.
 */
import { cleanup, screen, waitFor, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { EpisodeNLevelView } from "../../src/views/EpisodeNLevelView"
import { renderWithRouter, setupFetchMock } from "../_mocks"
import { esperarSoloEndpointsExistentes, palabrasSinTilde } from "./_hu075"

const getToken = async () => "t"
const COM = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
const EP = "99999999-8888-7777-6666-555555555555"

const nLevel = (desanimo: string[]) => ({
  episode_id: EP,
  labeler_version: "1.3.0",
  distribution_seconds: { N1: 30, N2: 60, N3: 15, N4: 45, meta: 5 },
  distribution_ratio: { N1: 0.19, N2: 0.39, N3: 0.1, N4: 0.29, meta: 0.03 },
  total_events_per_level: { N1: 2, N2: 3, N3: 1, N4: 4, meta: 2 },
  desanimo,
})

const CITAS = {
  d1: "quiero ver si el número es par",
  d2: "con 8 y con 6 da bien",
  d3: "uso el resto porque divide justo",
  d4: "dame una pista nomás",
}

function regimenOk(regimen: "PASIVA" | "SUPERFICIAL" | "REFLEXIVA") {
  return {
    estado: "ok",
    regimen,
    confianza: 0.85,
    raw: {
      d1_verbalizacion: { valor: "presente", localizador: "mensaje 2", cita: CITAS.d1 },
      d2_verificacion: { valor: "presente", localizador: "mensaje 5", cita: CITAS.d2 },
      d3_justificacion: { valor: "ausente", localizador: "mensaje 6", cita: CITAS.d3 },
      d4_autonomia: { valor: "oraculo", localizador: "mensaje 4", cita: CITAS.d4 },
      regimen,
      confianza: 0.85,
      justificacion_global: "Pidió ayuda y la usó para avanzar.",
      es_frontera: false,
      frontera_entre: [],
    },
    razon: "",
    model_used: "m",
    prompt_version: "mtac_v2_juez_v3.1.0",
    juez_version: "v3",
  }
}

const SUBGRUPO_VA_BIEN = {
  key: "colaborador_reflexivo",
  label: "Colaborador reflexivo",
  accion_docente: "Va bien",
  eje: "reflexiva",
  dimensiones: { autonomia: 0.6, experimentacion: 0.6, persistencia: 1, foco: 1 },
}

function clasificacion(over: Record<string, unknown>) {
  return {
    episode_id: EP,
    comision_id: COM,
    classifier_config_hash: "h",
    appropriation: "apropiacion_superficial",
    appropriation_reason: "x",
    ct_summary: null,
    ccd_mean: null,
    ccd_orphan_ratio: null,
    cii_stability: null,
    cii_evolution: null,
    is_current: true,
    subgrupo: SUBGRUPO_VA_BIEN,
    regimen_llm: null,
    pasiva_por_sobreuso: false,
    sin_veredicto: false,
    needs_review_reason: null,
    ...over,
  }
}

const JUEZ_NO_DECIDIO = {
  appropriation: "apropiacion_reflexiva",
  sin_veredicto: true,
  needs_review_reason: "juez_v3_inconsistente: El régimen del modelo no respeta la regla",
  regimen_llm: {
    estado: "inconsistente",
    regimen: null,
    confianza: null,
    raw: null,
    razon: "x",
    model_used: "m",
    prompt_version: "mtac_v2_juez_v3.1.0",
    juez_version: "v3",
  },
}

/** `null` = el classifier todavía no tiene clasificación (404). */
function montar(c: unknown, desanimo: string[] = []) {
  setupFetchMock({
    "/n-level-distribution": () => nLevel(desanimo),
    "/api/v1/classifications/":
      c === null ? { ok: false, status: 404, body: () => ({ detail: "not found" }) } : () => c,
  })
  renderWithRouter(<EpisodeNLevelView getToken={getToken} initialEpisodeId={EP} />)
}

beforeEach(() => {
  window.localStorage.clear()
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

async function escala(): Promise<HTMLElement> {
  return screen.findByRole("list", { name: /escala/i })
}

function itemsDe(lista: HTMLElement): HTMLElement[] {
  return within(lista).getAllByRole("listitem")
}

function marcado(lista: HTMLElement): HTMLElement[] {
  return itemsDe(lista).filter((li) => li.getAttribute("aria-current") === "true")
}

// ── C05 ─────────────────────────────────────────────────────────────────────

describe("HU-075 C05 · la pantalla del episodio", () => {
  it("C05 se titula «Cómo trabajó en este ejercicio»", async () => {
    montar(clasificacion({ regimen_llm: regimenOk("SUPERFICIAL") }))
    expect(
      await screen.findByRole("heading", { name: /C[oó]mo trabaj[oó] en este ejercicio/ }),
    ).toBeInTheDocument()
  })

  it("C05 la escala tiene Delegación pasiva · Superficial · Reflexiva, en ese orden", async () => {
    montar(clasificacion({ regimen_llm: regimenOk("SUPERFICIAL") }))
    const items = itemsDe(await escala())
    expect(items).toHaveLength(3)
    expect(items[0]).toHaveTextContent(/Delegación pasiva/)
    expect(items[1]).toHaveTextContent(/Superficial/)
    expect(items[2]).toHaveTextContent(/Reflexiva/)
  })

  for (const [regimen, nombre] of [
    ["SUPERFICIAL", /Superficial/],
    ["PASIVA", /Delegación pasiva/],
    ["REFLEXIVA", /Reflexiva/],
  ] as const) {
    it(`C05 con el juez en ${regimen} queda resaltado solo ese punto de la escala`, async () => {
      montar(clasificacion({ regimen_llm: regimenOk(regimen) }))
      const lista = await escala()
      const m = marcado(lista)
      expect(m).toHaveLength(1)
      expect(m[0]).toHaveTextContent(nombre)
    })
  }

  it("C05 el juez no pudo decidir: «Sin poder evaluar», nada resaltado y sin la etiqueta del contador", async () => {
    montar(clasificacion(JUEZ_NO_DECIDIO))
    const lista = await escala()
    expect(marcado(lista)).toEqual([])
    const bloque = screen.getByTestId("veredicto-principal")
    expect(bloque.contains(lista)).toBe(true)
    expect(bloque).toHaveTextContent(/Sin poder evaluar/)
    expect(bloque).toHaveTextContent(/el juez no pudo decidir/i)
    expect(bloque).not.toHaveTextContent(/Colaborador reflexivo/)
    expect(bloque).not.toHaveTextContent(/Apropiaci[oó]n reflexiva/i)
  })

  it("C05 todavía sin clasificación (404): «Todavía sin veredicto del juez» y nada resaltado", async () => {
    montar(null)
    const lista = await escala()
    expect(marcado(lista)).toEqual([])
    const bloque = screen.getByTestId("veredicto-principal")
    expect(bloque.contains(lista)).toBe(true)
    expect(bloque).toHaveTextContent(/Todavía sin veredicto del juez/)
    expect(bloque).not.toHaveTextContent(/Sin poder evaluar/)
  })

  it("C05 un solo bloque de veredicto: la escala vive adentro y no hay otro «veredicto» afuera", async () => {
    montar(clasificacion({ regimen_llm: regimenOk("SUPERFICIAL") }))
    const lista = await escala()
    const bloques = screen.getAllByTestId("veredicto-principal")
    expect(bloques).toHaveLength(1)
    const bloque = bloques[0] as HTMLElement
    expect(bloque.contains(lista)).toBe(true)
    const fuera = screen.getAllByText(/veredicto/i).filter((el) => !bloque.contains(el))
    expect(fuera.map((el) => el.textContent)).toEqual([])
  })

  it("C05 las cuatro preguntas del juez aparecen como preguntas, con sus citas", async () => {
    montar(clasificacion({ regimen_llm: regimenOk("SUPERFICIAL") }))
    await escala()
    for (const cita of Object.values(CITAS)) {
      expect(screen.getByText(new RegExp(cita))).toBeInTheDocument()
    }
    const preguntas = screen.getAllByText(/^¿.+\?$/)
    expect(preguntas.length).toBeGreaterThanOrEqual(4)
    esperarSoloEndpointsExistentes()
  })
})

// ── C05b ────────────────────────────────────────────────────────────────────

describe("HU-075 C05b · los cinco casos del veredicto", () => {
  it("C05b Autónomo: nombre y frase de que trabajó sin usar el tutor, fuera de la escala", async () => {
    montar(
      clasificacion({
        appropriation: "autonomo",
        subgrupo: {
          key: "autonomo_competente",
          label: "Autónomo competente",
          accion_docente: "Desafiarlo",
          eje: "autonomo",
          dimensiones: { autonomia: 1, experimentacion: 0.8, persistencia: 1, foco: 1 },
        },
      }),
    )
    const bloque = await screen.findByTestId("veredicto-principal")
    expect(bloque).toHaveTextContent(/Autónomo/)
    expect(bloque).toHaveTextContent(/sin (usar )?(el|al) tutor/i)
    const lista = within(bloque).queryByRole("list", { name: /escala/i })
    if (lista) expect(marcado(lista)).toEqual([])
  })

  it("C05b Sin poder evaluar · hubo pocos datos (sin_clasificar, episodio corto)", async () => {
    montar(
      clasificacion({
        appropriation: "sin_clasificar",
        subgrupo: {
          key: "indeterminado",
          label: "Indeterminado",
          accion_docente: "",
          eje: "sin_clasificar",
          dimensiones: { autonomia: 0, experimentacion: 0, persistencia: 0, foco: 0 },
        },
      }),
    )
    const bloque = await screen.findByTestId("veredicto-principal")
    expect(bloque).toHaveTextContent(/Sin poder evaluar/)
    expect(bloque).toHaveTextContent(/pocos datos/i)
  })

  it("C05b Sin poder evaluar · el juez no pudo decidir (sin_veredicto)", async () => {
    montar(clasificacion(JUEZ_NO_DECIDIO))
    const bloque = await screen.findByTestId("veredicto-principal")
    expect(bloque).toHaveTextContent(/Sin poder evaluar/)
    expect(bloque).toHaveTextContent(/el juez no pudo decidir/i)
    expect(bloque.textContent).not.toMatch(/juez_v3|inconsistente/)
  })

  it("C05b Superficial lleva nombre y una frase para el docente", async () => {
    montar(clasificacion({ regimen_llm: regimenOk("SUPERFICIAL") }))
    const lista = await escala()
    const bloque = screen.getByTestId("veredicto-principal")
    expect(bloque.contains(lista)).toBe(true)
    // Además de la escala, el bloque explica el caso con una frase.
    const sinEscala = (bloque.textContent ?? "").replace(
      /Delegación pasiva|Superficial|Reflexiva/g,
      "",
    )
    expect(sinEscala.trim().length).toBeGreaterThan(30)
  })

  it("C05b las dimensiones del juez se dicen sin términos técnicos (explicó, probó, justificó, cómo usó al tutor)", async () => {
    montar(clasificacion({ regimen_llm: regimenOk("SUPERFICIAL") }))
    await escala()
    const texto = document.body.textContent ?? ""
    expect(texto).toMatch(/explic/i)
    expect(texto).toMatch(/prob/i)
    expect(texto).toMatch(/justific/i)
    expect(texto).toMatch(/tutor/i)
    for (const tecnico of [
      /Verbalizaci[oó]n/i,
      /Verificaci[oó]n/i,
      /Autonom[ií]a/i,
      /or[aá]culo/i,
      /interlocutor/i,
      /no evaluable/i,
      /\bpresente\b/i,
      /\bausente\b/i,
      /mtac_|juez_v\d|confianza \d+%/i,
    ]) {
      expect(texto, `término técnico a la vista: ${tecnico}`).not.toMatch(tecnico)
    }
  })
})

// ── N02 ─────────────────────────────────────────────────────────────────────

describe("HU-075 N02 · con desánimo no hay «Va bien»", () => {
  it("N02 subgrupo «Va bien» + desánimo: la pantalla no dice «Va bien» y sí muestra el desánimo", async () => {
    montar(clasificacion(JUEZ_NO_DECIDIO), ["estoy por largar todo", "ya no me da la cabeza"])
    const desanimo = await screen.findByTestId("senales-desanimo")
    expect(desanimo).toHaveTextContent("estoy por largar todo")
    expect(document.body.textContent).not.toMatch(/Va bien/i)
  })

  it("N02 con el modo viejo «investigador» guardado, el desánimo se ve igual y sin «Va bien»", async () => {
    window.localStorage.setItem("analytics-view-mode", "investigador")
    montar(clasificacion({ regimen_llm: regimenOk("REFLEXIVA") }), ["me rindo"])
    const desanimo = await screen.findByTestId("senales-desanimo")
    expect(desanimo).toHaveTextContent("me rindo")
    expect(document.body.textContent).not.toMatch(/Va bien/i)
  })
})

// ── C08 ─────────────────────────────────────────────────────────────────────

describe("HU-075 C08 · el episodio con tildes", () => {
  it("C08 no hay palabras sin tilde en la pantalla del episodio", async () => {
    montar(clasificacion({ regimen_llm: regimenOk("SUPERFICIAL") }), ["me rindo"])
    await screen.findByTestId("veredicto-principal")
    await waitFor(() => expect(document.body.textContent).toMatch(/desánimo/i))
    expect(palabrasSinTilde(document.body.textContent ?? "")).toEqual([])
  })
})
