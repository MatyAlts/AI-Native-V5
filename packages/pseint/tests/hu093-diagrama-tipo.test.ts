/**
 * Aceptación HU-093, el diagrama respeta la palabra de tipo del alumno
 * (orquestador, antes de construir; el constructor no la modifica).
 *
 * Contexto: HU-086 hizo que la plataforma SUGIERA `Cadena` para texto. El
 * parser normaliza `CARACTER`, `CARACTERES`, `TEXTO` y `CADENA` al mismo tipo
 * interno ("caracter"), y el diagrama mapeaba ese tipo a «Cadena» con
 * `NOMBRE_TIPO`. Resultado, visto en producción el 04/12/2026: si el alumno
 * escribe `Definir nom Como Caracter`, el diagrama de flujo dibuja
 * «Definir nom Como Cadena». Ejecuta bien, pero el diagrama deja de mostrar lo
 * que escribió el alumno.
 *
 * Regla: el DIAGRAMA muestra lo que el alumno escribió; los AVISOS propios de
 * la plataforma siguen sugiriendo Cadena (HU-086 C05/C06 no se tocan).
 *
 * DISEÑO PEDIDO
 *  - La instrucción `definir` del parser (`Instr` con `k: "definir"`) conserva,
 *    además de `tipo` (que NO cambia: sigue siendo "caracter" para los cuatro
 *    sinónimos), la palabra de tipo tal como vino en el fuente.
 *  - `construirDiagramas` arma la etiqueta del nodo `Definir` con esa palabra,
 *    escrita con la primera letra en mayúscula y el resto en minúscula, igual
 *    que el diagrama ya normaliza `Definir` y `Como`:
 *      `Como caracter` → «Definir nom Como Caracter»
 *      `Como CADENA`   → «Definir nom Como Cadena»
 *      `Como Texto`    → «Definir nom Como Texto»
 *  - Vale con los dos perfiles (oficial y plataforma).
 *  - El intérprete y sus mensajes no cambian.
 *
 * C01  `Definir nom Como Caracter` → el nodo dice «Definir nom Como Caracter».
 * C02  `Definir nom Como Cadena` → el nodo dice «Definir nom Como Cadena».
 * C03  Varias variables (`Definir a, b Como Caracter`) y los otros sinónimos
 *      que acepta el parser (Texto, Caracteres) muestran su propia palabra.
 * C04  La palabra se respeta aunque venga en minúsculas o mayúsculas
 *      (`caracter` → «Caracter», `CADENA` → «Cadena»).
 * C05  Dos `Definir` en el mismo programa, uno con Caracter y otro con Cadena,
 *      muestran cada uno su palabra (no gana el último ni el primero).
 * C06  Los tipos no textuales no cambian: `Como Entero` → «… Como Entero».
 * N01  Los avisos de la plataforma (Definir sin tipo, variable sin definir)
 *      siguen enumerando Cadena y no Caracter (HU-086 C05/C06).
 * N02  La ejecución no cambia: `Como Caracter`, `Como Cadena` y `Como Texto`
 *      guardan y muestran texto igual. La paridad con PSeInt oficial la cubre
 *      la suite completa de `packages/pseint`.
 */
import { describe, expect, it } from "vitest"
import {
  PERFIL_OFICIAL,
  PERFIL_PLATAFORMA,
  construirDiagramas,
  ejecutarConEntrada,
} from "../src/index"

const PERFILES = [
  ["oficial", PERFIL_OFICIAL],
  ["plataforma", PERFIL_PLATAFORMA],
] as const

/** Etiquetas de los nodos `Definir` del primer diagrama, en orden. */
function definiciones(
  cuerpo: string,
  perfil: (typeof PERFILES)[number][1] = PERFIL_PLATAFORMA,
): string[] {
  const r = construirDiagramas(`Algoritmo prueba\n${cuerpo}\nFinAlgoritmo\n`, perfil)
  expect(r.ok, JSON.stringify(r)).toBe(true)
  if (!r.ok) throw new Error("sin diagrama")
  const nodos = r.diagramas[0]?.nodos ?? []
  const defs = nodos.filter((n) => n.etiqueta.startsWith("Definir")).map((n) => n.etiqueta)
  // Que nunca pase en vacío: cada test escribe al menos un Definir.
  expect(defs.length).toBeGreaterThan(0)
  return defs
}

