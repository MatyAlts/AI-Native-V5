/**
 * Aceptación HU-082 (orquestador, antes de construir; el constructor no la
 * modifica).
 *
 * Corrida 07 (02/12/2026):
 *   - El banco de ejercicios pide solo los primeros 100 de la materia sin
 *     paginar (y el armado de TP los primeros 200): con 150 en Prog 1, 3 de 6
 *     importados no aparecían en el banco, el buscador ni el armado del TP.
 *   - Un JSON sin `"language"` se importa como Python sin avisar.
 *   - «Copiar prompt» solo trae el prompt de Python.
 *
 * DISEÑO PEDIDO (el contrato que fijan estas pruebas)
 * ---------------------------------------------------
 *   - `src/lib/api.ts` exporta
 *       `listarTodosLosEjercicios(params, getToken): Promise<Ejercicio[]>`
 *     que pide `/api/v1/ejercicios` siguiendo `meta.cursor_next` (parámetro
 *     `cursor`) hasta que venga null. Corta igual si el servidor repite un
 *     cursor o tras 50 páginas (no se cuelga).
 *   - `EjerciciosView.tsx` y `TareasPracticasView.tsx` cargan el banco con esa
 *     función (no con un `listEjercicios` de una sola página).
 *   - `src/components/ImportarEjerciciosJson.tsx` exporta
 *       `ImportarEjerciciosJson({ materiaId, getToken, onClose, onImported })`
 *     (la ventana «Importar ejercicio desde JSON», sacada de EjerciciosView,
 *     que la usa):
 *       · si algún ejercicio del JSON no trae `language`, NO importa: avisa
 *         que falta el lenguaje y ofrece un `<select>` con etiqueta que dice
 *         «lenguaje» (opciones Python y PSeInt, sin una elegida de entrada);
 *         elegido, «Importar» manda ese lenguaje en los que no lo traían.
 *       · si todos traen `language`, importa directo con el suyo.
 *       · ofrece dos botones: «Copiar prompt de Python» y «Copiar prompt de
 *         PSeInt».
 *   - `src/utils/promptsEjercicios.ts` exporta `PROMPT_EJERCICIO_PYTHON` y
 *     `PROMPT_EJERCICIO_PSEINT`. El de PSeInt es el probado en la corrida 07
 *     (`"language": "pseint"`, solo `stdin_stdout`, `Definir` obligatorio); el
 *     de Python pide `"language": "python"`.
 *
 * C01  `listarTodosLosEjercicios` junta todas las páginas.
 * C02  El banco y el armado de TP usan esa función.
 * C03  JSON sin `language`: no importa hasta elegirlo; después manda el elegido.
 * C04  JSON con `language`: importa directo con el suyo.
 * C05  Hay prompt de PSeInt y se copia.
 * N01  El prompt de Python sigue y pide `"language": "python"`.
 * N02  La paginación no se cuelga si el servidor repite el cursor.
 */
import { readFileSync } from "node:fs"
import { resolve } from "node:path"
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const MATERIA = "461e7bcc-0000-0000-0000-000000000001"

async function importar(ruta: string): Promise<Record<string, unknown>> {
  const m = (await import(/* @vite-ignore */ ruta).catch((e: unknown) => ({
    __falta: String(e),
  }))) as Record<string, unknown>
  expect(m.__falta, `falta ${ruta}`).toBeUndefined()
  return m
}

function ejercicio(i: number) {
  return { id: `00000000-0000-0000-0000-${String(i).padStart(12, "0")}`, titulo: `E${i}` }
}

interface Pedido {
  url: string
  method: string
  body: Record<string, unknown> | null
}
let pedidos: Pedido[]

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe("HU-082 · el banco trae todos los ejercicios", () => {
  beforeEach(() => {
    pedidos = []
  })

  it("C01 · listarTodosLosEjercicios sigue el cursor hasta el final", async () => {
    const paginas = [
      { data: Array.from({ length: 200 }, (_, i) => ejercicio(i)), next: "c1" },
      { data: Array.from({ length: 200 }, (_, i) => ejercicio(200 + i)), next: "c2" },
      { data: Array.from({ length: 50 }, (_, i) => ejercicio(400 + i)), next: null },
    ]
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string) => {
        pedidos.push({ url: String(url), method: "GET", body: null })
        const cursor = new URL(String(url), "http://x").searchParams.get("cursor")
        const idx = cursor === null ? 0 : cursor === "c1" ? 1 : 2
        const p = paginas[idx]
        const body = { data: p?.data ?? [], meta: { cursor_next: p?.next ?? null } }
        return Promise.resolve({
          ok: true,
          status: 200,
          json: () => Promise.resolve(body),
          text: () => Promise.resolve(JSON.stringify(body)),
        } as Response)
      }),
    )
    const api = await importar("../../src/lib/api")
    const fn = api.listarTodosLosEjercicios as (
      p: Record<string, unknown>,
      g?: () => Promise<string | null>,
    ) => Promise<unknown[]>
    expect(typeof fn, "falta listarTodosLosEjercicios").toBe("function")
    const todos = await fn({ materia_id: MATERIA }, async () => "t")
    expect(todos).toHaveLength(450)
    expect(pedidos).toHaveLength(3)
    expect(pedidos.every((p) => p.url.includes(`materia_id=${MATERIA}`))).toBe(true)
    expect(pedidos[1]?.url).toContain("cursor=c1")
    expect(pedidos[2]?.url).toContain("cursor=c2")
  })

  it("N02 · si el servidor repite el cursor, corta", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => {
        pedidos.push({ url: "", method: "GET", body: null })
        const body = { data: [ejercicio(1)], meta: { cursor_next: "siempre-el-mismo" } }
        return Promise.resolve({
          ok: true,
          status: 200,
          json: () => Promise.resolve(body),
          text: () => Promise.resolve(JSON.stringify(body)),
        } as Response)
      }),
    )
    const api = await importar("../../src/lib/api")
    const fn = api.listarTodosLosEjercicios as (p: Record<string, unknown>) => Promise<unknown[]>
    expect(typeof fn, "falta listarTodosLosEjercicios").toBe("function")
    await fn({})
    expect(pedidos.length).toBeLessThanOrEqual(50)
  })

  it("C02 · el banco y el armado de TP cargan con la función paginada", () => {
    for (const vista of ["EjerciciosView.tsx", "TareasPracticasView.tsx"]) {
      const fuente = readFileSync(resolve(__dirname, "../../src/views", vista), "utf-8")
      expect(fuente, `${vista} no usa listarTodosLosEjercicios`).toContain(
        "listarTodosLosEjercicios(",
      )
      expect(fuente, `${vista} sigue pidiendo una sola página`).not.toMatch(
        /listEjercicios\(\s*\{[^}]*limit:/s,
      )
    }
  })
})

