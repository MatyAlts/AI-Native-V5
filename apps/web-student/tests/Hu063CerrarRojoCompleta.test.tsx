/**
 * Aceptación HU-063 (orquestador, antes de construir; el constructor no la
 * modifica). Criterios acordados con Juani el 30/11/2026: decisión P1 = C.
 *
 * C01  Cerrar con pruebas en rojo sigue avisando antes, en el modal de la
 *      plataforma: «Todavía no pasan todas las pruebas», con «Volver al
 *      ejercicio» y «Cerrar igual».
 * C02  «Cerrar igual» deja el ejercicio COMPLETADO: un PATCH con
 *      `completado: true` (uno solo), que lleva cuántas pruebas públicas
 *      pasaron en el último Probar (`pruebas_pasadas`, `pruebas_total`). Así
 *      el servidor desbloquea el siguiente ejercicio.
 * C03  El cierre con pruebas en rojo no dice «Resolviste el ejercicio»: dice
 *      que se cerró y que las pruebas no pasaron todas.
 * N01  Cerrar con todo en verde es como hoy: sin aviso, completado (con
 *      2/2 en el PATCH) y «Resolviste el ejercicio».
 * N02  Cerrar sin haber corrido Probar sigue mostrando su aviso propio
 *      («Todavía no probaste tu código»); «Cerrar igual» también completa,
 *      sin conteo de pruebas.
 * N03  Un ejercicio sin pruebas públicas cierra como hoy: sin aviso y
 *      completado.
 *
 * C04 (reabrir y cerrar nunca descompleta) y C05 (el docente ve «1/3
 * pruebas») tienen su aceptación en evaluation-service y en web-teacher.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { TestCasePublic } from "../src/lib/api"
import { EpisodeView } from "../src/pages/EpisodePage"
import { editoresCreados, resetMonacoMock } from "./_monacoMock"
import { type PyodideFake, type ResultadoCasoFalso, instalarPyodideFake } from "./_pyodideFake"

const TAREA = "tp-hu063"
const EP = "ep-hu063"
const ENTREGA = "entrega-hu063"
const ENTREGA_NUEVA = "entrega-hu063-nueva"
const COMISION = "com-hu063"
const ORDEN = 2
const EJ = "ej-hu063"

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

const patchesCompletado = (ll: Llamada[]) =>
  completados(ll).map((l) => JSON.parse(l.body) as Record<string, unknown>)

async function cerrarIgual(texto: RegExp) {
  const dialogo = await advertencia(texto)
  await act(async () => {
    fireEvent.click(within(dialogo).getByRole("button", { name: /cerrar igual/i }))
  })
}

describe("HU-063 C01 · con pruebas en rojo sigue el aviso", () => {
  it("muestra «Todavía no pasan todas las pruebas» con las dos opciones y no cierra todavía", async () => {
    const { llamadas, vista } = montar()
    await escribir("print(int(input()) + int(input()))")
    await probar(UNO_FALLA)
    await tocarCerrar(vista)
    const dialogo = await advertencia(/Todavía no pasan todas las pruebas/i)
    expect(within(dialogo).getByRole("button", { name: /volver al ejercicio/i })).toBeTruthy()
    expect(within(dialogo).getByRole("button", { name: /cerrar igual/i })).toBeTruthy()
    expect(cierres(llamadas)).toHaveLength(0)
    expect(completados(llamadas)).toHaveLength(0)
  })
})

describe("HU-063 C02 · «Cerrar igual» completa el ejercicio", () => {
  it("cierra y marca completado UNA vez, con 1 de 2 pruebas", async () => {
    const { llamadas, vista } = montar()
    await escribir("print(int(input()) + int(input()))")
    await probar(UNO_FALLA)
    await tocarCerrar(vista)
    await cerrarIgual(/Todavía no pasan todas las pruebas/i)
    await waitFor(() => expect(cierres(llamadas)).toHaveLength(1))
    await waitFor(() => expect(completados(llamadas)).toHaveLength(1))
    const body = patchesCompletado(llamadas)[0]
    expect(body?.completado).toBe(true)
    expect(body?.pruebas_pasadas).toBe(1)
    expect(body?.pruebas_total).toBe(2)
    // Reflexión y vuelta al TP: ningún camino lo marca por segunda vez ni lo
    // desmarca.
    await enviarReflexion()
    const volver = await screen.findByRole("button", { name: /volver al tp/i })
    await act(async () => {
      fireEvent.click(volver)
    })
    expect(completados(llamadas)).toHaveLength(1)
    const desmarcados = llamadas.filter(
      (l) =>
        l.method === "PATCH" &&
        l.url.includes("/ejercicio/") &&
        (JSON.parse(l.body || "{}") as { completado?: boolean }).completado === false,
    )
    expect(desmarcados).toHaveLength(0)
  })

  it("cuenta el ÚLTIMO Probar: pasó todo y después falló, manda 1 de 2", async () => {
    const { llamadas, vista } = montar()
    await escribir("print(int(input()) + int(input()))")
    await probar(TODO_PASA)
    await probar(UNO_FALLA)
    await tocarCerrar(vista)
    await cerrarIgual(/Todavía no pasan todas las pruebas/i)
    await waitFor(() => expect(completados(llamadas)).toHaveLength(1))
    expect(patchesCompletado(llamadas)[0]?.pruebas_pasadas).toBe(1)
  })
})

describe("HU-063 C03 · el cierre en rojo no felicita", () => {
  it("no dice «Resolviste el ejercicio» y dice que las pruebas no pasaron todas", async () => {
    const { llamadas, vista } = montar({ appropriation: "apropiacion_superficial" })
    await escribir("print(int(input()) + int(input()))")
    await probar(UNO_FALLA)
    await tocarCerrar(vista)
    await cerrarIgual(/Todavía no pasan todas las pruebas/i)
    await waitFor(() => expect(cierres(llamadas)).toHaveLength(1))
    await enviarReflexion()
    await screen.findByRole("button", { name: /volver al tp/i })
    const texto = document.body.textContent ?? ""
    expect(texto).not.toMatch(/Resolviste el ejercicio/i)
    expect(texto).toMatch(/no pasaron todas las pruebas/i)
  })
})

describe("HU-063 N01 · en verde, como hoy", () => {
  it("sin aviso, completado con 2 de 2 y «Resolviste el ejercicio»", async () => {
    const { llamadas, vista } = montar({ appropriation: "apropiacion_superficial" })
    await escribir("print(int(input()) + int(input()))")
    await probar(TODO_PASA)
    await tocarCerrar(vista)
    await waitFor(() => expect(cierres(llamadas)).toHaveLength(1))
    expect(screen.queryByText(/Todavía no (pasan|probaste)/i)).toBeNull()
    await waitFor(() => expect(completados(llamadas)).toHaveLength(1))
    const body = patchesCompletado(llamadas)[0]
    expect(body?.pruebas_pasadas).toBe(2)
    expect(body?.pruebas_total).toBe(2)
    await enviarReflexion()
    expect(await screen.findByText(/Resolviste el ejercicio/i)).toBeTruthy()
  })
})

describe("HU-063 N02 · sin haber probado, su aviso propio", () => {
  it("avisa «Todavía no probaste tu código»; «Cerrar igual» completa sin conteo", async () => {
    const { llamadas, vista } = montar()
    await escribir("print(int(input()) + int(input()))")
    await tocarCerrar(vista)
    await cerrarIgual(/Todavía no probaste tu código/i)
    await waitFor(() => expect(cierres(llamadas)).toHaveLength(1))
    await waitFor(() => expect(completados(llamadas)).toHaveLength(1))
    const body = patchesCompletado(llamadas)[0]
    expect(body?.pruebas_total ?? null).toBeNull()
    expect(body?.pruebas_pasadas ?? null).toBeNull()
  })
})

describe("HU-063 N03 · sin pruebas públicas, como hoy", () => {
  it("cierra sin aviso y queda completado", async () => {
    const { llamadas, vista } = montar({ testCases: SOLO_OCULTOS })
    await escribir("print('hola')")
    await tocarCerrar(vista)
    await waitFor(() => expect(cierres(llamadas)).toHaveLength(1))
    expect(screen.queryByText(/Todavía no (pasan|probaste)/i)).toBeNull()
    await waitFor(() => expect(completados(llamadas)).toHaveLength(1))
  })
})
