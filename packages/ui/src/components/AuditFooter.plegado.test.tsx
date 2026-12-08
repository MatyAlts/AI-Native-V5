/**
 * P6 (revisión de la comisión Test del Pre, 07/12/2026): el pie de auditoría
 * de la web del alumno queda plegado. Los datos siguen ahí (FIX-18), detrás de
 * «Datos de auditoría». Sin `plegado`, el pie es el de siempre.
 */
import { cleanup, render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it } from "vitest"
import { AuditFooter } from "./AuditFooter"

afterEach(() => {
  cleanup()
  window.sessionStorage.clear()
})

describe("AuditFooter plegado", () => {
  it("muestra solo «Datos de auditoría» y al abrirlo los mismos datos", async () => {
    render(<AuditFooter episodeId={null} classifierHash={null} plegado />)
    const detalle = screen.getByTestId("audit-footer-plegado") as HTMLDetailsElement
    expect(screen.getByText("Datos de auditoría")).toBeInTheDocument()
    expect(detalle.open).toBe(false)
    await userEvent.click(screen.getByText("Datos de auditoría"))
    expect(detalle.open).toBe(true)
    expect(screen.getByTestId("audit-chain-label")).toHaveTextContent("cadena:")
    expect(screen.getByText(/quedó registrado sin cambios/)).toBeInTheDocument()
  })

  it("sin plegado sigue como siempre, a la vista", () => {
    render(<AuditFooter episodeId={null} classifierHash={null} />)
    expect(screen.queryByTestId("audit-footer-plegado")).toBeNull()
    expect(screen.getByTestId("audit-chain-label")).toBeVisible()
  })
})
