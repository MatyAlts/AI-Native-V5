/**
 * Cartel "X la esta corrigiendo" (spec correccion-presencia, "Grading view
 * shows who else is grading"): latido al abrir y cada 30 s, retiro al cerrar,
 * y un error del latido no muestra nada ni rompe el formulario.
 */
import { act, cleanup, render, renderHook, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

vi.mock("../src/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("../src/lib/api")>()
  return { ...real, anunciarPresencia: vi.fn(), retirarPresencia: vi.fn() }
})

import { AvisoPresencia } from "../src/components/AvisoPresencia"
import { LATIDO_PRESENCIA_MS, usePresenciaCorreccion } from "../src/hooks/usePresenciaCorreccion"
import { anunciarPresencia, retirarPresencia } from "../src/lib/api"

const anunciar = vi.mocked(anunciarPresencia)
const retirar = vi.mocked(retirarPresencia)
const getToken = () => Promise.resolve("t")
const ANA = { email: "ana.perez@frm.utn.edu.ar", desde: "2026-12-14T21:00:00Z" }
const JUAN = { email: "jlopez@frm.utn.edu.ar", desde: "2026-12-14T21:01:00Z" }

beforeEach(() => {
  vi.useFakeTimers()
  anunciar.mockReset()
  retirar.mockReset()
  retirar.mockResolvedValue(undefined)
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

async function flush() {
  await act(async () => {
    await Promise.resolve()
  })
}

describe("usePresenciaCorreccion", () => {
  it("avisa al abrir y cada 30 s, y devuelve a los otros", async () => {
    anunciar.mockResolvedValue([ANA])
    const { result } = renderHook(() => usePresenciaCorreccion("e1", getToken, true))
    await flush()
    expect(anunciar).toHaveBeenCalledTimes(1)
    expect(result.current).toEqual([ANA])

    await act(async () => {
      vi.advanceTimersByTime(LATIDO_PRESENCIA_MS)
    })
    expect(anunciar).toHaveBeenCalledTimes(2)
  })

  it("la lista se vacía cuando el otro docente se va", async () => {
    anunciar.mockResolvedValueOnce([ANA]).mockResolvedValue([])
    const { result } = renderHook(() => usePresenciaCorreccion("e1", getToken, true))
    await flush()
    expect(result.current).toEqual([ANA])
    await act(async () => {
      vi.advanceTimersByTime(LATIDO_PRESENCIA_MS)
    })
    await flush()
    expect(result.current).toEqual([])
  })

  it("retira el aviso al cerrar y deja de latir", async () => {
    anunciar.mockResolvedValue([])
    const { unmount } = renderHook(() => usePresenciaCorreccion("e1", getToken, true))
    await flush()
    unmount()
    expect(retirar).toHaveBeenCalledWith("e1", expect.any(Function))
    await act(async () => {
      vi.advanceTimersByTime(LATIDO_PRESENCIA_MS * 3)
    })
    expect(anunciar).toHaveBeenCalledTimes(1)
  })

  it("si el latido falla no muestra nada y sigue intentando", async () => {
    anunciar.mockRejectedValueOnce(new Error("500")).mockResolvedValue([ANA])
    const { result } = renderHook(() => usePresenciaCorreccion("e1", getToken, true))
    await flush()
    expect(result.current).toEqual([])
    await act(async () => {
      vi.advanceTimersByTime(LATIDO_PRESENCIA_MS)
    })
    await flush()
    expect(result.current).toEqual([ANA])
  })

  it("con el formulario en solo lectura no avisa", async () => {
    renderHook(() => usePresenciaCorreccion("e1", getToken, false))
    await flush()
    expect(anunciar).not.toHaveBeenCalled()
  })

  it("un getToken nuevo en cada render no reinicia el latido", async () => {
    anunciar.mockResolvedValue([])
    const { rerender } = renderHook(() =>
      usePresenciaCorreccion("e1", () => Promise.resolve("t"), true),
    )
    await flush()
    rerender()
    rerender()
    await flush()
    expect(anunciar).toHaveBeenCalledTimes(1)
  })
})

describe("AvisoPresencia", () => {
  it("nombra a un docente", () => {
    render(<AvisoPresencia otros={[ANA]} />)
    const aviso = screen.getByTestId("aviso-presencia")
    expect(aviso.textContent).toContain("ana.perez@frm.utn.edu.ar también está corrigiendo")
    expect(aviso.textContent).toContain("Podés seguir")
  })

  it("nombra a dos docentes", () => {
    render(<AvisoPresencia otros={[ANA, JUAN]} />)
    expect(screen.getByTestId("aviso-presencia").textContent).toContain(
      "ana.perez@frm.utn.edu.ar y jlopez@frm.utn.edu.ar también están corrigiendo",
    )
  })

  it("sin otros no muestra nada", () => {
    const { container } = render(<AvisoPresencia otros={[]} />)
    expect(container.innerHTML).toBe("")
  })
})
