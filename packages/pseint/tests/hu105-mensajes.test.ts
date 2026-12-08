/**
 * Aceptación HU-105 · Mensajes de PSeInt que dicen qué hacer (orquestador, antes
 * de construir; el constructor no la modifica).
 *
 * Piloto 08/12/2026: «El mensaje "Sobra algo al final de la instrucción" cuando
 * faltan comillas o se usa coma decimal despista», y el error de ejecución de la
 * coma «podría decir directamente que va punto». Reproducido con el perfil de la
 * plataforma: los cuatro casos de abajo daban «Sobra algo al final».
 *
 * Solo cambian los MENSAJES: qué programas son válidos no cambia, así que
 * `VERSION` no sube.
 *
 * C01  Un número con coma decimal en el código (`x = 120,50`, `Si x > 2,5`) dice
 *      que los decimales van con punto y muestra cómo queda (`120.50`).
 * C02  Ingresar `120,50` en un `Leer` de un Real dice que va con punto.
 * C03  `Escribir Hola mundo` dice que el texto va entre comillas.
 * C04  `Escribir "Total: " x` dice que las partes se separan con coma.
 * N01  Una coma que NO está entre dígitos (`Definir edad, precio Como Entero,
 *      Real`) no habla de decimales.
 * N02  Lo que de verdad sobra sigue diciendo «Sobra algo al final»
 *      (`Definir x Como Entero Real`, dos instrucciones en una línea).
 * N03  La comilla sin cerrar sigue con su mensaje propio.
 */
import { describe, expect, it } from "vitest"
import { PERFIL_PLATAFORMA, ejecutarConEntrada, verificarSintaxis } from "../src/index"

const prog = (...lineas: string[]) => ["Algoritmo a", ...lineas, "FinAlgoritmo"].join("\n")
const error = (fuente: string) => verificarSintaxis(fuente, PERFIL_PLATAFORMA)[0]?.mensaje ?? ""

describe("HU-105 · mensajes que dicen qué hacer", () => {
  it("C01: coma decimal en el código", () => {
    const m = error(prog(" Definir x Como Real", " x = 120,50"))
    expect(m).toMatch(/punto/i)
    expect(m).toContain("120.50")
    expect(m).not.toMatch(/Sobra algo/)
    const enSi = error(
      prog(" Definir x Como Real", " Leer x", " Si x > 2,5 Entonces", "  Escribir x", " FinSi"),
    )
    expect(enSi).toMatch(/punto/i)
    expect(enSi).toContain("2.5")
  })

  it("C02: coma decimal al ingresar un dato", async () => {
    const r = await ejecutarConEntrada(
      prog(" Definir x Como Real", " Leer x", " Escribir x"),
      "120,50",
      {
        perfil: PERFIL_PLATAFORMA,
      },
    )
    expect(r.estado).toBe("error_ejecucion")
    expect(r.error?.mensaje).toMatch(/punto/i)
    expect(r.error?.mensaje).toContain("120.50")
  })

  it("C03: texto sin comillas en un Escribir", () => {
    const m = error(prog(" Escribir Hola mundo"))
    expect(m).toMatch(/comillas/i)
    expect(m).not.toMatch(/Sobra algo/)
  })

  it("C04: partes de un Escribir sin coma entre ellas", () => {
    const m = error(prog(" Definir x Como Real", " x = 2", ' Escribir "Total: " x'))
    expect(m).toMatch(/coma/i)
    expect(m).not.toMatch(/Sobra algo/)
  })

  it("N01: una coma que no está entre dígitos no habla de decimales", () => {
    const m = error(prog(" Definir edad, precio Como Entero, Real"))
    expect(m).not.toMatch(/decimal|punto/i)
  })

  it("N02: lo que de verdad sobra sigue diciendo que sobra", () => {
    expect(error(prog(" Definir x Como Entero Real"))).toMatch(/Sobra algo al final/)
    expect(error(prog(" Definir x Como Entero", " x = 3 Escribir x"))).toMatch(
      /Sobra algo al final/,
    )
  })

  it("N03: la comilla sin cerrar conserva su mensaje", () => {
    expect(error(prog(' Escribir "Hola mundo'))).toMatch(/Falta cerrar las comillas/)
  })
})
