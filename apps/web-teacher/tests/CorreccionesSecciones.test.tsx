// Contenido en espanol SIN tildes en los comentarios (encoding en Windows/cp1252).
/**
 * Lista de Correcciones en cuatro secciones (change `correcciones-lista-secciones`).
 * Un caso por escenario de la spec delta `correccion-grading` y por tarea 2.2/3.x.
 *
 * El mock de fetch se comporta como el backend: filtra por `estado`, pagina por
 * cursor con el `limit` pedido y sirve `/conteos` aparte. Asi se puede afirmar
 * que pedidos salen (D2) y que los totales vienen del servidor (D1), no de las
 * filas.
 */
import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { CorreccionesView } from "../src/views/CorreccionesView"
import { renderWithRouter } from "./_mocks"

const COM = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
const TP = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
const getToken = () => Promise.resolve("dev-token")

type Est = "draft" | "submitted" | "graded" | "returned"

let n = 0
function entrega(
  estado: Est,
  extra: {
    submitted_at?: string
    es_reentrega?: boolean
    nota_final?: number | null
    graded_at?: string | null
    ejercicios?: { completado: boolean; reabierto?: boolean }[]
    pseudo?: string
  } = {},
) {
  n += 1
  const id = `e${String(n).padStart(3, "0")}`
  return {
    id,
    tenant_id: "t1",
    tarea_practica_id: TP,
    comision_id: COM,
    student_pseudonym:
      extra.pseudo ?? `b1b1b1b1-0001-0001-0001-000000000${String(n).padStart(3, "0")}`,
    estado,
    ejercicio_estados: (extra.ejercicios ?? []).map((x, i) => ({
      orden: i + 1,
      completado: x.completado,
      ...(x.reabierto ? { reabierto_por_docente: true } : {}),
      episode_id: null,
      ejercicio_id: null,
      completed_at: null,
    })),
    submitted_at: extra.submitted_at ?? null,
    created_at: "2026-11-01T10:00:00Z",
    updated_at: "2026-11-01T10:00:00Z",
    es_reentrega: extra.es_reentrega ?? false,
    nota_final: extra.nota_final ?? null,
    graded_at: extra.graded_at ?? null,
    tarea_codigo: "TP-03",
    tarea_titulo: "Estructuras repetitivas",
    artefacto_sha256: null,
    legacy: false,
  }
}

type E = ReturnType<typeof entrega>

/**
 * Backend falso. `totales` permite que el total supere lo que hay en `todas`
 * (escenario "60 corregidas, 5 cargadas").
 */
function stub(todas: E[], totales?: Partial<Record<Est, number>>) {
  const urls: string[] = []
  const json = (body: unknown) =>
    Promise.resolve({
      ok: true,
      status: 200,
      json: () => Promise.resolve(body),
      text: () => Promise.resolve(JSON.stringify(body)),
    } as Response)
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string | URL | Request) => {
      const u = typeof url === "string" ? url : url.toString()
      urls.push(u)
      const q = new URL(u, "http://x").searchParams
      if (u.includes("/api/v1/entregas/conteos?")) {
        const cuenta = (e: Est) => totales?.[e] ?? todas.filter((x) => x.estado === e).length
        return json({
          draft: cuenta("draft"),
          submitted: cuenta("submitted"),
          graded: cuenta("graded"),
          returned: cuenta("returned"),
          reentregas: todas.filter((x) => x.es_reentrega).length,
        })
      }
      if (u.includes("/api/v1/entregas?")) {
        const data = todas.filter((x) => x.estado === q.get("estado"))
        const limit = Number(q.get("limit") ?? 50)
        const cursor = q.get("cursor")
        const i = cursor ? data.findIndex((x) => x.id === cursor) + 1 : 0
        const pagina = data.slice(i, i + limit)
        const next = i + limit < data.length ? (pagina.at(-1)?.id ?? null) : null
        return json({ data: pagina, meta: { cursor_next: next } })
      }
      return json({ data: [], meta: { cursor_next: null } })
    }),
  )
  return urls
}

const pedidos = (urls: string[]) =>
  urls
    .filter((u) => u.includes("/api/v1/entregas?"))
    .map((u) => new URL(u, "http://x").searchParams)

