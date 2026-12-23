/**
 * P5, change `alumno-ve-entrega-solo-lectura` (revisión de la comisión Test del
 * Pre, 07/12/2026; mockup aprobado ese día).
 *
 * 2.1 La vista muestra consigna, código y conversación en orden; sin chat, sin
 *     Ejecutar/Probar, y sin ningún POST/PATCH/PUT (no escribe en el CTR).
 * 2.2 Un episodio abierto manda al episodio en curso; 403/404 dicen «No
 *     encontramos ese ejercicio» sin distinguir.
 * 2.5 Con varios intentos, pestañas «Intento 1…N».
 * 3.x Los intentos salen de `episodios_anteriores` + `episode_id`.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, render, screen, waitFor } from "@testing-library/react"
import type { ReactNode } from "react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { EpisodioLectura } from "../src/components/EpisodioLectura"
import { GradeDetailView } from "../src/components/GradeDetailView"
import type { Entrega } from "../src/lib/api"
import { intentosDelEjercicio, urlLectura } from "../src/lib/intentosEjercicio"
import { setupFetchMock } from "./_mocks"

const EP = "ep-2"
const TP = "tp-1"
const EJ = "ej-1"

const ESTADO_CERRADO = {
  episode_id: EP,
  tarea_practica_id: TP,
  comision_id: "c-1",
  estado: "closed",
  opened_at: "2026-12-07T18:00:00Z",
  closed_at: "2026-12-07T18:42:00Z",
  last_code_snapshot: 'Algoritmo consumo\n    Escribir "Consumo: ", kwh\nFinAlgoritmo',
  messages: [
    { role: "user", content: "La prueba dice que falta un espacio.", ts: "1" },
    { role: "assistant", content: "(N3) ¿Dónde quedó el espacio dentro de las comillas?", ts: "2" },
  ],
  notes: [{ contenido: "nota privada", ts: "3" }],
  ejercicio_id: EJ,
  ejercicio_orden: 2,
}

const EJERCICIOS_TP = [
  {
    id: "x",
    tarea_practica_id: TP,
    ejercicio_id: EJ,
    orden: 2,
    peso_en_tp: "1",
    ejercicio: {
      id: EJ,
      titulo: "Consumo eléctrico",
      enunciado_md: "Pedí el consumo del mes.",
      inicial_codigo: null,
      unidad_tematica: "u",
      dificultad: null,
      test_cases: [],
    },
  },
]

function envolver(children: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>
}

function montar(intentos: string[] = [EP]) {
  const cb = { elegir: vi.fn(), volver: vi.fn(), abierto: vi.fn() }
  render(
    envolver(
      <EpisodioLectura
        episodeId={EP}
        intentos={intentos}
        onElegirIntento={cb.elegir}
        onVolver={cb.volver}
        onEpisodioAbierto={cb.abierto}
      />,
    ),
  )
  return cb
}

function metodos(): string[] {
  return vi
    .mocked(fetch)
    .mock.calls.map(([, init]) => (init as RequestInit | undefined)?.method ?? "GET")
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe("2.1 · vista de solo lectura", () => {
  it("muestra consigna, código y conversación, y no escribe nada", async () => {
    setupFetchMock({
      [`/api/v1/episodes/${EP}`]: () => ESTADO_CERRADO,
      [`/api/v1/tareas-practicas/${TP}/ejercicios`]: () => EJERCICIOS_TP,
    })
    montar()
    expect(await screen.findByTestId("episodio-lectura")).toBeTruthy()
    expect(await screen.findByText("Pedí el consumo del mes.")).toBeTruthy()
    expect(screen.getByRole("heading", { name: "Consumo eléctrico" })).toBeTruthy()
    expect(screen.getByTestId("lectura-codigo").textContent).toContain('Escribir "Consumo: ", kwh')
    const mensajes = screen
      .getByTestId("lectura-conversacion")
      .querySelectorAll("[data-testid^='lectura-mensaje-']")
    expect([...mensajes].map((m) => m.getAttribute("data-testid"))).toEqual([
      "lectura-mensaje-user",
      "lectura-mensaje-assistant",
    ])
    // Las etiquetas internas del tutor no se muestran.
    expect(screen.queryByText(/\(N3\)/)).toBeNull()
    // Ni las notas personales.
    expect(screen.queryByText("nota privada")).toBeNull()
    // Sin chat ni Ejecutar/Probar.
    expect(screen.queryByRole("textbox")).toBeNull()
    expect(screen.queryByRole("button", { name: /Ejecutar|Probar|Enviar/ })).toBeNull()
    // Sólo GET.
    expect(metodos().every((m) => m === "GET")).toBe(true)
  })

  it("la vista scrollea: el código no queda cortado debajo de una consigna larga", async () => {
    // El layout raíz es `h-dvh overflow-hidden` y no scrollea: cada página
    // tiene que traer su propio scroll (como ExerciseListView). Sin esto, con
    // una consigna larga «Tu código» quedaba fuera de pantalla y sin barra
    // (reporte de un docente con rol alumno, 21/12/2026).
    setupFetchMock({
      [`/api/v1/episodes/${EP}`]: () => ESTADO_CERRADO,
      [`/api/v1/tareas-practicas/${TP}/ejercicios`]: () => EJERCICIOS_TP,
    })
    montar()
    const scroll = await screen.findByTestId("lectura-scroll")
    expect(scroll.className).toContain("overflow-y-auto")
    expect(scroll.className).toContain("flex-1")
    expect(scroll.className).toContain("min-h-0")
    expect(scroll.contains(screen.getByTestId("lectura-codigo"))).toBe(true)
    expect(scroll.contains(screen.getByTestId("lectura-conversacion"))).toBe(true)
  })
})

describe("2.2 · episodio abierto o ajeno", () => {
  it("abierto: manda al episodio en curso", async () => {
    setupFetchMock({ [`/api/v1/episodes/${EP}`]: () => ({ ...ESTADO_CERRADO, estado: "open" }) })
    const cb = montar()
    await waitFor(() => expect(cb.abierto).toHaveBeenCalledWith(EP))
  })

  it.each([403, 404])(
    "%i: «No encontramos ese ejercicio»",
    async (status) => {
      setupFetchMock({ [`/api/v1/episodes/${EP}`]: { ok: false, status, body: () => ({}) } })
      montar()
      expect(
        await screen.findByText("No encontramos ese ejercicio", {}, { timeout: 5000 }),
      ).toBeTruthy()
    },
    10000,
  )
})

describe("2.5 · intentos", () => {
  it("con dos intentos hay pestañas y la del episodio actual está elegida", async () => {
    setupFetchMock({
      [`/api/v1/episodes/${EP}`]: () => ESTADO_CERRADO,
      [`/api/v1/tareas-practicas/${TP}/ejercicios`]: () => EJERCICIOS_TP,
    })
    montar(["ep-1", EP])
    expect(await screen.findByTestId("lectura-intento-1")).toBeTruthy()
    expect(screen.getByTestId("lectura-intento-2").getAttribute("aria-selected")).toBe("true")
    expect(screen.getByTestId("lectura-intento-1").getAttribute("aria-selected")).toBe("false")
  })

  it("con uno solo no hay pestañas", async () => {
    setupFetchMock({
      [`/api/v1/episodes/${EP}`]: () => ESTADO_CERRADO,
      [`/api/v1/tareas-practicas/${TP}/ejercicios`]: () => EJERCICIOS_TP,
    })
    montar([EP])
    await screen.findByTestId("episodio-lectura")
    expect(screen.queryByTestId("lectura-intento-1")).toBeNull()
  })

  it("intentosDelEjercicio: anteriores en orden, el actual al final, sin duplicados", () => {
    expect(
      intentosDelEjercicio({ episode_id: "c", episodios_anteriores: ["a", "b", "c"] }),
    ).toEqual(["a", "b", "c"])
    expect(intentosDelEjercicio({ episode_id: "a" })).toEqual(["a"])
    expect(intentosDelEjercicio({ episode_id: null })).toEqual([])
    expect(urlLectura(["a", "b"])).toBe("/lectura/b?intentos=a,b")
    expect(urlLectura(["a"])).toBe("/lectura/a")
  })
})

describe("3.2 · desde el resultado de la entrega", () => {
  it("un link por ejercicio con episodio cerrado", () => {
    setupFetchMock({})
    const entrega = {
      id: "e-1",
      estado: "submitted",
      nota_final: null,
      ejercicio_estados: [
        { ejercicio_id: "x", orden: 1, completado: true, episode_id: "ep-a", completado_at: null },
        {
          ejercicio_id: "y",
          orden: 2,
          completado: true,
          episode_id: "ep-c",
          completado_at: null,
          episodios_anteriores: ["ep-b"],
        },
        { ejercicio_id: "z", orden: 3, completado: false, episode_id: null, completado_at: null },
      ],
    } as unknown as Entrega
    const onVer = vi.fn()
    render(<GradeDetailView entrega={entrega} onBack={() => {}} onVerIntentos={onVer} />)
    expect(screen.getByTestId("grade-ver-1").getAttribute("href")).toBe("/lectura/ep-a")
    expect(screen.queryByTestId("grade-ver-3")).toBeNull()
    screen.getByTestId("grade-ver-2").click()
    expect(onVer).toHaveBeenCalledWith(["ep-b", "ep-c"])
  })
})
