/**
 * Aceptación HU-053 (orquestador, antes de construir; el constructor no la
 * modifica). Criterios acordados con Juani el 29/11/2026.
 *
 * Sale del informe de testing del tutor con alumnos simulados en producción
 * (hallazgo M1).
 *
 * C01  El alumno nunca ve las etiquetas internas del método que a veces
 *      escribe el modelo del tutor:
 *        - «(N1)»…«(N4)» al principio de la respuesta (ignorando espacios);
 *        - segmentos entre corchetes con nombres de fases o movimientos del
 *          método socrático: «[Inicia el movimiento de Aporia]»,
 *          «[Profundiza con Elenchos y Cerrar el lazo (parcial)]»,
 *          «[Cierra el lazo (completo)]» (palabras clave: Aporia/Aporía,
 *          Elenchos, Mayéutica, lazo, movimiento, fase).
 *      El filtro es de PRESENTACIÓN en el chat del alumno: vale para los
 *      mensajes hidratados del episodio y para los que llegan por streaming.
 *      Lo que guarda la traza (CTR) no cambia: acá no se toca.
 * N01  El filtro NO toca código ni corchetes legítimos: `a[1]`, `v[i] <- 3`,
 *      `Dimension v[5]`, `[1, 2, 3]`, una indexación con una variable que se
 *      llame como una palabra clave (`historial[movimiento]`), ni un «(N3)»
 *      que no esté al principio de la respuesta.
 *
 * Forma pedida al constructor: una función pura exportada
 * `limpiarEtiquetasTutor(texto: string): string` en
 * `src/lib/etiquetasTutor.ts`, y que el chat del episodio la use al mostrar
 * cada mensaje del tutor. La función se carga con `import.meta.glob` para que,
 * mientras no exista, este archivo falle por ASERCIÓN y no por import.
 */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { EpisodeView } from "../src/pages/EpisodePage"
import { setupFetchMock } from "./_mocks"
import { editoresCreados, resetMonacoMock } from "./_monacoMock"

type Limpiador = (texto: string) => string

const modulos = import.meta.glob<{ limpiarEtiquetasTutor?: Limpiador }>(
  "../src/lib/etiquetasTutor.ts",
  { eager: true },
)

function limpiador(): Limpiador {
  const fn = Object.values(modulos)[0]?.limpiarEtiquetasTutor
  expect(fn, "falta limpiarEtiquetasTutor en src/lib/etiquetasTutor.ts").toBeTypeOf("function")
  return fn as Limpiador
}

// ── La función pura ─────────────────────────────────────────────────────────

describe("HU-053 C01 · limpiarEtiquetasTutor quita las etiquetas internas", () => {
  it.each([
    ["(N1) ¿Qué te pide el enunciado?", "¿Qué te pide el enunciado?"],
    ["(N2)¿Qué valor tiene x al final?", "¿Qué valor tiene x al final?"],
    ["  (N3) Probá correrlo con 5.", "Probá correrlo con 5."],
    ["\n(N4)\n¿Por qué elegiste un while?", "¿Por qué elegiste un while?"],
  ])("nivel al principio: %j", (entrada, esperado) => {
    expect(limpiador()(entrada).trim()).toBe(esperado)
  })

  it.each([
    ["[Inicia el movimiento de Aporia] Si x vale 3, ¿qué imprime?", "Si x vale 3, ¿qué imprime?"],
    [
      "[Profundiza con Elenchos y Cerrar el lazo (parcial)] ¿Y si fuera negativo?",
      "¿Y si fuera negativo?",
    ],
    ["Muy bien, lo encontraste. [Cierra el lazo (completo)]", "Muy bien, lo encontraste."],
    ["[Aporía] ¿Qué pasa con el último número?", "¿Qué pasa con el último número?"],
    ["[Mayéutica] Contame cómo lo pensaste.", "Contame cómo lo pensaste."],
    ["[Fase 2: exploración] ¿Qué probaste?", "¿Qué probaste?"],
  ])("segmento del método: %j", (entrada, esperado) => {
    const limpio = limpiador()(entrada)
    expect(limpio.trim()).toBe(esperado)
  })

  it("nivel y segmento juntos: no queda ninguno", () => {
    const limpio = limpiador()(
      "(N3) [Inicia el movimiento de Aporia] ¿Qué pasa si el usuario ingresa 0?",
    )
    expect(limpio).not.toMatch(/\(N[1-4]\)/)
    expect(limpio).not.toMatch(/Aporia|movimiento/i)
    expect(limpio.trim()).toBe("¿Qué pasa si el usuario ingresa 0?")
  })

  it("un segmento en el medio de un párrafo se va sin pegar las palabras", () => {
    const limpio = limpiador()(
      "Bien pensado. [Profundiza con Elenchos] ¿Qué pasa con el 10?\n\nSeguí probando.",
    )
    expect(limpio).not.toMatch(/Elenchos/)
    expect(limpio).toMatch(/Bien pensado\.\s+¿Qué pasa con el 10\?/)
    expect(limpio).toContain("Seguí probando.")
  })
})