const render = () => renderWithRouter(<CorreccionesView comisionId={COM} getToken={getToken} />)

const seccion = (key: string) => screen.getByTestId(`seccion-${key}`)

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe("2.2 · una consulta por seccion", () => {
  it("al cargar no pide graded ni draft; al abrir esas secciones si", async () => {
    const urls = stub([entrega("submitted", { submitted_at: "2026-11-26T18:40:00Z" })])
    render()
    await waitFor(() => expect(screen.getAllByTestId("entrega-row")).toHaveLength(1))
    const estados = () => pedidos(urls).map((p) => p.get("estado"))
    expect(estados()).toContain("submitted")
    expect(estados()).toContain("returned")
    expect(estados()).not.toContain("graded")
    expect(estados()).not.toContain("draft")

    fireEvent.click(screen.getByTestId("resumen-corregidos"))
    await waitFor(() => expect(estados()).toContain("graded"))
    fireEvent.click(screen.getByTestId("resumen-proceso"))
    await waitFor(() => expect(estados()).toContain("draft"))
  })

  it("Pendientes pide 200 por pagina (D4) y los totales salen de /conteos", async () => {
    const urls = stub([entrega("submitted", { submitted_at: "2026-11-26T18:40:00Z" })], {
      graded: 22,
    })
    render()
    await waitFor(() => expect(screen.getByTestId("total-corregidos").textContent).toBe("22"))
    const pend = pedidos(urls).find((p) => p.get("estado") === "submitted")
    expect(pend?.get("limit")).toBe("200")
    expect(urls.some((u) => u.includes("/api/v1/entregas/conteos?comision_id="))).toBe(true)
  })
})

describe("3.1 · cuatro secciones con su ayuda", () => {
  it("orden, textos de ayuda y cuales arrancan abiertas", async () => {
    stub([])
    render()
    const secciones = await screen.findAllByTestId(/^seccion-/)
    expect(secciones.map((s) => s.getAttribute("data-testid"))).toEqual([
      "seccion-pendientes",
      "seccion-devueltas",
      "seccion-corregidos",
      "seccion-proceso",
    ])
    expect(secciones.map((s) => within(s).getByRole("heading").textContent)).toEqual([
      expect.stringMatching(/^Pendiente a corregir/),
      expect.stringMatching(/^Correcciones devueltas para mejoras/),
      expect.stringMatching(/^Corregido/),
      expect.stringMatching(/^Trabajos en proceso/),
    ])
    expect(screen.getByTestId("ayuda-pendientes").textContent).toMatch(
      /ya entregó y espera tu nota.*re-entregas aparecen marcadas.*más nueva a la más vieja/,
    )
    expect(screen.getByTestId("ayuda-devueltas").textContent).toMatch(
      /No tenés que hacer nada.*pasa a Pendiente a corregir.*corregirlo de nuevo/,
    )
    expect(screen.getByTestId("ayuda-corregidos").textContent).toMatch(
      /ya ve la nota.*nada pendiente/,
    )
    expect(screen.getByTestId("ayuda-proceso").textContent).toMatch(
      /todavía no lo entregó.*no hay nada que corregir/,
    )
    expect(secciones.map((s) => s.getAttribute("data-abierta"))).toEqual([
      "true",
      "true",
      "false",
      "false",
    ])
  })

  it("una seccion se abre y se cierra con su boton (accesible por teclado)", async () => {
    stub([])
    render()
    const boton = within(await screen.findByTestId("seccion-corregidos")).getByRole("button", {
      expanded: false,
    })
    fireEvent.click(boton)
    expect(boton.getAttribute("aria-expanded")).toBe("true")
    fireEvent.click(boton)
    expect(boton.getAttribute("aria-expanded")).toBe("false")
  })
})

