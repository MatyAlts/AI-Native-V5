// Contenido en espanol SIN tildes para evitar problemas de encoding en Windows/cp1252.
/**
 * Cliente de `GET /api/v1/entregas/conteos` (change `correcciones-lista-secciones`).
 * Blinda la ruta (un typo da 404 en prod sin que ningun render lo note), que el
 * filtro por TP viaje solo si hay TP, y que los totales lleguen sin reinterpretar.
 */
import { afterEach, describe, expect, it, vi } from "vitest"
import { entregasDocenteApi } from "../src/lib/api"
import { setupFetchMock } from "./_mocks"

const getToken = async () => "tok"
const TOTALES = { draft: 3, submitted: 7, graded: 4, returned: 3, reentregas: 2 }

function ultimaUrl(): string {
  const calls = vi.mocked(fetch).mock.calls
  return String(calls[calls.length - 1]?.[0] ?? "(sin fetch)")
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe("entregasDocenteApi.conteos", () => {
  it("pega a /conteos con la comision y devuelve los totales tal cual", async () => {
    setupFetchMock({ "/api/v1/entregas/conteos": () => TOTALES })
    const r = await entregasDocenteApi.conteos({ comision_id: "c1" }, getToken)
    expect(ultimaUrl()).toBe("/api/v1/entregas/conteos?comision_id=c1")
    expect(r).toEqual(TOTALES)
  })

  it("agrega el TP solo cuando hay filtro", async () => {
    setupFetchMock({ "/api/v1/entregas/conteos": () => TOTALES })
    await entregasDocenteApi.conteos({ comision_id: "c1", tarea_practica_id: "tp9" }, getToken)
    expect(ultimaUrl()).toBe("/api/v1/entregas/conteos?comision_id=c1&tarea_practica_id=tp9")
  })

  it("un error del servidor llega al llamador", async () => {
    setupFetchMock({
      "/api/v1/entregas/conteos": { ok: false, status: 500, body: () => ({ detail: "x" }) },
    })
    await expect(entregasDocenteApi.conteos({ comision_id: "c1" }, getToken)).rejects.toThrow()
  })
})
