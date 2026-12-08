/**
 * El alumno no elige universidad (revisión de la comisión Test del Pre, 07/12/2026).
 *
 * `TenantSelector` ya no dibuja el desplegable «Universidad» (UM / UTN), aunque la
 * cuenta esté en dos. Pero sigue eligiendo la universidad activa: `main.tsx` manda
 * ese valor en `x-selected-tenant` y sin él no se resuelven las «Mis materias».
 */
import { render, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { SELECTED_TENANT_STORAGE_KEY } from "../src/auth"
import { TenantSelector } from "../src/components/TenantSelector"

const UNIVERSIDADES = [
  { id: "u1", tenant_id: "tenant-utn", nombre: "Universidad Tecnológica Nacional", codigo: "UTN" },
  { id: "u2", tenant_id: "tenant-um", nombre: "Universidad de Mendoza", codigo: "UM" },
]

beforeEach(() => {
  localStorage.clear()
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response(JSON.stringify({ data: UNIVERSIDADES }), { status: 200 })),
  )
})

afterEach(() => {
  vi.unstubAllGlobals()
  localStorage.clear()
})

describe("TenantSelector del alumno", () => {
  it("no muestra el desplegable aunque la cuenta esté en dos universidades", async () => {
    const { container } = render(<TenantSelector />)
    await waitFor(() => expect(localStorage.getItem(SELECTED_TENANT_STORAGE_KEY)).not.toBeNull())
    expect(container.querySelector("select")).toBeNull()
    expect(container.textContent).toBe("")
  })

  it("sin elección previa, elige la primera por nombre", async () => {
    render(<TenantSelector />)
    await waitFor(() => expect(localStorage.getItem(SELECTED_TENANT_STORAGE_KEY)).toBe("tenant-um"))
  })

  it("respeta la elección guardada si sigue siendo válida", async () => {
    localStorage.setItem(SELECTED_TENANT_STORAGE_KEY, "tenant-utn")
    render(<TenantSelector />)
    await waitFor(() => expect(fetch).toHaveBeenCalled())
    expect(localStorage.getItem(SELECTED_TENANT_STORAGE_KEY)).toBe("tenant-utn")
  })
})