describe("3.2 · contenido de cada seccion", () => {
  // HU-075 C03: la más nueva primero (antes era de la más vieja a la más nueva).
  it("pendientes de la mas nueva a la mas vieja", async () => {
    stub([
      entrega("submitted", { submitted_at: "2026-11-30T22:05:00Z", pseudo: "c-30" }),
      entrega("submitted", { submitted_at: "2026-11-26T18:40:00Z", pseudo: "a-26" }),
      entrega("submitted", { submitted_at: "2026-11-29T10:12:00Z", pseudo: "b-29" }),
    ])
    render()
    await waitFor(() =>
      expect(within(seccion("pendientes")).getAllByTestId("entrega-row")).toHaveLength(3),
    )
    const titulos = within(seccion("pendientes"))
      .getAllByTestId("entrega-row")
      .map((f) => within(f).getByTitle(/./).getAttribute("title"))
    expect(titulos).toEqual(["c-30", "b-29", "a-26"])
  })

  it("re-entrega marcada con la nota anterior y los ejercicios rehechos", async () => {
    stub([
      entrega("submitted", {
        es_reentrega: true,
        nota_final: 5,
        ejercicios: [
          { completado: true },
          { completado: true, reabierto: true },
          { completado: true },
          { completado: true, reabierto: true },
        ],
      }),
    ])
    render()
    const fila = await within(await screen.findByTestId("seccion-pendientes")).findByTestId(
      "entrega-row",
    )
    expect(fila.textContent).toContain("Re-entrega · antes 5")
    expect(fila.textContent).toContain("Rehízo ej. 2 y 4")
  })

  it("avance de un trabajo en proceso: 3 de 5", async () => {
    stub([
      entrega("draft", {
        ejercicios: [
          { completado: true },
          { completado: true },
          { completado: true },
          { completado: false },
          { completado: false },
        ],
      }),
    ])
    render()
    fireEvent.click(await screen.findByTestId("resumen-proceso"))
    const fila = await within(seccion("proceso")).findByTestId("entrega-row")
    expect(fila.textContent).toContain("3 de 5 ejercicios hechos")
  })

  it("corregido muestra la nota; devuelta, que se pidio rehacer", async () => {
    stub([
      entrega("graded", { nota_final: 8.5, graded_at: "2026-11-29T12:00:00Z" }),
      entrega("returned", {
        nota_final: 4,
        ejercicios: [
          { completado: true },
          { completado: true },
          { completado: false, reabierto: true },
        ],
      }),
    ])
    render()
    const dev = await within(await screen.findByTestId("seccion-devueltas")).findByTestId(
      "entrega-row",
    )
    expect(dev.textContent).toContain("Pediste rehacer ej. 3")
    expect(dev.textContent).toContain("nota 4")
    fireEvent.click(screen.getByTestId("resumen-corregidos"))
    const ok = await within(seccion("corregidos")).findByTestId("entrega-row")
    expect(within(ok).getByTestId("nota-corregida").textContent).toMatch(/8,5/)
    expect(ok.textContent).toMatch(/corregida \d{2}\/\d{2}/)
  })
})