describe("HU-053 N01 · limpiarEtiquetasTutor no toca código ni corchetes legítimos", () => {
  it.each([
    "Fijate qué devuelve `a[1]` en tu lista.",
    "En PSeInt: `v[i] <- 3` asigna en la posición i.",
    "Declarás el arreglo con `Dimension v[5]`.",
    "Probá con la lista [1, 2, 3] y mirá qué imprime.",
    "Si ponés `historial[movimiento]`, ¿qué índice usás?",
    "```python\nlazo = [1, 2, 3]\nprint(lazo[0])\n```",
    "Eso que hiciste es parecido a (N3) en la tabla, pero no igual.",
    "La respuesta (N2) del ejercicio anterior no aplica acá.",
    "¿Qué valor tiene x?",
  ])("queda igual: %j", (texto) => {
    expect(limpiador()(texto)).toBe(texto)
  })

  it("solo quita el nivel del principio, no uno que aparece después", () => {
    const limpio = limpiador()("(N1) Mirá la fila que dice (N3) en la tabla.")
    expect(limpio.trim()).toBe("Mirá la fila que dice (N3) en la tabla.")
  })

  it("un (N5) o (N0) no es un nivel del método: queda", () => {
    expect(limpiador()("(N5) texto")).toBe("(N5) texto")
    expect(limpiador()("(N0) texto")).toBe("(N0) texto")
  })
})

// ── El chat del episodio la usa ─────────────────────────────────────────────

const EP = "ep-hu053-etiquetas"
const TAREA = "tp-hu053-etiquetas"

function sse(eventos: unknown[]): Response {
  const encoder = new TextEncoder()
  // Partido a propósito en el medio de la etiqueta: el filtro tiene que mirar
  // el texto acumulado, no cada pedazo suelto.
  const lineas = eventos.map((e) => `data: ${JSON.stringify(e)}\n`)
  let i = 0
  return {
    ok: true,
    status: 200,
    body: {
      getReader: () => ({
        read: async () => {
          if (i >= lineas.length) return { done: true, value: undefined }
          const value = encoder.encode(lineas[i] ?? "")
          i++
          return { done: false, value }
        },
        releaseLock: () => {},
        cancel: async () => {},
      }),
    },
  } as unknown as Response
}

