/**
 * Aceptación HU-063 C05 (orquestador, antes de construir; el constructor no
 * la modifica). Criterios acordados con Juani el 30/11/2026: decisión P1 = C.
 *
 * C05  El docente distingue un ejercicio que el alumno cerró con pruebas en
 *      rojo de uno resuelto: la etiqueta del ejercicio en la corrección dice
 *      «Completado · 1/3 pruebas». Con todas en verde, o sin conteo
 *      (entregas viejas), dice «Completado» a secas. Sin completar,
 *      «Pendiente».
 *
 * La etiqueta sale de `etiquetaEstadoEjercicio` (src/utils/estadoEjercicio.ts)
 * y la vista de correcciones la usa.
 */
import { readFileSync } from "node:fs"
import { resolve } from "node:path"
import { describe, expect, it } from "vitest"
import type { EjercicioEstado } from "../src/lib/api"

type Etiquetar = (e: EjercicioEstado) => string
// Import dinámico: si el módulo todavía no existe, las pruebas fallan por
// aserción y no por error de carga.
async function etiquetador(): Promise<Etiquetar> {
  const ruta = "../src/utils/estadoEjercicio"
  const mod = (await import(/* @vite-ignore */ ruta).catch(() => ({}))) as {
    etiquetaEstadoEjercicio?: Etiquetar
  }
  expect(typeof mod.etiquetaEstadoEjercicio).toBe("function")
  return mod.etiquetaEstadoEjercicio as Etiquetar
}

function estado(parcial: Partial<EjercicioEstado> & Record<string, unknown>): EjercicioEstado {
  return {
    orden: 1,
    completado: true,
    episode_id: "ep",
    ejercicio_id: "ej",
    completed_at: "2026-11-30T12:00:00Z",
    ...parcial,
  } as EjercicioEstado
}

describe("HU-063 C05 · el docente ve cuántas pruebas pasaron", () => {
  it("completado con pruebas en rojo: «Completado · 1/3 pruebas»", async () => {
    const etiquetaEstadoEjercicio = await etiquetador()
    const t = etiquetaEstadoEjercicio(estado({ pruebas_pasadas: 1, pruebas_total: 3 }))
    expect(t).toMatch(/Completado/)
    expect(t).toMatch(/1\/3 pruebas/)
  })

  it("completado con 0 de 2: muestra «0/2 pruebas»", async () => {
    const etiquetaEstadoEjercicio = await etiquetador()
    expect(etiquetaEstadoEjercicio(estado({ pruebas_pasadas: 0, pruebas_total: 2 }))).toMatch(
      /0\/2 pruebas/,
    )
  })

  it("todas en verde: «Completado» a secas", async () => {
    const etiquetaEstadoEjercicio = await etiquetador()
    expect(etiquetaEstadoEjercicio(estado({ pruebas_pasadas: 3, pruebas_total: 3 }))).toBe(
      "Completado",
    )
  })

  it("sin conteo (entrega vieja): «Completado» a secas", async () => {
    const etiquetaEstadoEjercicio = await etiquetador()
    expect(etiquetaEstadoEjercicio(estado({}))).toBe("Completado")
  })

  it("sin completar: «Pendiente»", async () => {
    const etiquetaEstadoEjercicio = await etiquetador()
    expect(etiquetaEstadoEjercicio(estado({ completado: false }))).toBe("Pendiente")
  })

  it("la vista de correcciones usa la etiqueta", () => {
    const fuente = readFileSync(resolve(__dirname, "../src/views/CorreccionesView.tsx"), "utf8")
    expect(fuente).toMatch(/etiquetaEstadoEjercicio\(/)
  })
})
