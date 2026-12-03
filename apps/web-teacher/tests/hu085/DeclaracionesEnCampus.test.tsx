/**
 * Aceptación HU-085, lado docente (orquestador, antes de construir; el
 * constructor no la modifica). Ver el diseño completo en
 * `apps/academic-service/tests/unit/test_hu085_declaracion_unidad.py` y
 * `apps/web-student/tests/hu085/`.
 *
 * El docente escribe las declaraciones de «¿Estás listo para el TP?» en el
 * editor de la unidad del Campus, una por renglón, y ve quién declaró.
 *
 * DISEÑO PEDIDO
 * -------------
 * - En `CampusView`, el editor de la unidad (el que tiene
 *   `#campus-introduccion` y «Guardar unidad») suma un textarea con etiqueta
 *   que nombra la declaración (texto que contenga «declara», por ejemplo
 *   «Antes del TP, el alumno declara que sabe… (una por renglón)»), precargado
 *   con las declaraciones de la unidad, una por renglón.
 * - «Guardar unidad» manda en el PATCH `declaraciones` como lista: un elemento
 *   por renglón no vacío. Vaciar el campo manda `[]` (sin declaración).
 * - En el editor se ve cuántos alumnos ya declararon
 *   (`GET /api/v1/unidades/{id}/declaraciones`), por ejemplo «2 alumnos ya
 *   declararon».
 *
 * C10  El editor muestra las declaraciones existentes, una por renglón.
 * C11  Guardar manda `declaraciones` como lista sin renglones vacíos.
 * C12  Se ve cuántos alumnos declararon.
 * N06  Vaciar el campo manda una lista vacía.
 */
import { cleanup, fireEvent, screen, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { CampusView } from "../../src/views/CampusView"
import { renderWithRouter } from "../_mocks"

const COM = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
const U1 = "11111111-1111-1111-1111-111111111111"

function unidad(declaraciones: string[] | null) {
  return {
    id: U1,
    tenant_id: "t",
    comision_id: COM,
    nombre: "Unidad 3",
    descripcion: null,
    orden: 0,
    introduccion_html: "<p>Intro</p>",
    fecha_apertura: null,
    declaraciones,
    created_by: "u",
    created_at: "x",
    updated_at: null,
    deleted_at: null,
  }
}

function montar(declaraciones: string[] | null) {
  const patches: Record<string, unknown>[] = []
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString()
      const metodo = (init?.method ?? "GET").toUpperCase()
      const json = (data: unknown) =>
        ({
          ok: true,
          status: 200,
          json: async () => data,
          text: async () => JSON.stringify(data),
        }) as Response
      if (url.includes("/bienvenida")) return json({ html: "" })
      if (url.includes(`/api/v1/unidades/${U1}/declaraciones`))
        return json({
          data: [
            { student_pseudonym: "s1", declarada_at: "2027-03-10T12:00:00Z" },
            { student_pseudonym: "s2", declarada_at: "2027-03-10T13:00:00Z" },
          ],
        })
      if (url.includes(`/api/v1/unidades/${U1}`) && metodo === "PATCH") {
        const body = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>
        patches.push(body)
        return json({ ...unidad(declaraciones), ...body })
      }
      if (url.includes("/api/v1/unidades"))
        return json({ data: [unidad(declaraciones)], meta: { cursor_next: null } })
      return json({ data: [], meta: { cursor_next: null } })
    }),
  )
  renderWithRouter(<CampusView comisionId={COM} getToken={async () => "t"} hoy="2027-03-01" />)
  return patches
}

async function abrirEditor(): Promise<HTMLTextAreaElement> {
  fireEvent.click(await screen.findByRole("button", { name: "Editar Unidad 3" }))
  return (await screen.findByLabelText(/declara/i)) as HTMLTextAreaElement
}

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn() as unknown as Element["scrollIntoView"]
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe("HU-085 · el docente escribe la declaración de la unidad", () => {
  it("C10 · el editor muestra las declaraciones, una por renglón", async () => {
    montar(["Sé declarar variables", "Sé usar Si-Entonces"])
    const campo = await abrirEditor()
    expect(campo.value).toBe("Sé declarar variables\nSé usar Si-Entonces")
  })

  it("C11 · guardar manda la lista sin renglones vacíos", async () => {
    const patches = montar(null)
    const campo = await abrirEditor()
    fireEvent.change(campo, {
      target: { value: "Sé leer datos con Leer\n\n  Sé mostrar con Escribir  \n" },
    })
    fireEvent.click(screen.getByRole("button", { name: /Guardar unidad/ }))
    await waitFor(() => expect(patches.length).toBeGreaterThan(0))
    const enviadas = patches.at(-1)?.declaraciones as string[]
    expect(enviadas.map((s) => s.trim())).toEqual([
      "Sé leer datos con Leer",
      "Sé mostrar con Escribir",
    ])
  })

  it("C12 · se ve cuántos alumnos declararon", async () => {
    montar(["Sé declarar variables"])
    await abrirEditor()
    expect(await screen.findByText(/2 alumnos ya declararon/i)).toBeTruthy()
  })

  it("N06 · vaciar el campo manda una lista vacía", async () => {
    const patches = montar(["Sé declarar variables"])
    const campo = await abrirEditor()
    fireEvent.change(campo, { target: { value: "" } })
    fireEvent.click(screen.getByRole("button", { name: /Guardar unidad/ }))
    await waitFor(() => expect(patches.length).toBeGreaterThan(0))
    expect(patches.at(-1)?.declaraciones).toEqual([])
  })
})
