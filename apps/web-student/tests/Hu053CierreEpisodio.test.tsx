/**
 * Aceptación HU-053 (orquestador, antes de construir; el constructor no la
 * modifica). Criterios acordados con Juani el 29/11/2026.
 *
 * Sale del informe de testing del tutor con alumnos simulados en producción
 * (hallazgos P1 y P2).
 *
 * C02  Cerrar con pruebas en rojo (opción B). Si el ejercicio tiene pruebas
 *      públicas y el último «Probar» del episodio no pasó todas (o el alumno
 *      nunca tocó Probar), al tocar «Cerrar episodio» aparece una advertencia
 *      en un modal de la plataforma (no un confirm nativo):
 *      «Todavía no pasan todas las pruebas» (o «Todavía no probaste tu
 *      código») con dos opciones: volver al ejercicio, o cerrar igual.
 *        - Volver al ejercicio: el episodio NO se cierra.
 *        - Cerrar igual: el episodio se cierra y NO aparece «Resolviste el
 *          ejercicio». (Opción B original: el ejercicio quedaba pendiente.
 *          Reemplazada por la HU-063, decisión P1 = C del 30/11/2026: ahora
 *          queda completado con el conteo de pruebas; ver
 *          Hu063CerrarRojoCompleta.test.tsx.)
 *      Si el último Probar pasó todo, el cierre es como hoy: sin advertencia
 *      y el ejercicio queda completado. Un ejercicio sin pruebas públicas
 *      cierra como hoy.
 * C03  Cierre que no registra. Si al cerrar no existe la entrega del TP del
 *      alumno (entró al ejercicio sin pasar por la página del TP, así que el
 *      episodio monta sin contexto de ejercicio pero su estado dice de qué
 *      ejercicio es), el cierre la crea (o la obtiene) con
 *      `POST /api/v1/entregas` y marca el ejercicio. Si registrar el
 *      ejercicio falla, el alumno ve un error claro («No pudimos registrar…»)
 *      en vez de un mensaje de éxito («Tu trabajo quedó registrado»,
 *      «Resolviste el ejercicio»).
 *
 * Alcance: Probar de Python (Pyodide). El de los lenguajes remotos (Java) no
 * pasa por `onTestsRun` y queda fuera de esta aceptación.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { TestCasePublic } from "../src/lib/api"
import { EpisodeView } from "../src/pages/EpisodePage"
import { editoresCreados, resetMonacoMock } from "./_monacoMock"
import { type PyodideFake, type ResultadoCasoFalso, instalarPyodideFake } from "./_pyodideFake"

const TAREA = "tp-hu053-cierre"
const EP = "ep-hu053-cierre"
const ENTREGA = "entrega-hu053"
const ENTREGA_NUEVA = "entrega-hu053-nueva"
const COMISION = "com-hu053"
const ORDEN = 2
const EJ = "ej-hu053"

const CASOS: TestCasePublic[] = [
  { id: "c1", name: "suma", type: "stdin_stdout", code: "2\n3", expected: "5", is_public: true },
  { id: "c2", name: "resta", type: "stdin_stdout", code: "5\n3", expected: "2", is_public: true },
]
const SOLO_OCULTOS: TestCasePublic[] = [
  { id: "h1", name: "oculto", type: "stdin_stdout", code: "1", expected: "1", is_public: false },
]

function caso(id: string, esperado: string, obtenido: string): ResultadoCasoFalso {
  return {
    id,
    name: id,
    type: "stdin_stdout",
    passed: esperado === obtenido,
    expected: esperado,
    actual: obtenido,
    comparacion: obtenido,
    stdin: "",
    error: null,
  }
}
const TODO_PASA = [caso("c1", "5", "5"), caso("c2", "2", "2")]
const UNO_FALLA = [caso("c1", "5", "5"), caso("c2", "2", "8")]

type Llamada = { url: string; method: string; body: string }

interface Opciones {
  testCases?: TestCasePublic[]
  /** Sin contexto: el alumno entró al episodio sin pasar por la página del TP. */
  sinContexto?: boolean
  patchFalla?: boolean
  crearEntregaFalla?: boolean
  appropriation?: string
}