function montar(mensajes: { role: "user" | "assistant"; content: string }[]) {
  setupFetchMock({
    "/resume": () => ({ ok: true }),
    [`/api/v1/tareas-practicas/${TAREA}`]: () => ({
      id: TAREA,
      codigo: "TP",
      titulo: "TP",
      enunciado: "Consigna sin corchetes.",
      fecha_inicio: null,
      fecha_fin: null,
      peso: "1.00",
      estado: "published",
      version: 1,
      inicial_codigo: null,
      language: "python",
      permite_pausa: true,
    }),
    [`/api/v1/episodes/${EP}`]: () => ({
      episode_id: EP,
      tarea_practica_id: TAREA,
      comision_id: "com-1",
      estado: "open",
      opened_at: "2026-11-29T10:00:00Z",
      closed_at: null,
      last_code_snapshot: null,
      messages: mensajes.map((m, i) => ({ ...m, ts: `2026-11-29T10:0${i}:00Z` })),
      notes: [],
    }),
  })
  const base = globalThis.fetch
  vi.stubGlobal("fetch", async (url: string | URL | Request, init?: RequestInit) => {
    const u = typeof url === "string" ? url : url.toString()
    if (u.includes(`/api/v1/episodes/${EP}/message`)) {
      return sse([
        { type: "chunk", content: "(N" },
        { type: "chunk", content: "3) [Inicia el movimiento" },
        { type: "chunk", content: " de Aporia] ¿Qué imprime si n vale 0?" },
        { type: "done", chunks_used_hash: "h", seqs: {} },
      ])
    }
    return (base as typeof fetch)(url as never, init)
  })
  return render(<EpisodeView episodeId={EP} onExit={() => {}} />)
}

function textoDelChat(): string {
  return document.body.textContent ?? ""
}

beforeEach(() => {
  // jsdom no implementa scrollIntoView; el chat lo llama en cada pedazo.
  Element.prototype.scrollIntoView = () => {}
  resetMonacoMock()
  window.sessionStorage.clear()
  window.localStorage.clear()
  window.sessionStorage.setItem("active-episode-id", EP)
})
afterEach(() => vi.unstubAllGlobals())

describe("HU-053 C01 · el chat del alumno no muestra etiquetas internas", () => {
  it("mensajes hidratados del episodio: sin (N3) ni segmentos del método", async () => {
    montar([
      { role: "user", content: "no sé por dónde empezar" },
      { role: "assistant", content: "(N3) ¿Qué valor tiene x al final del ciclo?" },
      { role: "user", content: "creo que 5" },
      {
        role: "assistant",
        content: "[Profundiza con Elenchos y Cerrar el lazo (parcial)] ¿Y si arranca en 1?",
      },
    ])
    await screen.findAllByText(/¿Qué valor tiene x al final del ciclo\?/)
    await screen.findAllByText(/¿Y si arranca en 1\?/)
    const texto = textoDelChat()
    expect(texto).not.toContain("(N3)")
    expect(texto).not.toMatch(/Elenchos/)
    expect(texto).not.toMatch(/Cerrar el lazo/)
  })

  it("respuesta por streaming partida en pedazos: tampoco se ven", async () => {
    const vista = montar([])
    await waitFor(() => expect(editoresCreados.length).toBeGreaterThanOrEqual(1))
    const input = (await vista.findAllByTestId("tutor-input"))[0] as HTMLTextAreaElement
    await act(async () => {
      fireEvent.change(input, { target: { value: "¿cómo sigo?" } })
    })
    await act(async () => {
      fireEvent.keyDown(input, { key: "Enter" })
    })
    await screen.findAllByText(/¿Qué imprime si n vale 0\?/)
    const texto = textoDelChat()
    expect(texto).not.toContain("(N3)")
    expect(texto).not.toMatch(/Aporia/)
    expect(texto).not.toMatch(/Inicia el movimiento/)
  })

  it("N01: el código y los corchetes legítimos del tutor siguen viéndose", async () => {
    montar([
      { role: "user", content: "hola" },
      {
        role: "assistant",
        content:
          "Mirá `historial[movimiento]` y probá con la lista [1, 2, 3]. Eso es (N3) en la tabla.",
      },
    ])
    await screen.findAllByText(/historial\[movimiento\]/)
    const texto = textoDelChat()
    expect(texto).toContain("historial[movimiento]")
    expect(texto).toContain("[1, 2, 3]")
    expect(texto).toContain("Eso es (N3) en la tabla.")
  })
})
