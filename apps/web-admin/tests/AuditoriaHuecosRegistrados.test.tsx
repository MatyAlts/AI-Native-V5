/**
 * Auditoria: una cadena con huecos registrados no se muestra como cadena rota
 * (change auditoria-muestra-huecos-registrados).
 */
import { fireEvent, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, test, vi } from "vitest"
import { estadoDeCadena } from "../src/lib/api"
import { AuditoriaPage } from "../src/pages/AuditoriaPage"

const EP = "11111111-2222-3333-4444-555555555555"

const BASE = {
  episode_id: EP,
  events_count: 41,
  failing_seq: null,
  integrity_compromised: true,
  message: "Faltan 2 eventos registrados",
}

function stubVerify(body: unknown) {
  vi.stubGlobal(
    "fetch",
    vi.fn(() =>
      Promise.resolve(
        new Response(JSON.stringify(body), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      ),
    ),
  )
}

async function verificar() {
  render(<AuditoriaPage />)
  fireEvent.change(screen.getByRole("textbox"), { target: { value: EP } })
  fireEvent.click(screen.getByRole("button", { name: /verificar/i }))
  return screen.findByTestId("audit-result")
}

afterEach(() => vi.unstubAllGlobals())

describe("estadoDeCadena", () => {
  test("manda estado_cadena; sin el campo decide valid", () => {
    expect(estadoDeCadena({ ...BASE, valid: false, estado_cadena: "con_huecos_registrados" })).toBe(
      "con_huecos_registrados",
    )
    expect(estadoDeCadena({ ...BASE, valid: true })).toBe("integra")
    expect(estadoDeCadena({ ...BASE, valid: false })).toBe("invalida")
  })
})

describe("AuditoriaPage con huecos registrados", () => {
  test("muestra el estado ambar con la lista de huecos, no «Cadena rota»", async () => {
    stubVerify({
      ...BASE,
      valid: false,
      estado_cadena: "con_huecos_registrados",
      seqs_faltantes: 2,
      huecos_registrados: [
        {
          seq_desde: 17,
          seq_hasta: 17,
          dead_letter_id: 318,
          event_uuid: "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
          seq_del_evento: 17,
          causa: "seq_fuera_de_orden",
          descartado_en: "2026-12-12T21:42:00Z",
        },
        {
          seq_desde: 29,
          seq_hasta: 30,
          dead_letter_id: 321,
          event_uuid: "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
          seq_del_evento: 30,
          causa: "payload_invalido",
          descartado_en: "2026-12-12T21:57:00Z",
        },
      ],
    })
    const card = await verificar()
    expect(card).toHaveAttribute("data-estado-cadena", "con_huecos_registrados")
    expect(card).toHaveTextContent("Cadena con huecos registrados")
    expect(card).toHaveTextContent("faltan 2 eventos")
    // Un solo descarte puede dejar varios seq sin ocupar: no se dice que
    // todos los faltantes fueron descartados.
    expect(card).not.toHaveTextContent(/eventos que la ingesta descarto/)
    expect(card).toHaveTextContent("explicado por un descarte de la ingesta")
    expect(card).not.toHaveTextContent(/cadena rota/i)
    expect(card).not.toHaveTextContent("FAIL")
    const tabla = screen.getByTestId("audit-huecos")
    expect(tabla).toHaveTextContent("seq_fuera_de_orden")
    expect(tabla).toHaveTextContent("29–30")
    expect(tabla).toHaveTextContent("dead_letters #321")
    expect(card).toHaveTextContent(/no que alguien la haya adulterado/i)
  })

  test("una cadena invalida sigue siendo «Cadena rota»", async () => {
    stubVerify({ ...BASE, valid: false, failing_seq: 12, estado_cadena: "invalida" })
    const card = await verificar()
    expect(card).toHaveAttribute("data-estado-cadena", "invalida")
    expect(card).toHaveTextContent("Cadena rota")
    expect(card).toHaveTextContent("FAIL")
  })

  test("una respuesta sin estado_cadena se decide por valid", async () => {
    stubVerify({ ...BASE, valid: true, integrity_compromised: false })
    const card = await verificar()
    expect(card).toHaveAttribute("data-estado-cadena", "integra")
    expect(card).toHaveTextContent("Cadena integra")
  })
})
