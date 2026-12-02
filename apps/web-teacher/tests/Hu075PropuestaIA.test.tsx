/**
 * HU-075 (ajuste de la demo, 01/12): en «Vos revisás» la propuesta de la IA ya
 * está cargada en la rúbrica, así que cada ejercicio dice lo que la IA propone
 * en la misma escala del ejercicio («La IA propone 8.7/10») y no «Active-IA
 * sugiere 87/100 … no se guarda ni rellena la calificación», que contradice el
 * flujo. Fuera del flujo de revisión el panel sigue como antes
 * (`CorreccionIAPanel.test.tsx`).
 */
import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { CorreccionIAPanel } from "../src/components/CorreccionIAPanel"
import { setupFetchMock } from "./_mocks"

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const correccion = {
  id: "c1",
  entrega_id: "e1",
  tp_ejercicio_id: "ej-1",
  orden: 1,
  estado: "done",
  rubrica_id: "nativa:v1",
  nota_100: 87,
  desglose: [],
  tests_snapshot: { compila: true, ejecutado: true, total: 2, passed: 2 },
  artefacto_sha256: "a",
  error_code: null,
  error_detail: null,
  es_infraestructura: false,
  external_correccion_id: null,
  tiene_pdf: false,
  created_at: "2026-12-01T10:00:00Z",
  finished_at: "2026-12-01T10:00:05Z",
}

describe("HU-075 · la propuesta de la IA en «Vos revisás»", () => {
  it("dice la nota de la IA en la escala del ejercicio y no que no se guarda", async () => {
    setupFetchMock({ "/correccion-ia": () => ({ correcciones: [correccion] }) })
    render(<CorreccionIAPanel entregaId="e1" orden={1} getToken={async () => "t"} enRevision />)
    const resultado = await screen.findByTestId("correccion-ia-resultado")
    expect(resultado).toHaveTextContent(/La IA propone 8\.7\/10/)
    expect(resultado).not.toHaveTextContent(/\/100/)
    expect(resultado).not.toHaveTextContent(/no se guarda/i)
  })
})
