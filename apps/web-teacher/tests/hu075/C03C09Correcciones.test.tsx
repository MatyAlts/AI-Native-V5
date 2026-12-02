/**
 * Aceptación HU-075 · C03 y C09 en la lista de Correcciones (orquestador,
 * antes de construir; el constructor no la modifica).
 *
 * C03  Correcciones: la entrega más nueva primero.
 * C09  Estados con nombre propio donde aparezcan: «Devuelto para rehacer»
 *      (entrega `returned`) y «Reentregado» (`submitted` con `es_reentrega`).
 *
 * Contrato observable: cada fila sigue siendo `data-testid="entrega-row"`
 * (ya existía y lo usan las pruebas de secciones); el alumno se identifica
 * por el nombre que devuelve `/students/profiles`.
 *
 * Nota: `CorreccionesSecciones.test.tsx` fija hoy el orden inverso (de la más
 * vieja a la más nueva). Esa prueba es anterior y cambia con esta historia.
 */
import { cleanup, screen, waitFor } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { CorreccionesView } from "../../src/views/CorreccionesView"
import { renderWithRouter } from "../_mocks"
import { esperarSoloEndpointsExistentes } from "./_hu075"

const COM = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
const TP = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
const getToken = () => Promise.resolve("dev-token")

type Est = "draft" | "submitted" | "graded" | "returned"

function entrega(
  n: number,
  estado: Est,
  submitted_at: string | null,
  extra: { es_reentrega?: boolean; nota_final?: number | null } = {},
) {
  return {
    id: `e00${n}`,
    tenant_id: "t1",
    tarea_practica_id: TP,
    comision_id: COM,
    student_pseudonym: `b1b1b1b1-0001-0001-0001-00000000000${n}`,
    estado,
    ejercicio_estados: [
      {
        orden: 1,
        completado: true,
        episode_id: null,
        ejercicio_id: null,
        completed_at: null,
      },
    ],
    submitted_at,
    created_at: "2026-11-01T10:00:00Z",
    updated_at: submitted_at ?? "2026-11-01T10:00:00Z",
    es_reentrega: extra.es_reentrega ?? false,
    nota_final: extra.nota_final ?? null,
    graded_at: null,
    tarea_codigo: "TP 3",
    tarea_titulo: "Estructuras condicionales",
    artefacto_sha256: null,
    legacy: false,
  }
}

const NOMBRES: Record<string, string> = {
  "b1b1b1b1-0001-0001-0001-000000000001": "Ana Vieja",
  "b1b1b1b1-0001-0001-0001-000000000002": "Beto Medio",
  "b1b1b1b1-0001-0001-0001-000000000003": "Carla Nueva",
  "b1b1b1b1-0001-0001-0001-000000000004": "Dario Devuelto",
  "b1b1b1b1-0001-0001-0001-000000000005": "Eva Reentrega",
}

function stub(todas: ReturnType<typeof entrega>[]) {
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
      const q = new URL(u, "http://x").searchParams
      if (u.includes("/students/profiles")) {
        return json(
          Object.entries(NOMBRES).map(([student_pseudonym, full_name]) => ({
            student_pseudonym,
            full_name,
            email: `${full_name.split(" ")[0]?.toLowerCase()}@utn.edu.ar`,
            updated_at: null,
          })),
        )
      }
      if (u.includes("/api/v1/entregas/conteos")) {
        const c = (e: Est) => todas.filter((x) => x.estado === e).length
        return json({
          draft: c("draft"),
          submitted: c("submitted"),
          graded: c("graded"),
          returned: c("returned"),
          reentregas: todas.filter((x) => x.es_reentrega).length,
        })
      }
      if (u.includes("/api/v1/entregas?")) {
        const estado = q.get("estado")
        const data = estado ? todas.filter((x) => x.estado === estado) : todas
        return json({ data, meta: { cursor_next: null } })
      }
      return json({ data: [], meta: { cursor_next: null } })
    }),
  )
}

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

function filaDe(nombre: string): HTMLElement {
  const fila = screen.getAllByTestId("entrega-row").find((f) => f.textContent?.includes(nombre))
  if (!fila) throw new Error(`no hay fila de ${nombre}`)
  return fila
}

describe("HU-075 C03 · la entrega más nueva primero", () => {
  it("C03 las pendientes van de la más nueva a la más vieja", async () => {
    // El servidor las devuelve en otro orden (ordena por id), a propósito.
    stub([
      entrega(2, "submitted", "2026-11-20T10:00:00Z"),
      entrega(1, "submitted", "2026-11-01T10:00:00Z"),
      entrega(3, "submitted", "2026-12-01T17:50:00Z"),
    ])
    renderWithRouter(<CorreccionesView comisionId={COM} getToken={getToken} />)
    await waitFor(() => expect(screen.getAllByTestId("entrega-row")).toHaveLength(3))
    await waitFor(() =>
      expect(screen.getAllByTestId("entrega-row")[0]).toHaveTextContent(/Carla|Ana|Beto/),
    )
    const orden = screen
      .getAllByTestId("entrega-row")
      .map((f) => (f.textContent ?? "").match(/Ana|Beto|Carla/)?.[0])
    expect(orden).toEqual(["Carla", "Beto", "Ana"])
    esperarSoloEndpointsExistentes()
  })
})

describe("HU-075 C09 · estados con nombre propio en la lista", () => {
  it("C09 una entrega devuelta dice «Devuelto para rehacer»", async () => {
    stub([
      entrega(3, "submitted", "2026-12-01T17:50:00Z"),
      entrega(4, "returned", "2026-11-25T10:00:00Z", { nota_final: 4 }),
    ])
    renderWithRouter(<CorreccionesView comisionId={COM} getToken={getToken} />)
    await waitFor(() => expect(screen.getAllByTestId("entrega-row").length).toBeGreaterThan(1))
    await waitFor(() => expect(filaDe("Dario")).toBeDefined())
    expect(filaDe("Dario")).toHaveTextContent(/Devuelto para rehacer/)
    expect(filaDe("Carla")).not.toHaveTextContent(/Devuelto para rehacer/)
  })

  it("C09 una reentrega dice «Reentregado» y una entrega nueva no", async () => {
    stub([
      entrega(3, "submitted", "2026-12-01T17:50:00Z"),
      entrega(5, "submitted", "2026-11-30T10:00:00Z", { es_reentrega: true, nota_final: 5 }),
    ])
    renderWithRouter(<CorreccionesView comisionId={COM} getToken={getToken} />)
    await waitFor(() => expect(screen.getAllByTestId("entrega-row")).toHaveLength(2))
    await waitFor(() => expect(filaDe("Eva")).toBeDefined())
    expect(filaDe("Eva")).toHaveTextContent(/Reentregado/)
    expect(filaDe("Carla")).not.toHaveTextContent(/Reentregado/)
  })
})
