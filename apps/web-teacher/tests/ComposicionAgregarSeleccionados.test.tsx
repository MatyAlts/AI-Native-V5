/**
 * Bug reportado el 16/12/2026: en la Composicion de un TP el docente tilda
 * varios ejercicios del banco, el boton dice "Agregar N" y se agrega solo uno.
 *
 * Causa: `handleAdd` armaba la lista a mandar con
 * `visibles.filter(seleccionado)`, o sea, solo los tildados que pasan el
 * filtro de la busqueda de ESE momento. El docente busca un ejercicio, lo
 * tilda, busca el siguiente, lo tilda... y al apretar "Agregar N" se mandaban
 * solo los que coincidian con la ultima busqueda. Los demas se perdian sin
 * aviso. El backend estaba bien: el borrado de un par es fisico, no hay choque
 * de `orden`.
 *
 * C01  Tildar bajo dos busquedas distintas y agregar manda los dos POST, con
 *      `orden` consecutivo.
 * N01  Lo que no se tildo no se manda (el arreglo no es "agregar todo el
 *      banco").
 */
import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { TareasPracticasView } from "../src/views/TareasPracticasView"
import { renderWithRouter, setupFetchMock } from "./_mocks"

const COM = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
const MAT = "99999999-9999-9999-9999-999999999999"
const TP_ID = "cccccccc-cccc-cccc-cccc-cccccccccccc"

const EJ = {
  suma: { id: "11111111-1111-1111-1111-111111111111", titulo: "Suma de dos numeros" },
  par: { id: "22222222-2222-2222-2222-222222222222", titulo: "Par o impar" },
  mayor: { id: "33333333-3333-3333-3333-333333333333", titulo: "Mayor de tres" },
}

function ejercicio(id: string, titulo: string) {
  return {
    id,
    tenant_id: "t",
    titulo,
    enunciado_md: "x",
    inicial_codigo: null,
    materia_id: MAT,
    unidad_tematica: "secuenciales",
    dificultad: null,
    language: "python",
    prerequisitos: { sintacticos: [], conceptuales: [] },
    test_cases: [],
    rubrica: null,
    tutor_rules: null,
    banco_preguntas: null,
    misconceptions: [],
    respuesta_pista: [],
    heuristica_cierre: null,
    anti_patrones: [],
    created_by: "u",
    created_via_ai: false,
    created_at: "2026-11-20T10:00:00Z",
    deleted_at: null,
  }
}

const COMISION = { id: COM, materia_id: MAT, nombre: "C1", codigo: "C1" }

const TP = {
  id: TP_ID,
  tenant_id: "t",
  comision_id: COM,
  codigo: "TP1",
  titulo: "Secuenciales",
  enunciado: "",
  fecha_inicio: null,
  fecha_fin: null,
  peso: "1.0",
  rubrica: null,
  estado: "draft",
  language: "python",
  version: 1,
  parent_tarea_id: null,
  template_id: null,
  has_drift: false,
  created_by: "u",
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-01T10:00:00Z",
}

async function abrirComposicion() {
  setupFetchMock({
    // La especifica primero: `/tareas-practicas` tambien matchea esta.
    [`/api/v1/tareas-practicas/${TP_ID}/ejercicios`]: () => [],
    "/api/v1/tareas-practicas": () => ({ data: [TP], meta: { cursor_next: null } }),
    "/api/v1/comisiones/mis": () => ({
      items: [COMISION],
      data: [COMISION],
      meta: { cursor_next: null },
    }),
    "/api/v1/ejercicios": () => ({
      data: Object.values(EJ).map((e) => ejercicio(e.id, e.titulo)),
      meta: { cursor_next: null },
    }),
  })
  renderWithRouter(<TareasPracticasView comisionId={COM} getToken={async () => "tok"} />)
  fireEvent.click(await screen.findByRole("button", { name: /Composicion/i }, { timeout: 4000 }))
  // Guarda contra la prueba vacia: el banco cargo entero antes de buscar.
  await screen.findByText(EJ.mayor.titulo, {}, { timeout: 4000 })
}

function buscar(texto: string) {
  fireEvent.change(screen.getByPlaceholderText(/Buscar por titulo o unidad/), {
    target: { value: texto },
  })
}

function tildar(titulo: string) {
  const fila = screen.getByText(titulo).closest("label")
  if (!fila) throw new Error(`sin fila para ${titulo}`)
  fireEvent.click(fila.querySelector("input[type=checkbox]") as HTMLInputElement)
}

function postsDeAgregar() {
  return vi
    .mocked(fetch)
    .mock.calls.filter(
      ([url, init]) =>
        String(url).includes(`/tareas-practicas/${TP_ID}/ejercicios`) &&
        (init as RequestInit | undefined)?.method === "POST",
    )
    .map(([, init]) => JSON.parse(String((init as RequestInit).body)))
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe("Composicion · 'Agregar N' agrega los N tildados", () => {
  it("C01: tildados bajo dos busquedas distintas se agregan los dos", async () => {
    await abrirComposicion()

    buscar("suma")
    await waitFor(() => expect(screen.queryByText(EJ.par.titulo)).toBeNull())
    tildar(EJ.suma.titulo)

    buscar("par")
    await waitFor(() => expect(screen.queryByText(EJ.suma.titulo)).toBeNull())
    tildar(EJ.par.titulo)

    const boton = screen.getByRole("button", { name: "Agregar 2" })
    fireEvent.click(boton)

    await waitFor(() => expect(postsDeAgregar()).toHaveLength(2))
    const posts = postsDeAgregar()
    // Orden por titulo: "Par o impar" < "Suma de dos numeros".
    expect(posts.map((p) => p.ejercicio_id)).toEqual([EJ.par.id, EJ.suma.id])
    expect(posts.map((p) => p.orden)).toEqual([1, 2])
  })

  it("N01: lo que no se tildo no se manda", async () => {
    await abrirComposicion()

    buscar("suma")
    await waitFor(() => expect(screen.queryByText(EJ.par.titulo)).toBeNull())
    tildar(EJ.suma.titulo)
    buscar("")

    fireEvent.click(screen.getByRole("button", { name: "Agregar 1" }))

    await waitFor(() => expect(postsDeAgregar()).toHaveLength(1))
    expect(postsDeAgregar()[0].ejercicio_id).toBe(EJ.suma.id)
  })

  it("HU-120: pide el banco de la materia del TP y no ofrece ver otras materias", async () => {
    await abrirComposicion()

    const pedidosDelBanco = vi
      .mocked(fetch)
      .mock.calls.map(([url]) => String(url))
      .filter((url) => url.includes("/api/v1/ejercicios"))
    expect(pedidosDelBanco.length).toBeGreaterThan(0)
    expect(pedidosDelBanco.every((url) => url.includes(`materia_id=${MAT}`))).toBe(true)
    expect(screen.queryByText(/Solo de esta materia/)).toBeNull()
  })
})
