/**
 * Aceptación HU-059 + HU-061 (orquestador, antes de construir; el constructor
 * no la modifica). Criterios acordados con Juani el 29/11/2026.
 *
 * C01  El diagrama de las consignas (```diagrama en `MarkdownRenderer`) y del
 *      editor usa el perfil de la plataforma: `x = 5` es una asignación y se
 *      dibuja como proceso, no como error de sintaxis.
 */
import { render, screen } from "@testing-library/react"
import { describe, expect, it } from "vitest"
import { DiagramaFlujo } from "./DiagramaFlujo"
import { MarkdownRenderer } from "./MarkdownRenderer"

const IGUAL = `Algoritmo igual
	Definir x Como Entero
	x = 5
	Escribir x
FinAlgoritmo`

describe("DiagramaFlujo con el perfil de la plataforma", () => {
  it("`x = 5` se dibuja como proceso", () => {
    const { container } = render(<DiagramaFlujo fuente={IGUAL} />)
    expect(screen.queryByRole("alert")).toBeNull()
    const tipos = [...container.querySelectorAll("g[data-tipo]")].map((g) =>
      g.getAttribute("data-tipo"),
    )
    expect(tipos).toEqual(["inicio", "proceso", "proceso", "salida", "fin"])
  })

  it("en una consigna, el bloque ```diagrama con `=` se dibuja", () => {
    const { container } = render(
      <MarkdownRenderer content={`# Consigna\n\n\`\`\`diagrama\n${IGUAL}\n\`\`\`\n`} />,
    )
    expect(screen.queryByRole("alert")).toBeNull()
    expect(container.querySelectorAll('svg[role="img"]').length).toBe(1)
  })
})
