/**
 * Aceptación HU-071 (orquestador, antes de construir; el constructor no la
 * modifica). Juani pidió las historias de la corrida 03 el 30/11/2026
 * («hacelas mientras no estoy»).
 *
 * De dónde sale (verificado en producción el 30/11, TP3 ej 9 y corrida 03):
 * - Cerrar con «Cerrar igual» SIN haber escrito nada no marca el ejercicio
 *   (la guarda BUG-1 de `markEjercicioCompletedOnce`, que se mantiene), pero
 *   la pantalla decía «Tu docente lo va a ver así en la entrega».
 * - Cerrar un ejercicio de un TP ya entregado: el servidor responde 409 a
 *   propósito y la pantalla decía «No pudimos registrar el ejercicio… cerralo
 *   otra vez», que no sirve de nada.
 *
 * C01  Sin código escrito, el cierre dice que el ejercicio no quedó marcado
 *      porque no escribiste código, y no promete que el docente lo verá. No
 *      se manda ningún PATCH (BUG-1 intacto).
 * C02  Con el TP ya entregado (409 al marcar), el cierre dice que el TP ya
 *      fue entregado y no pide cerrarlo otra vez ni felicita.
 * N01  Una falla cualquiera al marcar (500) sigue diciendo «No pudimos
 *      registrar el ejercicio», como hoy.
 * N02  Con código y pruebas en rojo, «Cerrar igual» sigue completando y
 *      diciendo que el docente lo va a ver (HU-063 intacta).
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import type { TestCasePublic } from "../src/lib/api"
import { EpisodeView } from "../src/pages/EpisodePage"
import { editoresCreados, resetMonacoMock } from "./_monacoMock"
import { type PyodideFake, type ResultadoCasoFalso, instalarPyodideFake } from "./_pyodideFake"

const TAREA = "tp-hu071"
const EP = "ep-hu071"
const ENTREGA = "entrega-hu071"
const ENTREGA_NUEVA = "entrega-hu071-nueva"
const COMISION = "com-hu071"
const ORDEN = 2
const EJ = "ej-hu071"

const CASOS: TestCasePublic[] = [
  { id: "c1", name: "suma", type: "stdin_stdout", code: "2\n3", expected: "5", is_public: true },
  { id: "c2", name: "resta", type: "stdin_stdout", code: "5\n3", expected: "2", is_public: true },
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
  /** El TP ya fue entregado: el servidor responde 409 al marcar. */
  patchEntregado?: boolean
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
      if (op.patchEntregado) {
        return json({ detail: "No se puede modificar ejercicios en estado 'submitted'" }, 409)
      }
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

async function cerrarIgual(texto: RegExp) {
  const dialogo = await advertencia(texto)
  await act(async () => {
    fireEvent.click(within(dialogo).getByRole("button", { name: /cerrar igual/i }))
  })
}

async function pantallaFinal(): Promise<string> {
  await enviarReflexion()
  await screen.findByRole("button", { name: /volver al tp/i })
  return document.body.textContent ?? ""
}

describe("HU-071 C01 · sin código, no promete lo que no pasó", () => {
  it("dice que no quedó marcado porque no escribiste código y no manda PATCH", async () => {
    const { llamadas, vista } = montar()
    await probar(UNO_FALLA)
    await tocarCerrar(vista)
    await cerrarIgual(/Todavía no pasan todas las pruebas/i)
    await waitFor(() => expect(cierres(llamadas)).toHaveLength(1))
    const texto = await pantallaFinal()
    expect(texto).not.toMatch(/Tu docente lo va a ver/i)
    expect(texto).toMatch(/no quedó marcado/i)
    expect(texto).toMatch(/no escribiste código/i)
    expect(completados(llamadas)).toHaveLength(0)
  })
})

describe("HU-071 C02 · TP ya entregado", () => {
  it("dice que el TP ya fue entregado, sin pedir que lo cierre otra vez", async () => {
    const { llamadas, vista } = montar({ patchEntregado: true })
    await escribir("print(int(input()) + int(input()))")
    await probar(TODO_PASA)
    await tocarCerrar(vista)
    await waitFor(() => expect(cierres(llamadas)).toHaveLength(1))
    const texto = await pantallaFinal()
    expect(texto).toMatch(/ya fue entregado/i)
    expect(texto).not.toMatch(/cerralo otra vez/i)
    expect(texto).not.toMatch(/Resolviste el ejercicio/i)
  })
})

describe("HU-071 N01 · otra falla al marcar, como hoy", () => {
  it("sigue diciendo «No pudimos registrar el ejercicio»", async () => {
    const { llamadas, vista } = montar({ patchFalla: true })
    await escribir("print(int(input()) + int(input()))")
    await probar(TODO_PASA)
    await tocarCerrar(vista)
    await waitFor(() => expect(cierres(llamadas)).toHaveLength(1))
    const texto = await pantallaFinal()
    expect(texto).toMatch(/No pudimos registrar el ejercicio/i)
  })
})

describe("HU-071 N02 · con código y en rojo, HU-063 intacta", () => {
  it("completa una vez y dice que el docente lo va a ver", async () => {
    const { llamadas, vista } = montar()
    await escribir("print(int(input()) + int(input()))")
    await probar(UNO_FALLA)
    await tocarCerrar(vista)
    await cerrarIgual(/Todavía no pasan todas las pruebas/i)
    await waitFor(() => expect(completados(llamadas)).toHaveLength(1))
    const texto = await pantallaFinal()
    expect(texto).toMatch(/Tu docente lo va a ver/i)
  })
})
