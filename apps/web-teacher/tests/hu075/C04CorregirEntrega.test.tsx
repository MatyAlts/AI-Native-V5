/**
 * Aceptación HU-075 · C04, C04b y C09 en «Corregir entrega» (orquestador,
 * antes de construir; el constructor no la modifica).
 *
 * C04  En el encabezado de cada ejercicio: pruebas, veredicto del juez en
 *      palabras simples y marca de desánimo; enlace «Ver cómo trabajó» en
 *      lugar de «Ver niveles N1-N4»; una sola nota sugerida; publicar pide
 *      confirmación con lo que verá el alumno.
 * C04b Flujo en tres pasos visibles: «La IA corrige», «Vos revisás»,
 *      «Publicás». En «Vos revisás» la propuesta de la IA por criterio
 *      (puntaje y comentario) ya está cargada, con «Aceptar» o cambiar; el
 *      ejercicio cuenta como revisado solo cuando el docente lo acepta. Siempre
 *      se ve en qué paso está y cuántos ejercicios faltan revisar.
 *
 * Contrato observable que fija esta prueba (lo demás es libre):
 *   - El paso actual lleva `aria-current="step"` y contiene su nombre.
 *   - El avance de la revisión se lee «Revisaste X de N».
 *   - Aceptar un ejercicio es un botón cuyo nombre empieza con «Aceptar».
 *   - Publicar es un botón cuyo nombre contiene «Publicar»; abre un diálogo
 *     (`role="dialog"`) con la nota y la devolución, y recién el botón de
 *     confirmación de ese diálogo llama a `POST /entregas/{id}/calificar`.
 *   - Siguen los `data-testid` que ya existían y usan otras aceptaciones
 *     (HU-013): `entrega-drill-btn`, `ej-estado-{orden}`,
 *     `criterio-puntaje-{clave}`, `nota-final-input`, `feedback-input`.
 *
 * Datos con la forma real: entrega (`EntregaDocente`), ejercicios del TP,
 * `GET /correccion-ia` (`{correcciones}`), `GET /classifications/{ep}`,
 * `GET /n-level-distribution` (con `desanimo`) y
 * `GET /analytics/student/{s}/episodes` (con `desanimo` y `sin_veredicto`).
 * El constructor elige de cuál leer; están todos servidos.
 */
import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { CorreccionIA } from "../../src/lib/api"
import { CorreccionesView } from "../../src/views/CorreccionesView"
import { renderWithRouter, setupFetchMock } from "../_mocks"
import { esperarSoloEndpointsExistentes, palabrasSinTilde, registrarPedidos } from "./_hu075"

const COM = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
const TAREA = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
const ENTREGA = "cccccccc-cccc-cccc-cccc-cccccccccccc"
const ALUMNA = "b1b1b1b1-0001-0001-0001-000000000003"
const EP1 = "e1e1e1e1-0000-4000-8000-000000000001"
const EP2 = "e2e2e2e2-0000-4000-8000-000000000002"
const getToken = () => Promise.resolve("dev-token")

