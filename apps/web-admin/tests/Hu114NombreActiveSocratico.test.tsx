/**
 * HU-114 (aceptacion): el admin se llama «Active Socrático».
 * C01: la pestaña. C02: el ingreso (montado) y el menú, donde decía «AI-Native N4».
 */
import { readFileSync } from "node:fs"
import { resolve } from "node:path"
import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"

vi.mock("@clerk/clerk-react", () => ({ SignIn: () => null }))

afterEach(cleanup)

const leer = (p: string) => readFileSync(resolve(__dirname, "..", p), "utf8")

describe("HU-114 · el admin ve «Active Socrático»", () => {
  it("C01: la pestaña del navegador dice «Active Socrático · Admin»", () => {
    expect(leer("index.html")).toContain("<title>Active Socrático · Admin</title>")
  })

  it("C02: la pantalla de ingreso dice «Active Socrático»", async () => {
    const { LoginPage } = await import("../src/pages/LoginPage")
    render(<LoginPage />)
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Active Socrático")
    expect(document.body.textContent).not.toContain("AI-Native")
  })

  it("C02: el menú dice «Active Socrático» y plegado «AS»", () => {
    const router = leer("src/router/Router.tsx")
    expect(router).toContain('headerLabel="Active Socrático"')
    expect(router).toContain('collapsedHeaderLabel="AS"')
    expect(router).not.toContain("AI-Native N4")
  })
})
