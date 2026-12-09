/**
 * ignorar-tildes-en-tests · la casilla del formulario del ejercicio (tarea 6.1).
 *
 * El dato vive en cada caso; la casilla lo opera por ejercicio. Se cubren los
 * tres estados del mockup aprobado (apagada, prendida, mezcla) y el JSON que
 * queda: solo los casos de entrada y salida, y apagar BORRA la clave.
 */
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { IgnorarTildesCheckbox } from "../src/components/IgnorarTildesCheckbox"
import type { TestCaseEjercicio } from "../src/lib/api"
import { aplicarIgnorarTildes, estadoIgnorarTildes } from "../src/utils/ignorarTildes"

afterEach(cleanup)

function tc(id: string, extra: Partial<TestCaseEjercicio> = {}): TestCaseEjercicio {
  return {
    id,
    name: id,
    type: "stdin_stdout",
    code: "",
    expected: "año",
    is_public: true,
    weight: 1,
    ...extra,
  }
}

const ASSERT = tc("a", { type: "pytest_assert", code: "assert f() == 1", expected: null })

describe("estadoIgnorarTildes", () => {
  it("sin casos de entrada y salida", () => {
    expect(estadoIgnorarTildes([])).toBe("sin_casos")
    expect(estadoIgnorarTildes([ASSERT])).toBe("sin_casos")
  })
  it("apagada, prendida y mezcla", () => {
    expect(estadoIgnorarTildes([tc("1"), tc("2")])).toBe("apagada")
    expect(estadoIgnorarTildes([tc("1", { ignorar_tildes: true }), ASSERT])).toBe("prendida")
    expect(estadoIgnorarTildes([tc("1", { ignorar_tildes: true }), tc("2")])).toBe("mezcla")
  })
})

describe("aplicarIgnorarTildes", () => {
  it("prende solo los casos de entrada y salida", () => {
    const r = aplicarIgnorarTildes([tc("1"), ASSERT], true)
    expect(r[0]?.ignorar_tildes).toBe(true)
    expect(r[1]).toEqual(ASSERT)
  })
  it("apagar borra la clave (el JSON queda como si nunca la hubiera tenido)", () => {
    const r = aplicarIgnorarTildes([tc("1", { ignorar_tildes: true })], false)
    expect(r[0]).not.toHaveProperty("ignorar_tildes")
  })
  it("no muta la entrada", () => {
    const casos = [tc("1")]
    aplicarIgnorarTildes(casos, true)
    expect(casos[0]).not.toHaveProperty("ignorar_tildes")
  })
})

describe("<IgnorarTildesCheckbox>", () => {
  it("apagada: un clic la prende en todos los casos", () => {
    const onChange = vi.fn()
    render(<IgnorarTildesCheckbox testCases={[tc("1"), tc("2")]} onChange={onChange} />)
    const casilla = screen.getByRole("checkbox", { name: "Ignorar tildes en la salida" })
    expect(casilla).not.toBeChecked()
    fireEvent.click(casilla)
    const next = onChange.mock.calls[0]?.[0] as TestCaseEjercicio[]
    expect(next.every((c) => c.ignorar_tildes === true)).toBe(true)
  })

  it("prendida: un clic la apaga", () => {
    const onChange = vi.fn()
    render(
      <IgnorarTildesCheckbox testCases={[tc("1", { ignorar_tildes: true })]} onChange={onChange} />,
    )
    const casilla = screen.getByRole("checkbox", { name: "Ignorar tildes en la salida" })
    expect(casilla).toBeChecked()
    fireEvent.click(casilla)
    expect(onChange.mock.calls[0]?.[0]?.[0]).not.toHaveProperty("ignorar_tildes")
  })

  it("mezcla: indeterminada, con el aviso, y un clic la prende en todos", () => {
    const onChange = vi.fn()
    render(
      <IgnorarTildesCheckbox
        testCases={[tc("1", { ignorar_tildes: true }), tc("2", { ignorar_tildes: true }), tc("3")]}
        onChange={onChange}
      />,
    )
    const casilla = screen.getByRole("checkbox", {
      name: "Ignorar tildes en la salida",
    }) as HTMLInputElement
    expect(casilla.indeterminate).toBe(true)
    expect(screen.getByTestId("ignorar-tildes-mezcla").textContent).toContain("2 de 3")
    fireEvent.click(casilla)
    const next = onChange.mock.calls[0]?.[0] as TestCaseEjercicio[]
    expect(next.every((c) => c.ignorar_tildes === true)).toBe(true)
  })

  it("sin casos de entrada y salida: deshabilitada", () => {
    render(<IgnorarTildesCheckbox testCases={[ASSERT]} onChange={vi.fn()} />)
    expect(screen.getByRole("checkbox", { name: "Ignorar tildes en la salida" })).toBeDisabled()
  })
})
