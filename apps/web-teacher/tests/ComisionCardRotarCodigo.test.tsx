/**
 * Generar un código de invitación nuevo desde la tarjeta de la comisión
 * (change `rotar-codigo-de-invitacion`).
 *
 * - El botón aparece solo si la tarjeta muestra un código y recibe con qué
 *   rotarlo.
 * - Pide confirmación; «Cancelar» no hace ningún pedido.
 * - Al confirmar muestra el código nuevo y avisa que el anterior no sirve.
 * - Si falla, lo dice y el código sigue siendo el anterior.
 */
import { fireEvent, screen, waitFor } from "@testing-library/react"
import { describe, expect, test, vi } from "vitest"
import { ComisionDelDocenteCard, type ComisionKpis } from "../src/components/ComisionDelDocenteCard"
import type { Comision } from "../src/lib/api"
import { renderWithRouter } from "./_mocks"

const comision: Comision = {
  id: "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
  tenant_id: "00000000-0000-0000-0000-000000000001",
  materia_id: "11111111-1111-1111-1111-111111111111",
  periodo_id: "22222222-2222-2222-2222-222222222222",
  codigo: "C1",
  nombre: "Comisión 1",
  cupo_maximo: 50,
  invite_code: "CGM45A",
  horario: {},
  ai_budget_monthly_usd: "100.00",
  curso_config_hash: null,
  created_at: "2026-03-01T00:00:00Z",
  deleted_at: null,
}

const kpis: ComisionKpis = { alumnos: 42, episodiosSemana: 118, alertas: 3 }

function tarjeta(
  onRotarCodigo?: () => Promise<string>,
  cambios: Partial<Comision> = {},
): JSX.Element {
  return (
    <ComisionDelDocenteCard
      comision={{ ...comision, ...cambios }}
      displayName="Programación I · Comisión 1"
      kpis={kpis}
      {...(onRotarCodigo ? { onRotarCodigo } : {})}
    />
  )
}

async function abrirConfirmacion(): Promise<void> {
  fireEvent.click(await screen.findByRole("button", { name: "Generar código nuevo" }))
  await screen.findByRole("dialog", { name: "¿Generar un código nuevo?" })
}

describe("ComisionDelDocenteCard · generar código nuevo", () => {
  test("muestra el código y el botón para generar uno nuevo", async () => {
    renderWithRouter(tarjeta(vi.fn()))
    expect(await screen.findByTestId("comision-card-codigo")).toHaveTextContent("CGM45A")
    expect(screen.getByRole("button", { name: "Generar código nuevo" })).toBeInTheDocument()
  })

  test("sin con qué rotarlo, muestra el código sin botón", async () => {
    renderWithRouter(tarjeta())
    expect(await screen.findByTestId("comision-card-codigo")).toHaveTextContent("CGM45A")
    expect(screen.queryByRole("button", { name: "Generar código nuevo" })).toBeNull()
  })

  test("sin código (no es staff de la comisión) no hay pastilla ni botón", async () => {
    renderWithRouter(tarjeta(vi.fn(), { invite_code: null }))
    await screen.findByTestId("comision-card")
    expect(screen.queryByTestId("comision-card-invitacion")).toBeNull()
    expect(screen.queryByRole("button", { name: "Generar código nuevo" })).toBeNull()
  })

  test("la confirmación dice qué código deja de servir", async () => {
    renderWithRouter(tarjeta(vi.fn()))
    await abrirConfirmacion()
    const dialogo = screen.getByRole("dialog")
    expect(dialogo).toHaveTextContent("CGM45A")
    expect(dialogo).toHaveTextContent(/deja de servir/)
    expect(dialogo).toHaveTextContent(/no se ven afectados/)
  })

  test("cancelar cierra sin hacer ningún pedido", async () => {
    const rotar = vi.fn()
    renderWithRouter(tarjeta(rotar))
    await abrirConfirmacion()

    fireEvent.click(screen.getByTestId("rotar-codigo-cancelar"))

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull())
    expect(rotar).not.toHaveBeenCalled()
    expect(screen.getByTestId("comision-card-codigo")).toHaveTextContent("CGM45A")
  })

  test("al confirmar muestra el código nuevo y avisa que el anterior no sirve", async () => {
    const rotar = vi.fn().mockResolvedValue("R7KQ2M")
    renderWithRouter(tarjeta(rotar))
    await abrirConfirmacion()

    fireEvent.click(screen.getByTestId("rotar-codigo-confirmar"))

    const aviso = await screen.findByTestId("comision-card-codigo-nuevo")
    expect(aviso).toHaveTextContent("Código nuevo: R7KQ2M. El anterior ya no sirve.")
    expect(screen.getByTestId("comision-card-codigo")).toHaveTextContent("R7KQ2M")
    expect(screen.queryByRole("dialog")).toBeNull()
    expect(rotar).toHaveBeenCalledTimes(1)
  })

  test("mientras se genera los dos botones quedan deshabilitados", async () => {
    let terminar: (codigo: string) => void = () => {}
    const rotar = vi.fn(
      () =>
        new Promise<string>((resolve) => {
          terminar = resolve
        }),
    )
    renderWithRouter(tarjeta(rotar))
    await abrirConfirmacion()

    fireEvent.click(screen.getByTestId("rotar-codigo-confirmar"))

    const confirmar = await screen.findByTestId("rotar-codigo-confirmar")
    await waitFor(() => expect(confirmar).toBeDisabled())
    expect(confirmar).toHaveTextContent("Generando…")
    expect(screen.getByTestId("rotar-codigo-cancelar")).toBeDisabled()
    // Un segundo clic no manda otro pedido.
    fireEvent.click(confirmar)
    expect(rotar).toHaveBeenCalledTimes(1)

    terminar("R7KQ2M")
    await screen.findByTestId("comision-card-codigo-nuevo")
  })

  test("si falla lo dice y el código sigue siendo el anterior", async () => {
    const rotar = vi.fn().mockRejectedValue(new Error("503"))
    renderWithRouter(tarjeta(rotar))
    await abrirConfirmacion()

    fireEvent.click(screen.getByTestId("rotar-codigo-confirmar"))

    const error = await screen.findByRole("alert")
    expect(error).toHaveTextContent(
      "No se pudo generar el código nuevo. El código sigue siendo CGM45A. Probá de nuevo.",
    )
    expect(screen.getByTestId("comision-card-codigo")).toHaveTextContent("CGM45A")
    expect(screen.queryByRole("dialog")).toBeNull()
  })
})
