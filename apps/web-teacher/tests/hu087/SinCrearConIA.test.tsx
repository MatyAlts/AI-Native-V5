/**
 * Aceptación HU-087 (orquestador, antes de construir; el constructor no la
 * modifica).
 *
 * Reunión docente del 03/12/2026 (pedido de Neyén): sacar el botón «Crear con
 * IA» del banco de ejercicios del panel docente. Decisión de Juani: se
 * ESCONDE, no se borra; el generador del servidor y la función del cliente
 * quedan donde están, para poder volver a mostrarlo.
 *
 * C01  El banco de ejercicios no muestra un botón «Crear con IA».
 * C02  La ayuda del banco y el recorrido guiado no lo mencionan.
 * N01  «Crear manual» e «Importar JSON» siguen en el banco.
 * N02  Es reversible: `generateEjercicioWithAI` sigue exportada en `lib/api.ts`.
 */
import { readFileSync } from "node:fs"
import { resolve } from "node:path"
import { cleanup, screen } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import * as api from "../../src/lib/api"
import { EjerciciosView } from "../../src/views/EjerciciosView"
import { renderWithRouter, setupFetchMock } from "../_mocks"

const COM = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
const MAT = "99999999-9999-9999-9999-999999999999"

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

async function montar() {
  setupFetchMock({
    "/api/v1/comisiones/mis": () => ({
      data: [{ id: COM, materia_id: MAT, materia_nombre: "Programacion 1" }],
      meta: { cursor_next: null },
    }),
    "/api/v1/ejercicios": () => ({ data: [], meta: { cursor_next: null } }),
  })
  renderWithRouter(<EjerciciosView comisionId={COM} getToken={async () => "tok"} />)
  // Guarda contra la prueba vacía: la barra de acciones ya está dibujada.
  await screen.findByRole("button", { name: /Crear manual/ }, { timeout: 4000 })
}

function fuente(ruta: string): string {
  return readFileSync(resolve(__dirname, "../../src", ruta), "utf-8")
}

describe("HU-087 · el banco de ejercicios no ofrece «Crear con IA»", () => {
  it("C01 · no hay botón «Crear con IA»", async () => {
    await montar()
    expect(screen.queryByRole("button", { name: /Crear con IA/i })).toBeNull()
  })

  it("C02 · la ayuda y el recorrido guiado no lo mencionan", () => {
    for (const archivo of ["utils/helpContent.tsx", "tour/vistas.tsx"]) {
      expect(fuente(archivo), `${archivo} sigue nombrando «Crear con IA»`).not.toMatch(
        /Crear con IA/i,
      )
    }
  })

  it("N01 · «Crear manual» e «Importar JSON» siguen", async () => {
    await montar()
    expect(screen.getByRole("button", { name: /Crear manual/ })).toBeTruthy()
    expect(screen.getByRole("button", { name: /Importar JSON/ })).toBeTruthy()
  })

  it("N02 · el generador del cliente sigue existiendo (se esconde, no se borra)", () => {
    expect(typeof (api as Record<string, unknown>).generateEjercicioWithAI).toBe("function")
  })
})
