/**
 * HU-114 (aceptacion): la plataforma se llama «Active Socrático» del lado docente.
 * C01: la pestaña. C03: los dos encabezados de `__root.tsx` (panel y estudio) y el
 * menú plegado. Se lee el fuente porque el layout docente monta Clerk, el selector
 * de comisión y el menú; lo que se mira es texto fijo del JSX.
 */
import { readFileSync } from "node:fs"
import { resolve } from "node:path"
import { describe, expect, it } from "vitest"

const leer = (p: string) => readFileSync(resolve(__dirname, "..", p), "utf8")

describe("HU-114 · el docente ve «Active Socrático»", () => {
  it("C01: la pestaña del navegador dice «Active Socrático · Docente»", () => {
    expect(leer("index.html")).toContain("<title>Active Socrático · Docente</title>")
  })

  it("C03: los encabezados del panel y del estudio dicen «Active Socrático»", () => {
    const root = leer("src/routes/__root.tsx")
    expect(root.match(/Active Socrático <span/g)?.length).toBe(2)
    expect(root).not.toContain("Plataforma N4")
  })

  it("C03: el menú plegado muestra la sigla «AS», no «N4»", () => {
    const root = leer("src/routes/__root.tsx")
    expect(root).not.toContain('collapsedHeaderLabel="N4"')
    expect(root).toContain('collapsedHeaderLabel="AS"')
  })
})