describe("3.3 · totales reales y ver las restantes", () => {
  it("con 60 corregidas y 5 cargadas el total dice 60 y ofrece las 55 restantes", async () => {
    // El total viene de /conteos (60) aunque el listado traiga 5: el numero de la
    // seccion y el de "restantes" salen del total, nunca de las filas (D1, D3).
    const corregidas = Array.from({ length: 5 }, () => entrega("graded", { nota_final: 7 }))
    const urls = stub(corregidas, { graded: 60 })
    render()
    fireEvent.click(await screen.findByTestId("resumen-corregidos"))
    await waitFor(() =>
      expect(within(seccion("corregidos")).getAllByTestId("entrega-row")).toHaveLength(5),
    )
    expect(screen.getByTestId("total-corregidos").textContent).toBe("60")
    const boton = screen.getByTestId("ver-restantes-corregidos")
    expect(boton.textContent).toBe("Ver las 55 restantes")
    const antes = pedidos(urls).filter((p) => p.get("estado") === "graded").length
    fireEvent.click(boton)
    // Las 5 cargadas ya estaban a la vista y el listado no tiene pagina
    // siguiente: no se pide de mas, y el total sigue diciendo 60.
    expect(pedidos(urls).filter((p) => p.get("estado") === "graded").length).toBe(antes)
    expect(screen.getByTestId("total-corregidos").textContent).toBe("60")
  })

  it("con pagina siguiente, ver las restantes la pide con cursor", async () => {
    // 60 corregidas reales: la primera pagina trae 50 (limit por defecto).
    const corregidas = Array.from({ length: 60 }, () => entrega("graded", { nota_final: 7 }))
    const urls = stub(corregidas)
    render()
    fireEvent.click(await screen.findByTestId("resumen-corregidos"))
    await waitFor(() =>
      expect(within(seccion("corregidos")).getAllByTestId("entrega-row")).toHaveLength(5),
    )
    fireEvent.click(screen.getByTestId("ver-restantes-corregidos"))
    // Primero muestra las 50 cargadas...
    await waitFor(() =>
      expect(within(seccion("corregidos")).getAllByTestId("entrega-row")).toHaveLength(50),
    )
    expect(screen.getByTestId("ver-restantes-corregidos").textContent).toBe("Ver las 10 restantes")
    // ...y el segundo clic va al servidor por las 10 que faltan.
    fireEvent.click(screen.getByTestId("ver-restantes-corregidos"))
    await waitFor(() =>
      expect(within(seccion("corregidos")).getAllByTestId("entrega-row")).toHaveLength(60),
    )
    expect(pedidos(urls).some((p) => p.get("estado") === "graded" && p.has("cursor"))).toBe(true)
    expect(screen.queryByTestId("ver-restantes-corregidos")).toBeNull()
  })

  it("abrir y cerrar secciones no cambia los totales", async () => {
    stub([entrega("submitted", { submitted_at: "2026-11-26T18:40:00Z" })], {
      graded: 22,
      draft: 9,
      returned: 3,
    })
    render()
    await waitFor(() => expect(screen.getByTestId("total-corregidos").textContent).toBe("22"))
    const leer = () =>
      ["pendientes", "devueltas", "corregidos", "proceso"].map(
        (k) => screen.getByTestId(`total-${k}`).textContent,
      )
    const antes = leer()
    expect(antes).toEqual(["1", "3", "22", "9"])
    fireEvent.click(screen.getByTestId("resumen-proceso"))
    fireEvent.click(within(seccion("pendientes")).getByRole("button", { expanded: true }))
    expect(leer()).toEqual(antes)
  })
})

describe("3.4 · resumen de arriba", () => {
  it("tocar Corregido abre la seccion", async () => {
    stub([])
    render()
    expect((await screen.findByTestId("seccion-corregidos")).getAttribute("data-abierta")).toBe(
      "false",
    )
    fireEvent.click(screen.getByTestId("resumen-corregidos"))
    expect(seccion("corregidos").getAttribute("data-abierta")).toBe("true")
  })
})

describe("3.6 · corregir en lote", () => {
  it("sin pendientes el boton no se muestra", async () => {
    stub([entrega("returned", { nota_final: 4 })])
    render()
    await within(await screen.findByTestId("seccion-devueltas")).findByTestId("entrega-row")
    expect(screen.queryByTestId("corregir-en-lote-btn")).toBeNull()
  })

  it("con pendientes vive en el encabezado de Pendiente a corregir", async () => {
    stub([
      entrega("submitted", { submitted_at: "2026-11-26T18:40:00Z" }),
      entrega("submitted", { submitted_at: "2026-11-27T18:40:00Z" }),
    ])
    render()
    const boton = await within(await screen.findByTestId("seccion-pendientes")).findByTestId(
      "corregir-en-lote-btn",
    )
    expect(within(boton).getByTestId("lote-n").textContent).toBe("2")
  })
})

describe("3.8 · busqueda por alumno", () => {
  it("encuentra un alumno que esta en la pagina 2 de Corregido", async () => {
    const corregidas = Array.from({ length: 55 }, () => entrega("graded", { nota_final: 7 }))
    const buscado = corregidas[52]
    if (!buscado) throw new Error("fixture")
    stub(corregidas)
    render()
    fireEvent.click(await screen.findByTestId("resumen-corregidos"))
    await waitFor(() =>
      expect(within(seccion("corregidos")).getAllByTestId("entrega-row")).toHaveLength(5),
    )
    fireEvent.change(screen.getByTestId("entregas-student-search"), {
      target: { value: buscado.student_pseudonym },
    })
    await waitFor(() =>
      expect(within(seccion("corregidos")).getAllByTestId("entrega-row")).toHaveLength(1),
    )
    expect(screen.getByTestId("busqueda-alcance")).toBeDefined()
  })
})