describe("HU-082 · importar JSON avisa el lenguaje y ofrece el prompt de PSeInt", () => {
  let portapapeles: string[]

  beforeEach(() => {
    pedidos = []
    portapapeles = []
    vi.stubGlobal("navigator", {
      ...globalThis.navigator,
      clipboard: {
        writeText: (t: string) => {
          portapapeles.push(t)
          return Promise.resolve()
        },
      },
    })
    vi.stubGlobal(
      "fetch",
      vi.fn((url: string, init?: RequestInit) => {
        const method = init?.method ?? "GET"
        pedidos.push({
          url: String(url),
          method,
          body: init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : null,
        })
        const body = method === "POST" ? { id: "nuevo", titulo: "x" } : { data: [], meta: {} }
        return Promise.resolve({
          ok: true,
          status: method === "POST" ? 201 : 200,
          json: () => Promise.resolve(body),
          text: () => Promise.resolve(JSON.stringify(body)),
        } as Response)
      }),
    )
  })

  async function montar() {
    const m = await importar("../../src/components/ImportarEjerciciosJson")
    const Comp = m.ImportarEjerciciosJson as (p: Record<string, unknown>) => JSX.Element
    expect(typeof Comp, "falta ImportarEjerciciosJson").toBe("function")
    const onImported = vi.fn()
    render(
      <Comp
        materiaId={MATERIA}
        getToken={async () => "t"}
        onClose={() => {}}
        onImported={onImported}
      />,
    )
    return { onImported }
  }

  function pegar(json: unknown) {
    fireEvent.change(screen.getByRole("textbox"), { target: { value: JSON.stringify(json) } })
  }

  function botonImportar() {
    return screen.getByRole("button", { name: /^Importar/ })
  }

  const posts = () => pedidos.filter((p) => p.method === "POST")

  it("C03 · sin language no importa hasta elegirlo, después manda el elegido", async () => {
    await montar()
    pegar({ titulo: "Par o impar", enunciado_md: "x", unidad_tematica: "condicionales" })
    fireEvent.click(botonImportar())
    const selector = await screen.findByLabelText(/lenguaje/i)
    expect(posts()).toHaveLength(0)
    expect(screen.getAllByText(/lenguaje/i).length).toBeGreaterThan(0)
    fireEvent.change(selector, { target: { value: "pseint" } })
    fireEvent.click(botonImportar())
    await waitFor(() => expect(posts()).toHaveLength(1))
    expect(posts()[0]?.body?.language).toBe("pseint")
    expect(posts()[0]?.body?.materia_id).toBe(MATERIA)
  })

  it("C04 · con language importa directo con el suyo", async () => {
    await montar()
    pegar([
      { titulo: "A", enunciado_md: "x", unidad_tematica: "secuenciales", language: "pseint" },
      { titulo: "B", enunciado_md: "y", unidad_tematica: "secuenciales", language: "python" },
    ])
    fireEvent.click(botonImportar())
    await waitFor(() => expect(posts()).toHaveLength(2))
    expect(posts().map((p) => p.body?.language)).toEqual(["pseint", "python"])
  })

  it("C05 · se puede copiar el prompt de PSeInt", async () => {
    const prompts = await importar("../../src/utils/promptsEjercicios")
    const pseint = prompts.PROMPT_EJERCICIO_PSEINT as string
    expect(typeof pseint).toBe("string")
    expect(pseint).toContain('"language": "pseint"')
    expect(pseint).toContain("Definir")
    expect(pseint).toContain("stdin_stdout")
    await montar()
    fireEvent.click(screen.getByRole("button", { name: /prompt de PSeInt/i }))
    await waitFor(() => expect(portapapeles).toContain(pseint))
  })

  it("N01 · el prompt de Python sigue y pide language python", async () => {
    const prompts = await importar("../../src/utils/promptsEjercicios")
    const python = prompts.PROMPT_EJERCICIO_PYTHON as string
    expect(typeof python).toBe("string")
    expect(python).toContain('"language": "python"')
    await montar()
    fireEvent.click(screen.getByRole("button", { name: /prompt de Python/i }))
    await waitFor(() => expect(portapapeles).toContain(python))
  })
})