describe("HU-093 · el diagrama muestra la palabra de tipo que escribió el alumno", () => {
  for (const [nombre, perfil] of PERFILES) {
    it(`C01 · Caracter se dibuja Caracter (perfil ${nombre})`, () => {
      const defs = definiciones('\tDefinir nom Como Caracter\n\tnom <- "Ana"', perfil)
      expect(defs).toEqual(["Definir nom Como Caracter"])
    })

    it(`C02 · Cadena se dibuja Cadena (perfil ${nombre})`, () => {
      const defs = definiciones('\tDefinir nom Como Cadena\n\tnom <- "Ana"', perfil)
      expect(defs).toEqual(["Definir nom Como Cadena"])
    })
  }

  it("C03 · varias variables con Caracter", () => {
    expect(definiciones("\tDefinir a, b Como Caracter")).toEqual(["Definir a, b Como Caracter"])
  })

  it("C03 · varias variables con Cadena", () => {
    expect(definiciones("\tDefinir a, b Como Cadena")).toEqual(["Definir a, b Como Cadena"])
  })

  it("C03 · los otros sinónimos de texto muestran su palabra", () => {
    expect(definiciones("\tDefinir t Como Texto")).toEqual(["Definir t Como Texto"])
    expect(definiciones("\tDefinir c Como Caracteres")).toEqual(["Definir c Como Caracteres"])
  })

  it("C04 · minúsculas y mayúsculas se normalizan sin cambiar la palabra", () => {
    expect(definiciones("\tDefinir nom Como caracter")).toEqual(["Definir nom Como Caracter"])
    expect(definiciones("\tDefinir nom Como CADENA")).toEqual(["Definir nom Como Cadena"])
    expect(definiciones("\tDefinir nom Como tExTo")).toEqual(["Definir nom Como Texto"])
  })

  it("C05 · cada Definir conserva su propia palabra", () => {
    expect(definiciones("\tDefinir a Como Caracter\n\tDefinir b Como Cadena")).toEqual([
      "Definir a Como Caracter",
      "Definir b Como Cadena",
    ])
    expect(definiciones("\tDefinir a Como Cadena\n\tDefinir b Como Caracter")).toEqual([
      "Definir a Como Cadena",
      "Definir b Como Caracter",
    ])
  })

  it("C06 · los tipos no textuales siguen igual", () => {
    expect(definiciones("\tDefinir n Como Entero\n\tDefinir r Como Real")).toEqual([
      "Definir n Como Entero",
      "Definir r Como Real",
    ])
  })
})

describe("HU-093 · lo que no tiene que cambiar", () => {
  const P = { perfil: PERFIL_PLATAFORMA }

  it("N01 · el aviso de Definir sin tipo sigue enumerando Cadena", async () => {
    const r = await ejecutarConEntrada("Algoritmo a\n\tDefinir n\nFinAlgoritmo\n", "", P)
    expect(r.estado).not.toBe("ok")
    const msg = r.error?.mensaje ?? ""
    expect(msg).toContain("Cadena")
    expect(msg).not.toContain("Caracter")
  })

  it("N01 · el aviso de variable sin definir sigue sugiriendo Cadena", async () => {
    const r = await ejecutarConEntrada('Algoritmo a\n\tnombre <- "Ana"\nFinAlgoritmo\n', "", P)
    expect(r.estado).not.toBe("ok")
    const msg = r.error?.mensaje ?? ""
    expect(msg).toMatch(/sin definir/)
    expect(msg).toContain("Cadena")
    expect(msg).not.toContain("Caracter")
  })

  it("N02 · Caracter, Cadena y Texto ejecutan igual", async () => {
    for (const tipo of ["Caracter", "Cadena", "Texto"]) {
      const r = await ejecutarConEntrada(
        `Algoritmo a\n\tDefinir n Como ${tipo}\n\tLeer n\n\tEscribir "Hola ", n\nFinAlgoritmo\n`,
        "Ana\n",
        P,
      )
      expect(r.estado, `${tipo}: ${r.error?.mensaje}`).toBe("ok")
      expect(r.salida.trim()).toBe("Hola Ana")
    }
  })
})
