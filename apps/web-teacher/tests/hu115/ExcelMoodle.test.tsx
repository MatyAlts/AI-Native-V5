/**
 * Aceptacion HU-115 (web-teacher): bajar el Excel desde Exportar (C01, C07, K01).
 *
 * La escribe el orquestador antes de construir; el constructor no la modifica.
 * Contrato: boton «Descargar Excel» -> GET
 * /api/v1/entregas/estado-academico.xlsx?comision_id=<id> -> descarga un
 * archivo .xlsx. Los alumnos sin mail salen de /students/profiles, que ya existe.
 */
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest"
import { helpContent } from "../../src/utils/helpContent"
import { ExportView } from "../../src/views/ExportView"
import { renderWithRouter } from "../_mocks"

const COMISION = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
const BOTON = /descargar excel/i

const perfil = (n: number, email: string | null) => ({
  student_pseudonym: `c1c1c1c1-0001-0001-0001-00000000000${n}`,
  full_name: `Alumno ${n}`,
  email,
  updated_at: null,
})

let pedidos: string[] = []
let descargas: string[] = []

function montar(opts: { mails?: (string | null)[]; status?: number; comision?: string } = {}) {
  const { mails = ["a@x.com"], status = 200, comision = COMISION } = opts
  vi.stubGlobal(
    "fetch",
    vi.fn(async (u: string | URL | Request) => {
      const url = String(u)
      pedidos.push(url)
      if (url.includes("estado-academico.xlsx")) {
        return {
          ok: status === 200,
          status,
          headers: new Headers(),
          blob: async () => new Blob(["PK"]),
          json: async () => ({ detail: "No sos docente de esta comisión" }),
          text: async () => JSON.stringify({ detail: "No sos docente de esta comisión" }),
        } as unknown as Response
      }
      const body = url.includes("/students/profiles")
        ? mails.map((m, i) => perfil(i, m))
        : { data: [], meta: { cursor_next: null } }
      return {
        ok: true,
        status: 200,
        json: async () => body,
        text: async () => JSON.stringify(body),
      } as Response
    }),
  )
  renderWithRouter(<ExportView getToken={async () => "tok"} comisionIdDefault={comision} />)
}

async function boton(): Promise<HTMLButtonElement> {
  await screen.findByRole("button", { name: /generar dataset/i })
  const b = screen.queryByRole("button", { name: BOTON })
  expect(b, "falta el botón «Descargar Excel»").not.toBeNull()
  return b as HTMLButtonElement
}

beforeEach(() => {
  pedidos = []
  descargas = []
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
    this: HTMLAnchorElement,
  ) {
    descargas.push(this.download)
  })
  URL.createObjectURL = vi.fn(() => "blob:x")
  URL.revokeObjectURL = vi.fn()
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe("HU-115 · Excel para Moodle", () => {
  test("C01 el botón baja el .xlsx de la comisión elegida", async () => {
    montar()
    await userEvent.click(await boton())
    await waitFor(() => expect(descargas).toHaveLength(1))
    expect(descargas[0]).toMatch(/\.xlsx$/)
    const pedido = pedidos.find((p) => p.includes("/api/v1/entregas/estado-academico.xlsx"))
    expect(pedido).toContain(`comision_id=${COMISION}`)
  })

  test("C01 sin una comisión válida el botón no se puede apretar", async () => {
    montar({ comision: "" })
    expect((await boton()).disabled).toBe(true)
  })

  test("C01 si el servidor lo rechaza, lo dice y no baja nada", async () => {
    montar({ status: 403 })
    await userEvent.click(await boton())
    await waitFor(() =>
      expect(document.body.textContent).toMatch(/No sos docente de esta comisión/),
    )
    expect(descargas).toHaveLength(0)
  })

  test("C07 avisa cuántos alumnos no tienen mail", async () => {
    montar({ mails: ["a@x.com", null, ""] })
    await boton()
    await waitFor(() => expect(document.body.textContent).toMatch(/2 alumnos sin mail/i))
  })

  test("C07 con todos los mails no avisa nada", async () => {
    montar({ mails: ["a@x.com", "b@x.com"] })
    await boton()
    await waitFor(() => expect(pedidos.some((p) => p.includes("/students/profiles"))).toBe(true))
    await new Promise((r) => setTimeout(r, 50))
    expect(document.body.textContent).not.toMatch(/sin mail/i)
  })

  test("K01 la ayuda de Exportar explica el Excel y cómo pegarlo en Moodle", () => {
    render(<>{helpContent.export}</>)
    expect(document.body.textContent).toMatch(/Notas para Moodle/)
    expect(document.body.textContent).toMatch(/Pegar desde hoja de c[aá]lculo/i)
  })
})
