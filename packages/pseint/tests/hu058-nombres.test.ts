/**
 * Aceptación HU-058 (orquestador, antes de construir; el constructor no la
 * modifica). Criterios acordados con Juani el 29/11/2026.
 *
 * C01  Probar no depende del nombre de las variables: el mismo algoritmo con
 *      `total` o con `total_completo` pasa el mismo caso, con la misma
 *      comparación de salida que usa la plataforma.
 *      Control: un algoritmo que muestra otra cosa no lo pasa (el caso
 *      discrimina; si no, C01 pasaría con cualquier programa).
 */
import { salidaCoincide } from "@platform/contracts/comparacion-salida"
import { describe, expect, it } from "vitest"
import { ejecutarConEntrada } from "../src/index"

const caso = { entrada: "3\n4\n", esperado: "Total: 7" }

const conNombre = (v: string) => `Algoritmo suma
    Leer a
    Leer b
    ${v} <- a + b
    Escribir "Total: ", ${v}
FinAlgoritmo`

async function pasa(fuente: string): Promise<boolean> {
  const r = await ejecutarConEntrada(fuente, caso.entrada)
  return r.estado === "ok" && salidaCoincide(r.salida, caso.esperado)
}

describe("HU-058 · Probar no mira los nombres de las variables", () => {
  it("C01 · con `total` pasa", async () => {
    expect(await pasa(conNombre("total"))).toBe(true)
  })

  it("C01 · con `total_completo` pasa igual", async () => {
    expect(await pasa(conNombre("total_completo"))).toBe(true)
  })

  it("C01 · con cualquier otro nombre pasa igual", async () => {
    expect(await pasa(conNombre("resultadoFinal"))).toBe(true)
  })

  it("control · un algoritmo que muestra otra cosa no pasa", async () => {
    const otro = conNombre("total").replace("a + b", "a * b")
    expect(await pasa(otro)).toBe(false)
  })
})