function json(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
    text: async () => JSON.stringify(body),
  } as Response
}

let pyodide: PyodideFake | null = null

function montar(op: Opciones = {}) {
  const llamadas: Llamada[] = []
  pyodide = instalarPyodideFake()
  vi.stubGlobal("fetch", async (input: string | URL | Request, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input.toString()
    const method = (init?.method ?? "GET").toUpperCase()
    llamadas.push({ url, method, body: String(init?.body ?? "") })

    if (url.includes(`/api/v1/episodes/${EP}/close`)) return json({ ok: true })
    if (url.includes(`/api/v1/episodes/${EP}/reflection`)) return json({ seq: 9 }, 201)
    if (url.includes(`/api/v1/classify_episode/${EP}`)) {
      return json(
        {
          episode_id: EP,
          comision_id: COMISION,
          classifier_config_hash: "h",
          appropriation: op.appropriation ?? "apropiacion_superficial",
          appropriation_reason: "",
          ct_summary: null,
          ccd_mean: null,
          ccd_orphan_ratio: null,
          cii_stability: null,
          cii_evolution: null,
          is_current: true,
          subgrupo: null,
          pasiva_por_sobreuso: false,
        },
        201,
      )
    }
    if (url.includes("/api/v1/entregas/") && url.includes("/ejercicio/") && method === "PATCH") {
      if (op.patchFalla) return json({ detail: "caido" }, 500)
      return json({ id: url.includes(ENTREGA_NUEVA) ? ENTREGA_NUEVA : ENTREGA })
    }
    if (url.includes("/api/v1/entregas")) {
      if (method === "POST" && !url.includes("/submit")) {
        if (op.crearEntregaFalla) return json({ detail: "caido" }, 500)
        return json(
          {
            id: ENTREGA_NUEVA,
            tarea_practica_id: TAREA,
            comision_id: COMISION,
            estado: "draft",
            ejercicio_estados: [],
          },
          201,
        )
      }
      // El alumno no tiene entrega para este TP.
      if (method === "GET") return json({ data: [], meta: { cursor_next: null } })
    }
    if (url.includes(`/api/v1/tareas-practicas/${TAREA}/ejercicios`)) {
      return json([
        {
          id: "tpe-2",
          tarea_practica_id: TAREA,
          ejercicio_id: EJ,
          orden: ORDEN,
          peso_en_tp: "1.00",
          ejercicio: {
            id: EJ,
            titulo: "Sumar y restar",
            enunciado: "Leé dos números e imprimí la suma.",
            language: "python",
            inicial_codigo: null,
            test_cases: op.testCases ?? CASOS,
          },
        },
      ])
    }
    if (url.includes(`/api/v1/tareas-practicas/${TAREA}`)) {
      return json({
        id: TAREA,
        codigo: "TP",
        titulo: "TP",
        enunciado: "x",
        fecha_inicio: null,
        fecha_fin: null,
        peso: "1.00",
        estado: "published",
        version: 1,
        inicial_codigo: null,
        language: "python",
        permite_pausa: true,
      })
    }
    if (url.includes(`/api/v1/episodes/${EP}`) && method === "GET") {
      return json({
        episode_id: EP,
        tarea_practica_id: TAREA,
        comision_id: COMISION,
        estado: "open",
        opened_at: "2026-11-29T10:00:00Z",
        closed_at: null,
        last_code_snapshot: null,
        messages: [],
        notes: [],
        ejercicio_id: EJ,
        ejercicio_orden: ORDEN,
      })
    }
    return json({ data: [], meta: { cursor_next: null } })
  })
  const confirmar = vi.spyOn(window, "confirm").mockReturnValue(true)
  const vista = render(
    <EpisodeView
      episodeId={EP}
      onExit={() => {}}
      {...(op.sinContexto
        ? {}
        : {
            ejercicioContext: {
              entregaId: ENTREGA,
              ejercicioId: EJ,
              ejercicioOrden: ORDEN,
              tareaId: TAREA,
            },
          })}
    />,
  )
  return { llamadas, vista, confirmar }
}

