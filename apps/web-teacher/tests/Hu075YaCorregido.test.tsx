/**
 * HU-075 (ajuste de la demo, 01/12): con todos los ejercicios ya corregidos
 * por la IA, «Corregir todo con IA» no puede seguir invitando a gastar cuota
 * otra vez. Pasa a «Ya corregido con IA», deshabilitado, y volver a corregir
 * queda como acción secundaria explícita.
 */
import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { CorregirTodoIA } from "../src/components/CorregirTodoIA"
import { useColaCorreccionIA } from "../src/hooks/useColaCorreccionIA"
import type { CorreccionIA } from "../src/lib/api"

const getToken = async () => "t"

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

function correccion(orden: number, estado: CorreccionIA["estado"]): CorreccionIA {
  return {
    id: `c-${orden}`,
    entrega_id: "E1",
    tp_ejercicio_id: null,
    orden,
    estado,
    rubrica_id: "nativa:x",
    nota_100: estado === "done" ? 90 : null,
    desglose: [],
    tests_snapshot: {},
    artefacto_sha256: "sha",
    error_code: null,
    error_detail: null,
    es_infraestructura: false,
    external_correccion_id: null,
    tiene_pdf: false,
    created_at: "2026-12-01T10:00:00Z",
    finished_at: null,
  } as CorreccionIA
}

function Harness({ correcciones }: { correcciones: CorreccionIA[] }) {
  const cola = useColaCorreccionIA(getToken, { pollMs: 15 })
  return (
    <CorregirTodoIA
      entregaId="E1"
      ordenes={[1, 2, 3]}
      tituloDe={(o) => `Ejercicio ${o}`}
      correcciones={correcciones}
      cola={cola}
      getToken={getToken}
    />
  )
}

describe("HU-075 · «Corregir todo con IA» cuando ya está todo corregido", () => {
  it("con los tres listos dice «Ya corregido con IA» y está deshabilitado", () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new Error("no se pide nada"))))
    render(<Harness correcciones={[1, 2, 3].map((o) => correccion(o, "done"))} />)
    expect(screen.getByRole("button", { name: /Ya corregido con IA/ })).toBeDisabled()
    expect(screen.queryByRole("button", { name: /^Corregir todo con IA$/ })).toBeNull()
    expect(screen.getByRole("button", { name: /Volver a corregir/ })).toBeEnabled()
  })

  it("con uno sin corregir sigue ofreciendo «Corregir todo con IA»", () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new Error("no se pide nada"))))
    render(<Harness correcciones={[correccion(1, "done"), correccion(2, "done")]} />)
    expect(screen.getByRole("button", { name: /Corregir todo con IA/ })).toBeEnabled()
    expect(screen.queryByRole("button", { name: /Ya corregido con IA/ })).toBeNull()
  })
})
