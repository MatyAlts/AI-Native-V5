/**
 * Aceptación HU-084 (orquestador, antes de construir; el constructor no la
 * modifica).
 *
 * Reunión docente del 03/12/2026 (pedido de Neyén, captura de Juani): cuando
 * una prueba de salida falla, la fila «Diferencia» dice
 *   «línea 2, posición 1: se esperaba H (U+0048) y salió h (U+0068)»
 * Eso sirve a un programador, no a alguien que empieza. Juani pidió que diga
 * qué está mal en palabras simples («pusiste la h minúscula y va mayúscula»,
 * «te falta una tilde») y que muestre la palabra, sin línea/posición ni
 * códigos. Los códigos se quedan SOLO cuando los dos caracteres se ven iguales
 * (el «º» contra «°» de la prueba del 20/11, HU-009 C11).
 *
 * DISEÑO PEDIDO (el contrato que fijan estas pruebas)
 * ---------------------------------------------------
 * `src/lib/primeraDiferencia.ts` exporta además
 *   `explicarDiferencia(esperado: string, obtenido: string): string | null`
 * que compara con la MISMA normalización que el veredicto (como
 * `primeraDiferencia`) y devuelve un texto en castellano rioplatense (voseo:
 * «pusiste», «te falta»), o null si no hay diferencia. Nombra la palabra donde
 * está la diferencia entre comillas « ». `CodeEditor.tsx` la usa en la fila
 * «Diferencia» de cada prueba fallida en lugar de `describirDiferencia`.
 *
 * C01  Mayúscula/minúscula: dice que pusiste «h» minúscula y va «H»
 *      mayúscula, y nombra la palabra.
 * C02  Falta la tilde: lo dice, con la letra con tilde y la palabra.
 * C03  Sobra la tilde: lo dice.
 * C04  Falta un espacio / sobra un espacio: lo dice y nombra lo de al lado.
 * C05  Salida más corta: dice que falta texto y muestra lo que falta.
 * C06  Salida más larga: dice que sobra texto y muestra lo que sobra.
 * C07  Otra letra cualquiera: muestra la palabra esperada y la que salió.
 * C08  CodeEditor usa `explicarDiferencia` en la fila «Diferencia».
 * N01  En los casos de arriba no aparecen «posición» ni códigos «U+».
 * N02  Caracteres que se ven iguales («°» y «º»): avisa que se ven parecidos
 *      y sigue dando los dos códigos.
 * N03  Lo que la comparación perdona (espacios al final) no es diferencia: null.
 */
import { readFileSync } from "node:fs"
import { resolve } from "node:path"
import { describe, expect, it } from "vitest"

type Explicar = (esperado: string, obtenido: string) => string | null

async function explicar(esperado: string, obtenido: string): Promise<string> {
  const m = (await import("../../src/lib/primeraDiferencia")) as Record<string, unknown>
  expect(typeof m.explicarDiferencia, "falta explicarDiferencia").toBe("function")
  const r = (m.explicarDiferencia as Explicar)(esperado, obtenido)
  expect(r, "devolvió null con una diferencia real").toBeTypeOf("string")
  return r as string
}

function sinJerga(t: string) {
  expect(t).not.toMatch(/posici[oó]n/i)
  expect(t).not.toMatch(/U\+[0-9A-F]{4}/)
}

describe("HU-084 · la diferencia de salida se explica en palabras simples", () => {
  it("C01 · mayúscula y minúscula", async () => {
    const t = await explicar(
      "Ingresá tu nombre:\nHola Juan Cruz!",
      "Ingresá tu nombre:\nhola Juan Cruz!",
    )
    expect(t).toMatch(/pusiste/i)
    expect(t).toContain("«h»")
    expect(t).toContain("«H»")
    expect(t).toMatch(/min[uú]scula/i)
    expect(t).toMatch(/may[uú]scula/i)
    expect(t).toContain("Hola")
    sinJerga(t)
  })

  it("C02 · falta la tilde", async () => {
    const t = await explicar("Ingresá tu nombre:", "Ingresa tu nombre:")
    expect(t).toMatch(/falta la tilde/i)
    expect(t).toContain("«á»")
    expect(t).toContain("Ingresá")
    sinJerga(t)
  })

  it("C03 · sobra la tilde", async () => {
    const t = await explicar("El total es 5", "Él total es 5")
    expect(t).toMatch(/sobra la tilde/i)
    sinJerga(t)
  })

  it("C04 · falta o sobra un espacio", async () => {
    const falta = await explicar("Total: 5", "Total:5")
    expect(falta).toMatch(/falta un espacio/i)
    expect(falta).toContain("Total:")
    sinJerga(falta)
    const sobra = await explicar("Total:5", "Total: 5")
    expect(sobra).toMatch(/sobra un espacio/i)
    sinJerga(sobra)
  })

  it("C05 · la salida se queda corta", async () => {
    const t = await explicar("Hola\nChau", "Hola")
    expect(t).toMatch(/falta/i)
    expect(t).toContain("Chau")
    sinJerga(t)
  })

  it("C06 · la salida sigue de más", async () => {
    const t = await explicar("Hola", "Hola\nChau")
    expect(t).toMatch(/sobra|de m[aá]s/i)
    expect(t).toContain("Chau")
    sinJerga(t)
  })

  it("C07 · otra letra: la palabra esperada y la que salió", async () => {
    const t = await explicar("Hola Juan", "Hola Juna")
    expect(t).toContain("«Juan»")
    expect(t).toContain("«Juna»")
    sinJerga(t)
  })

  it("C08 · la fila Diferencia de CodeEditor usa explicarDiferencia", () => {
    const fuente = readFileSync(resolve(__dirname, "../../src/components/CodeEditor.tsx"), "utf-8")
    expect(fuente).toContain("explicarDiferencia(")
    expect(fuente).not.toContain("describirDiferencia(")
  })

  it("N02 · caracteres que se ven iguales: avisa y da los códigos", async () => {
    const t = await explicar("Temperatura: 20°C", "Temperatura: 20ºC")
    expect(t).toMatch(/se ven (iguales|parecid)/i)
    expect(t).toContain("U+00B0")
    expect(t).toContain("U+00BA")
  })

  it("N03 · lo que la comparación perdona no es diferencia", async () => {
    const m = (await import("../../src/lib/primeraDiferencia")) as Record<string, unknown>
    expect(typeof m.explicarDiferencia, "falta explicarDiferencia").toBe("function")
    expect((m.explicarDiferencia as Explicar)("Hola\n", "Hola   \n\n")).toBeNull()
  })
})