const cierres = (ll: Llamada[]) =>
  ll.filter((l) => l.method === "POST" && l.url.includes(`/api/v1/episodes/${EP}/close`))
const completados = (ll: Llamada[]) =>
  ll.filter(
    (l) =>
      l.method === "PATCH" &&
      l.url.includes("/ejercicio/") &&
      (JSON.parse(l.body || "{}") as { completado?: boolean }).completado === true,
  )

async function escribir(texto: string) {
  await waitFor(() => expect(editoresCreados.length).toBeGreaterThanOrEqual(1))
  await act(async () => {
    editoresCreados[0]?.__tipear(texto)
  })
}

async function probar(resultados: ResultadoCasoFalso[]) {
  if (!pyodide) throw new Error("pyodide fake sin instalar")
  pyodide.resultadosDeTests = resultados
  const boton = () => screen.getAllByTestId("run-tests-button")[0] as HTMLButtonElement
  await waitFor(() => expect(boton().disabled).toBe(false))
  await act(async () => {
    boton().click()
  })
  const pasan = resultados.filter((r) => r.passed).length
  await waitFor(() =>
    expect(screen.getAllByTestId("tests-tab")[0]?.textContent).toContain(
      `${pasan}/${resultados.length}`,
    ),
  )
  await waitFor(() => expect(boton().textContent).not.toMatch(/Probando/))
}

async function tocarCerrar(vista: ReturnType<typeof render>) {
  const btn = await vista.findByTestId("close-episode-button")
  await act(async () => {
    fireEvent.click(btn)
  })
}

async function advertencia(texto: RegExp) {
  const dialogo = await screen.findByRole("dialog")
  await within(dialogo).findByText(texto)
  return dialogo
}

async function enviarReflexion() {
  const enviar = await screen.findByRole("button", { name: /^Enviar$/ })
  await act(async () => {
    fireEvent.click(enviar)
  })
}