function entrega(over: Record<string, unknown> = {}) {
  return {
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
      {
        orden: 2,
        completado: true,
        episode_id: EP2,
        ejercicio_id: "ej-2",
        completed_at: "2026-12-01T17:49:00Z",
        pruebas_pasadas: 0,
        pruebas_total: 1,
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
    ...over,
  }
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

const TITULOS: Record<number, string> = { 1: "Par o impar", 2: "Calculadora" }

const tpEj = (n: number) => ({
  id: `tpej-${n}`,
  tarea_practica_id: TAREA,
  ejercicio_id: `ej-${n}`,
  orden: n,
  peso_en_tp: "0.50",
  ejercicio: {
    id: `ej-${n}`,
    titulo: TITULOS[n],
    rubrica: {
      criterios: [
        { nombre: "Condición correcta", descripcion: "", puntaje_max: "5" },
        { nombre: "Salida esperada", descripcion: "", puntaje_max: "5" },
      ],
    },
  },
})

function correccion(n: 1 | 2): CorreccionIA {
  const desglose =
    n === 1
      ? [
          {
            nombre: "Condición correcta",
            puntaje: 3,
            max_puntaje: 5,
            justificacion: "Usa bien el resto de la división",
          },
          {
            nombre: "Salida esperada",
            puntaje: 4,
            max_puntaje: 5,
            justificacion: "Falta el texto final",
          },
        ]
      : [
          {
            nombre: "Condición correcta",
            puntaje: 2,
            max_puntaje: 5,
            justificacion: "Falta la opción inválida",
          },
          {
            nombre: "Salida esperada",
            puntaje: 1,
            max_puntaje: 5,
            justificacion: "No muestra el resultado",
          },
        ]
  return {
    id: `corr-${n}`,
    entrega_id: ENTREGA,
    tp_ejercicio_id: `ej-${n}`,
    orden: n,
    estado: "done",
    rubrica_id: "nativa:v1",
    nota_100: n === 1 ? 70 : 30,
    desglose,
    tests_snapshot: { compila: true, ejecutado: true, total: 2, passed: n === 1 ? 2 : 0 },
    artefacto_sha256: "a".repeat(64),
    error_code: null,
    error_detail: null,
    es_infraestructura: false,
    external_correccion_id: null,
    tiene_pdf: false,
    created_at: "2026-12-01T17:55:00Z",
    finished_at: "2026-12-01T17:55:10Z",
  } as unknown as CorreccionIA
}

const nLevel = (ep: string, desanimo: string[]) => ({
  episode_id: ep,
  labeler_version: "1.3.0",
  distribution_seconds: { N1: 30, N2: 60, N3: 15, N4: 45, meta: 5 },
  distribution_ratio: { N1: 0.19, N2: 0.39, N3: 0.1, N4: 0.29, meta: 0.03 },
  total_events_per_level: { N1: 2, N2: 3, N3: 1, N4: 4, meta: 2 },
  desanimo,
})

const regimenSuperficial = {
  estado: "ok",
  regimen: "SUPERFICIAL",
  confianza: 0.85,
  raw: {
    d1_verbalizacion: { valor: "presente", localizador: "mensaje 2", cita: "quiero ver si es par" },
    d2_verificacion: { valor: "ausente", localizador: "", cita: "" },
    d3_justificacion: { valor: "ausente", localizador: "", cita: "" },
    d4_autonomia: { valor: "oraculo", localizador: "mensaje 4", cita: "pasame el código" },
    regimen: "SUPERFICIAL",
    confianza: 0.85,
    justificacion_global: "Pidió el código y lo usó.",
    es_frontera: false,
    frontera_entre: [],
  },
  razon: "",
  model_used: "m",
  prompt_version: "mtac_v2_juez_v3.1.0",
  juez_version: "v3",
}

const clasificacionEp1 = {
  episode_id: EP1,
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
  subgrupo: {
    key: "dependiente_sobreuso",
    label: "Dependiente (sobreuso)",
    accion_docente: "Intervenir",
    eje: "pasiva",
    dimensiones: { autonomia: 0.2, experimentacion: 0.2, persistencia: 1, foco: 1 },
  },
  regimen_llm: regimenSuperficial,
  pasiva_por_sobreuso: false,
  sin_veredicto: false,
  needs_review_reason: null,
}

const clasificacionEp2 = {
  ...clasificacionEp1,
  episode_id: EP2,
  appropriation: "apropiacion_reflexiva",
  subgrupo: {
    key: "colaborador_reflexivo",
    label: "Colaborador reflexivo",
    accion_docente: "Va bien",
    eje: "reflexiva",
    dimensiones: { autonomia: 0.6, experimentacion: 0.6, persistencia: 1, foco: 1 },
  },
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
  sin_veredicto: true,
  needs_review_reason: "juez_v3_inconsistente: El régimen del modelo no respeta la regla",
}

const episodiosAlumna = {
  student_pseudonym: ALUMNA,
  comision_id: COM,
  n_episodes: 2,
  episodes: [
    {
      episode_id: EP1,
      problema_id: TAREA,
      estado: "closed",
      tarea_codigo: "TP 3",
      tarea_titulo: "Estructuras condicionales",
      template_id: null,
      unidad_id: null,
      unidad_nombre: null,
      opened_at: "2026-12-01T17:30:00Z",
      closed_at: "2026-12-01T17:40:00Z",
      events_count: 20,
      appropriation: "apropiacion_superficial",
      subgrupo_key: "dependiente_sobreuso",
      pasiva_por_sobreuso: false,
      classified_at: "2026-12-01T17:41:00Z",
      ejercicio_id: "ej-1",
      sin_veredicto: false,
      desanimo: [],
    },
    {
      episode_id: EP2,
      problema_id: TAREA,
      estado: "closed",
      tarea_codigo: "TP 3",
      tarea_titulo: "Estructuras condicionales",
      template_id: null,
      unidad_id: null,
      unidad_nombre: null,
      opened_at: "2026-12-01T17:41:00Z",
      closed_at: "2026-12-01T17:49:00Z",
      events_count: 14,
      appropriation: "apropiacion_reflexiva",
      subgrupo_key: "colaborador_reflexivo",
      pasiva_por_sobreuso: false,
      classified_at: "2026-12-01T17:50:00Z",
      ejercicio_id: "ej-2",
      sin_veredicto: true,
      desanimo: ["estoy por largar todo"],
    },
  ],
}

function montar(correcciones: CorreccionIA[], over: Record<string, unknown> = {}) {
  const e = entrega(over)
  setupFetchMock({
    "/correccion-ia": () => ({ correcciones }),
    "/calificacion": { ok: false, status: 404, body: () => ({ detail: "no" }) },
    "/artefacto": () => ({
      entrega_id: ENTREGA,
      tarea_practica_id: TAREA,
      student_pseudonym: ALUMNA,
      submitted_at: e.submitted_at,
      artefacto_sha256: null,
      legacy: false,
      artefactos: [],
    }),
    "/students/profiles": () => [
      {
        student_pseudonym: ALUMNA,
        full_name: "Carla Gómez",
        email: "c@utn.edu.ar",
        updated_at: null,
      },
    ],
    [`/api/v1/classifications/${EP1}`]: () => clasificacionEp1,
    [`/api/v1/classifications/${EP2}`]: () => clasificacionEp2,
    [`/episode/${EP1}/n-level-distribution`]: () => nLevel(EP1, []),
    [`/episode/${EP2}/n-level-distribution`]: () => nLevel(EP2, ["estoy por largar todo"]),
    "/episodes?comision_id": () => episodiosAlumna,
    "/api/v1/audit/episodes/": () => ({ id: EP1, estado: "closed", events: [] }),
    "/ejercicios": () => [tpEj(1), tpEj(2)],
    "/api/v1/entregas/conteos": () => ({
      draft: 0,
      submitted: e.estado === "submitted" ? 1 : 0,
      graded: 0,
      returned: e.estado === "returned" ? 1 : 0,
      reentregas: 0,
    }),
    "/api/v1/entregas": () => ({ data: [e], meta: { cursor_next: null } }),
    "/api/v1/tareas-practicas/": () => tarea,
  })
  const pedidos = registrarPedidos()
  renderWithRouter(<CorreccionesView comisionId={COM} getToken={getToken} />)
  return pedidos
}

async function abrirEntrega() {
  const btn = await screen.findByTestId("entrega-drill-btn")
  fireEvent.click(btn)
  await screen.findByTestId("ej-estado-1")
}

beforeEach(() => {
  window.localStorage.clear()
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

// ── C04 · encabezado de cada ejercicio ────────────────────────────────────────

describe("HU-075 C04 · encabezado de cada ejercicio", () => {
  it("C04 muestra las pruebas de cada ejercicio, también cuando pasaron todas", async () => {
    montar([])
    await abrirEntrega()
    await waitFor(() =>
      expect(screen.getByTestId("ej-estado-1")).toHaveTextContent(
        /2\s*(de|\/)\s*2\s*pruebas?|pruebas?\D{0,12}2\s*(de|\/)\s*2/i,
      ),
    )
    expect(screen.getByTestId("ej-estado-2")).toHaveTextContent(
      /0\s*(de|\/)\s*1\s*pruebas?|pruebas?\D{0,12}0\s*(de|\/)\s*1/i,
    )
  })

  it("C04 muestra el veredicto del juez en palabras simples", async () => {
    montar([])
    await abrirEntrega()
    const ej1 = screen.getByTestId("ej-estado-1")
    await waitFor(() => expect(ej1).toHaveTextContent(/Superficial/))
    expect(ej1.textContent).not.toMatch(/SUPERFICIAL|apropiacion_|Dependiente \(sobreuso\)/)
  })

  it("C04 sin veredicto del juez no muestra la etiqueta del contador", async () => {
    montar([])
    await abrirEntrega()
    const ej2 = screen.getByTestId("ej-estado-2")
    await waitFor(() => expect(ej2).toHaveTextContent(/sin veredicto|sin poder evaluar/i))
    expect(ej2.textContent).not.toMatch(/Colaborador reflexivo|Va bien/)
  })

  it("C04 marca el desánimo en el ejercicio donde lo hubo, y solo ahí", async () => {
    montar([])
    await abrirEntrega()
    await waitFor(() => expect(screen.getByTestId("ej-estado-2")).toHaveTextContent(/desánimo/i))
    expect(screen.getByTestId("ej-estado-1")).not.toHaveTextContent(/desánimo/i)
  })

  it("C04 el enlace al episodio dice «Ver cómo trabajó» y no «Ver niveles N1-N4»", async () => {
    montar([])
    await abrirEntrega()
    await waitFor(() =>
      expect(
        screen.getAllByRole("link", { name: /Ver c[oó]mo trabaj[oó]/ }).length,
      ).toBeGreaterThan(0),
    )
    expect(screen.queryByText(/Ver niveles N1-N4/)).toBeNull()
    esperarSoloEndpointsExistentes()
  })
})

// ── C04 · una sola nota sugerida ─────────────────────────────────────────────

describe("HU-075 C04 · una sola nota sugerida", () => {
  it("C04 con la IA corrida y los criterios cargados hay un solo número sugerido", async () => {
    montar([correccion(1), correccion(2)])
    await abrirEntrega()
    await waitFor(() =>
      expect(screen.getAllByText(/nota sugerida|equivale a/i).length).toBeGreaterThan(0),
    )
    // Si todavía existe un botón para pasar los puntajes de la IA, se usa:
    // así se llega al estado en el que hoy aparecen las dos sugerencias.
    const completar = screen.queryByRole("button", { name: /Completar criterios/i })
    if (completar) fireEvent.click(completar)
    await new Promise((r) => setTimeout(r, 50))
    expect(screen.getAllByText(/nota sugerida|equivale a/i)).toHaveLength(1)
  })
})

// ── C04b · los tres pasos ─────────────────────────────────────────────────────

function pasoActual(): HTMLElement | null {
  return document.querySelector('[aria-current="step"]')
}

describe("HU-075 C04b · tres pasos visibles", () => {
  it("C04b se ven los tres pasos y, sin corrección de la IA, el actual es «La IA corrige»", async () => {
    montar([])
    await abrirEntrega()
    expect(screen.getAllByText(/La IA corrige/).length).toBeGreaterThan(0)
    expect(screen.getAllByText(/Vos revis[aá]s/).length).toBeGreaterThan(0)
    expect(screen.getAllByText(/Public[aá]s/).length).toBeGreaterThan(0)
    expect(pasoActual()).not.toBeNull()
    expect(pasoActual()).toHaveTextContent(/La IA corrige/)
    // Un solo botón para corregir todo.
    expect(screen.getAllByRole("button", { name: /Corregir todo con IA/i })).toHaveLength(1)
  })

  it("C04b con la IA corrida el paso actual es «Vos revisás» y dice «Revisaste 0 de 2»", async () => {
    montar([correccion(1), correccion(2)])
    await abrirEntrega()
    await waitFor(() => expect(pasoActual()).toHaveTextContent(/Vos revis[aá]s/))
    expect(document.body.textContent).toMatch(/Revisaste\s+0\s+de\s+2/)
    // El contador viejo daba por corregido lo que nadie revisó.
    expect(document.body.textContent).not.toMatch(/2 de 2 ejercicios corregidos/)
  })

  it("C04b la propuesta de la IA ya está cargada por criterio: puntaje y comentario", async () => {
    montar([correccion(1), correccion(2)])
    await abrirEntrega()
    await waitFor(() => expect(screen.getByTestId("criterio-puntaje-ej-1#0")).toHaveValue(3))
    expect(screen.getByTestId("criterio-puntaje-ej-1#1")).toHaveValue(4)
    expect(screen.getByDisplayValue("Usa bien el resto de la división")).toBeInTheDocument()
    expect(screen.getByDisplayValue("Falta el texto final")).toBeInTheDocument()
  })

  it("C04b un ejercicio cuenta como revisado solo al aceptarlo, no al cambiar un puntaje", async () => {
    const pedidos = montar([correccion(1), correccion(2)])
    await abrirEntrega()
    await waitFor(() => expect(document.body.textContent).toMatch(/Revisaste\s+0\s+de\s+2/))
    const puntaje = await screen.findByTestId("criterio-puntaje-ej-1#0")
    fireEvent.change(puntaje, { target: { value: "5" } })
    expect(document.body.textContent).toMatch(/Revisaste\s+0\s+de\s+2/)
    const aceptar = screen.getAllByRole("button", { name: /^Aceptar/ })
    fireEvent.click(aceptar[0] as HTMLElement)
    await waitFor(() => expect(document.body.textContent).toMatch(/Revisaste\s+1\s+de\s+2/))
    // Aceptar no publica nada.
    // HU-088: la propuesta de devolución es un POST que no guarda nada.
    // concurrencia-correcciones-docentes: el aviso de presencia (PUT/DELETE
    // /presencia) tampoco toca la nota ni la entrega.
    expect(
      pedidos.filter(
        (p) =>
          p.method !== "GET" &&
          !p.url.includes("/devolucion-propuesta") &&
          !p.url.includes("/presencia"),
      ),
    ).toEqual([])
  })

  it("C04b con los dos aceptados el paso actual es «Publicás»", async () => {
    montar([correccion(1), correccion(2)])
    await abrirEntrega()
    await waitFor(() =>
      expect(screen.getAllByRole("button", { name: /^Aceptar/ }).length).toBeGreaterThan(0),
    )
    fireEvent.click(screen.getAllByRole("button", { name: /^Aceptar/ })[0] as HTMLElement)
    await waitFor(() => expect(document.body.textContent).toMatch(/Revisaste\s+1\s+de\s+2/))
    fireEvent.click(screen.getAllByRole("button", { name: /^Aceptar/ })[0] as HTMLElement)
    await waitFor(() => expect(document.body.textContent).toMatch(/Revisaste\s+2\s+de\s+2/))
    expect(pasoActual()).toHaveTextContent(/Public[aá]s/)
  })
})

// ── C04 / C04b · publicar con confirmación ────────────────────────────────────

describe("HU-075 C04 · publicar pide confirmación con lo que verá el alumno", () => {
  it("C04 el diálogo muestra nota y devolución, y recién al confirmar se llama a /calificar", async () => {
    const pedidos = montar([correccion(1), correccion(2)])
    await abrirEntrega()
    await waitFor(() =>
      expect(screen.getAllByRole("button", { name: /^Aceptar/ }).length).toBeGreaterThan(0),
    )
    for (let i = 0; i < 2; i++) {
      const botones = screen.queryAllByRole("button", { name: /^Aceptar/ })
      if (botones[0]) fireEvent.click(botones[0])
    }
    fireEvent.change(screen.getByTestId("nota-final-input"), { target: { value: "6" } })
    fireEvent.change(screen.getByTestId("feedback-input"), {
      target: { value: "Muy bien el ejercicio 1; en el 2 te faltó mostrar el resultado." },
    })
    const publicar = screen.getAllByRole("button", { name: /Publicar/ })[0] as HTMLElement
    fireEvent.click(publicar)
    const dialogo = await screen.findByRole("dialog")
    expect(dialogo).toHaveTextContent(/\b6\b/)
    expect(dialogo).toHaveTextContent("Muy bien el ejercicio 1")
    const calificar = () => pedidos.filter((p) => p.method === "POST" && /\/calificar$/.test(p.url))
    expect(calificar()).toEqual([])
    fireEvent.click(within(dialogo).getByRole("button", { name: /Publicar|Confirmar/ }))
    await waitFor(() => expect(calificar()).toHaveLength(1))
    esperarSoloEndpointsExistentes()
  })
})

// ── C09 · estado de la entrega ────────────────────────────────────────────────

describe("HU-075 C09 · estado de la entrega con nombre propio", () => {
  it("C09 una reentrega dice «Reentregado» en el detalle", async () => {
    montar([], { es_reentrega: true, nota_final: 5 })
    await abrirEntrega()
    expect(screen.getAllByText(/Reentregado/).length).toBeGreaterThan(0)
  })
})

// ── C08 ─────────────────────────────────────────────────────────────────────

describe("HU-075 C08 · Corregir entrega con tildes", () => {
  it("C08 no hay palabras sin tilde en la pantalla de corrección", async () => {
    montar([correccion(1), correccion(2)])
    await abrirEntrega()
    await new Promise((r) => setTimeout(r, 100))
    expect(palabrasSinTilde(document.body.textContent ?? "")).toEqual([])
  })
})
