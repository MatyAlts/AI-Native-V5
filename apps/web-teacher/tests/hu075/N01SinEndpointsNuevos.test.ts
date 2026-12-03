/**
 * Aceptación HU-075 · N01 (orquestador, antes de construir; el constructor no
 * la modifica).
 *
 * N01  Ningún cambio de backend ni endpoint nuevo; ninguna función nueva (no
 *      hay mensajes al alumno).
 *
 * Dos redes:
 *   1. Estática: toda URL `/api/v1/...` escrita en `src/` corresponde a un
 *      endpoint que el web-teacher ya llamaba en `main` 85d76fc
 *      (`ENDPOINTS_EXISTENTES` en `_hu075.tsx`).
 *   2. Dinámica: cada prueba montada de este directorio llama a
 *      `esperarSoloEndpointsExistentes()` con las URLs que pidió de verdad.
 *
 * Esta prueba pasa contra `main`: es una guarda negativa, no un criterio a
 * construir. Que el backend no cambie lo verifica el orquestador con
 * `git diff --stat main -- apps/ packages/` (solo `apps/web-teacher`).
 */
import { readFileSync, readdirSync, statSync } from "node:fs"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"
import { describe, expect, it } from "vitest"
import { endpointsNuevos, plantillaConocida } from "./_hu075"

const SRC = join(dirname(fileURLToPath(import.meta.url)), "../../src")

function archivos(dir: string): string[] {
  return readdirSync(dir).flatMap((n) => {
    const r = join(dir, n)
    return statSync(r).isDirectory() ? archivos(r) : /\.(ts|tsx)$/.test(n) ? [r] : []
  })
}

function plantillasEnSrc(): { archivo: string; url: string }[] {
  const out: { archivo: string; url: string }[] = []
  for (const archivo of archivos(SRC)) {
    if (archivo.endsWith("routeTree.gen.ts")) continue
    const texto = readFileSync(archivo, "utf-8")
    for (const m of texto.matchAll(/[`"'](\/api\/v1\/[^`"'\s]*)[`"']/g)) {
      out.push({ archivo: archivo.replace(SRC, "src"), url: m[1] as string })
    }
  }
  return out
}

describe("HU-075 N01 · sin endpoints nuevos", () => {
  it("N01 toda URL /api/v1 del código del panel ya existía", () => {
    const desconocidas = plantillasEnSrc().filter(({ url }) => !plantillaConocida(url))
    expect(
      desconocidas.map((d) => `${d.archivo}: ${d.url}`),
      "endpoints que no estaban en main",
    ).toEqual([])
  })

  it("N01 el chequeo dinámico distingue un endpoint inventado (control)", () => {
    expect(endpointsNuevos(["/api/v1/entregas/abc/calificar"])).toEqual([])
    expect(endpointsNuevos(["/api/v1/analytics/cohort/x/desanimo"])).toEqual([
      "/api/v1/analytics/cohort/x/desanimo",
    ])
    expect(endpointsNuevos(["/api/v1/mensajes-al-alumno"])).toEqual(["/api/v1/mensajes-al-alumno"])
  })
})