beforeEach(() => {
  Element.prototype.scrollIntoView = () => {}
  resetMonacoMock()
  window.sessionStorage.clear()
  window.localStorage.clear()
  window.sessionStorage.setItem("active-episode-id", EP)
})
afterEach(() => {
  pyodide?.desinstalar()
  pyodide = null
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

// ── C02 ─────────────────────────────────────────────────────────────────────

describe("HU-053 C02 · cerrar con pruebas en rojo avisa antes", () => {
  it("nunca tocó Probar: advierte «Todavía no probaste tu código» y no cierra todavía", async () => {
    const { llamadas, vista, confirmar } = montar()
    await escribir("print(int(input()) + int(input()))")
    await tocarCerrar(vista)
    const dialogo = await advertencia(/Todavía no probaste tu código/i)
    expect(within(dialogo).getByRole("button", { name: /volver al ejercicio/i })).toBeTruthy()
    expect(within(dialogo).getByRole("button", { name: /cerrar igual/i })).toBeTruthy()
    expect(cierres(llamadas)).toHaveLength(0)
    expect(confirmar).not.toHaveBeenCalled()
  })

  it("último Probar con una prueba en rojo: advierte «Todavía no pasan todas las pruebas»", async () => {
    const { llamadas, vista, confirmar } = montar()
    await escribir("print(int(input()) + int(input()))")
    await probar(UNO_FALLA)
    await tocarCerrar(vista)
    const dialogo = await advertencia(/Todavía no pasan todas las pruebas/i)
    expect(within(dialogo).getByRole("button", { name: /volver al ejercicio/i })).toBeTruthy()
    expect(within(dialogo).getByRole("button", { name: /cerrar igual/i })).toBeTruthy()
    expect(cierres(llamadas)).toHaveLength(0)
    expect(confirmar).not.toHaveBeenCalled()
  })

  it("cuenta el ÚLTIMO Probar: pasó todo y después falló, advierte igual", async () => {
    const { vista } = montar()
    await escribir("print(int(input()) + int(input()))")
    await probar(TODO_PASA)
    await probar(UNO_FALLA)
    await tocarCerrar(vista)
    await advertencia(/Todavía no pasan todas las pruebas/i)
  })

  it("«Volver al ejercicio»: el episodio sigue abierto y no se marca nada", async () => {
    const { llamadas, vista } = montar()
    await escribir("print(int(input()) + int(input()))")
    await probar(UNO_FALLA)
    await tocarCerrar(vista)
    const dialogo = await advertencia(/Todavía no pasan todas las pruebas/i)
    await act(async () => {
      fireEvent.click(within(dialogo).getByRole("button", { name: /volver al ejercicio/i }))
    })
    await waitFor(() =>
      expect(screen.queryByText(/Todavía no pasan todas las pruebas/i)).toBeNull(),
    )
    expect(cierres(llamadas)).toHaveLength(0)
    expect(completados(llamadas)).toHaveLength(0)
    expect(screen.getAllByTestId("close-episode-button").length).toBeGreaterThan(0)
    expect(window.sessionStorage.getItem("active-episode-id")).toBe(EP)
  })

  // HU-063 (decisión C de Juani, 30/11/2026) reemplazó la opción B: «Cerrar
  // igual» ahora SÍ completa el ejercicio (una vez). Lo que se mantiene es que
  // no dice «Resolviste el ejercicio».
  it("«Cerrar igual»: cierra el episodio, completa el ejercicio una vez y no dice «Resolviste» (HU-063)", async () => {
    const { llamadas, vista } = montar({ appropriation: "apropiacion_superficial" })
    await escribir("print(int(input()) + int(input()))")
    await probar(UNO_FALLA)
    await tocarCerrar(vista)
    const dialogo = await advertencia(/Todavía no pasan todas las pruebas/i)
    await act(async () => {
      fireEvent.click(within(dialogo).getByRole("button", { name: /cerrar igual/i }))
    })
    await waitFor(() => expect(cierres(llamadas)).toHaveLength(1))
    // Reflexión enviada: con la clasificación superficial, hoy la pantalla de
    // cierre dice "Resolviste el ejercicio".
    await enviarReflexion()
    const volver = await screen.findByRole("button", { name: /volver al tp/i })
    expect(document.body.textContent ?? "").not.toMatch(/Resolviste el ejercicio/i)
    await act(async () => {
      fireEvent.click(volver)
    })
    expect(completados(llamadas)).toHaveLength(1)
  })

  // HU-063 (decisión C): sin haber probado, «Cerrar igual» también completa.
  it("«Cerrar igual» sin haber probado nunca: también queda completado, una vez (HU-063)", async () => {
    const { llamadas, vista } = montar()
    await escribir("print(int(input()) + int(input()))")
    await tocarCerrar(vista)
    const dialogo = await advertencia(/Todavía no probaste tu código/i)
    await act(async () => {
      fireEvent.click(within(dialogo).getByRole("button", { name: /cerrar igual/i }))
    })
    await waitFor(() => expect(cierres(llamadas)).toHaveLength(1))
    const saltar = await screen.findByRole("button", { name: /no quiero reflexionar/i })
    await act(async () => {
      fireEvent.click(saltar)
    })
    const volver = await screen.findByRole("button", { name: /volver al tp/i })
    await act(async () => {
      fireEvent.click(volver)
    })
    expect(completados(llamadas)).toHaveLength(1)
  })

  it("último Probar pasó todo: cierra sin advertencia y el ejercicio queda completado", async () => {
    const { llamadas, vista } = montar({ appropriation: "apropiacion_superficial" })
    await escribir("print(int(input()) + int(input()))")
    await probar(TODO_PASA)
    await tocarCerrar(vista)
    await waitFor(() => expect(cierres(llamadas)).toHaveLength(1))
    expect(screen.queryByText(/Todavía no (pasan|probaste)/i)).toBeNull()
    await waitFor(() => expect(completados(llamadas)).toHaveLength(1))
    // Control positivo del caso «Cerrar igual»: por este mismo camino la
    // pantalla de cierre sí dice "Resolviste el ejercicio".
    await enviarReflexion()
    expect(await screen.findByText(/Resolviste el ejercicio/i)).toBeTruthy()
  })

  it("ejercicio sin pruebas públicas: cierra como hoy, sin advertencia y completado", async () => {
    const { llamadas, vista } = montar({ testCases: SOLO_OCULTOS })
    await escribir("print('hola')")
    await tocarCerrar(vista)
    await waitFor(() => expect(cierres(llamadas)).toHaveLength(1))
    expect(screen.queryByText(/Todavía no (pasan|probaste)/i)).toBeNull()
    await waitFor(() => expect(completados(llamadas)).toHaveLength(1))
  })
})

// ── C03 ─────────────────────────────────────────────────────────────────────

describe("HU-053 C03 · el cierre registra el ejercicio o avisa que no pudo", () => {
  it("sin entrega (entró sin pasar por el TP): el cierre la crea y marca el ejercicio", async () => {
    const { llamadas, vista } = montar({ sinContexto: true, testCases: [] })
    await escribir("print('hola')")
    await tocarCerrar(vista)
    await waitFor(() => expect(cierres(llamadas)).toHaveLength(1))
    await waitFor(() =>
      expect(
        llamadas.some((l) => l.method === "POST" && /\/api\/v1\/entregas(\?|$)/.test(l.url)),
      ).toBe(true),
    )
    const creacion = llamadas.find(
      (l) => l.method === "POST" && /\/api\/v1\/entregas(\?|$)/.test(l.url),
    )
    expect(JSON.parse(creacion?.body ?? "{}")).toMatchObject({
      tarea_practica_id: TAREA,
      comision_id: COMISION,
    })
    await waitFor(() => expect(completados(llamadas)).toHaveLength(1))
    const marcado = completados(llamadas)[0]
    expect(marcado?.url).toContain(`/api/v1/entregas/${ENTREGA_NUEVA}/ejercicio/${ORDEN}`)
    expect(JSON.parse(marcado?.body ?? "{}")).toMatchObject({
      completado: true,
      episode_id: EP,
      ejercicio_id: EJ,
    })
  })

  it("si marcar el ejercicio falla, el alumno ve un error claro y no el mensaje de éxito", async () => {
    const { llamadas, vista } = montar({ patchFalla: true, testCases: [] })
    await escribir("print('hola')")
    await tocarCerrar(vista)
    await waitFor(() => expect(cierres(llamadas)).toHaveLength(1))
    const saltar = await screen.findByRole("button", { name: /no quiero reflexionar/i })
    await act(async () => {
      fireEvent.click(saltar)
    })
    expect(await screen.findByText(/No (pudimos|se pudo) registrar/i)).toBeTruthy()
    expect(document.body.textContent ?? "").not.toMatch(/Tu trabajo qued[oó] registrado/i)
  })

  it("si marcar falla y la reflexión se envía, tampoco dice «Resolviste el ejercicio»", async () => {
    const { llamadas, vista } = montar({
      patchFalla: true,
      testCases: [],
      appropriation: "apropiacion_superficial",
    })
    await escribir("print('hola')")
    await tocarCerrar(vista)
    await waitFor(() => expect(cierres(llamadas)).toHaveLength(1))
    await enviarReflexion()
    expect(await screen.findByText(/No (pudimos|se pudo) registrar/i)).toBeTruthy()
    expect(document.body.textContent ?? "").not.toMatch(/Resolviste el ejercicio/i)
  })

  it("si no se puede crear la entrega, también avisa en vez de felicitar", async () => {
    const { llamadas, vista } = montar({
      sinContexto: true,
      crearEntregaFalla: true,
      testCases: [],
    })
    await escribir("print('hola')")
    await tocarCerrar(vista)
    await waitFor(() => expect(cierres(llamadas)).toHaveLength(1))
    const saltar = await screen.findByRole("button", { name: /no quiero reflexionar/i })
    await act(async () => {
      fireEvent.click(saltar)
    })
    expect(await screen.findByText(/No (pudimos|se pudo) registrar/i)).toBeTruthy()
    expect(document.body.textContent ?? "").not.toMatch(/Tu trabajo qued[oó] registrado/i)
  })
})
