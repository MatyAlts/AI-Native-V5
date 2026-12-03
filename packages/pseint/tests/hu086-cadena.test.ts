/**
 * Aceptación HU-086, intérprete y diagrama (orquestador, antes de construir;
 * el constructor no la modifica). El resto de la historia está en
 * `apps/web-student/tests/hu086/`, `apps/web-teacher/tests/hu086/` y
 * `apps/tutor-service/tests/unit/test_hu086_guia_cadena.py`.
 *
 * Reunión docente del 03/12/2026 (pedido de Neyén): en PSeInt, para texto, la
 * cátedra enseña `Cadena`, no `Caracter`. PSeInt acepta las dos palabras y el
 * intérprete de la plataforma también: NO cambia qué programas andan, cambia
 * lo que la plataforma SUGIERE y MUESTRA.
 *
 * Lo que fija este archivo:
 *  - Los avisos propios de la plataforma que enumeran los tipos (falta el tipo
 *    en `Definir`, variable usada sin definir) dicen `Cadena`, no `Caracter`.
 *  - El diagrama de flujo muestra `Cadena` para una variable de texto.
 *  - `Como Caracter` y `Como Cadena` siguen andando igual (N01).
 *  - La paridad con PSeInt oficial no se toca (la cubren sus propios tests).
 *
 * C05  «Falta Como y el tipo de dato…» enumera Cadena, no Caracter.
 * C06  «La variable x se usa sin definir…» sugiere Cadena, no Caracter.
 * C07  El diagrama muestra «Cadena» para `Definir n Como Cadena`.
 * N01  `Como Caracter` y `Como Cadena` siguen guardando y mostrando texto.
 */
import { describe, expect, it } from "vitest"
import { PERFIL_PLATAFORMA, construirDiagramas, ejecutarConEntrada } from "../src/index"

const P = { perfil: PERFIL_PLATAFORMA }

describe("HU-086 · la plataforma dice Cadena para el texto", () => {
  it("C05 · el aviso de Definir sin tipo enumera Cadena", async () => {
    const r = await ejecutarConEntrada("Algoritmo a\n\tDefinir n\nFinAlgoritmo\n", "", P)
    expect(r.estado).not.toBe("ok")
    const msg = r.error?.mensaje ?? ""
    expect(msg).toContain("Cadena")
    expect(msg).not.toContain("Caracter")
  })

  it("C06 · el aviso de variable sin definir sugiere Cadena", async () => {
    const r = await ejecutarConEntrada('Algoritmo a\n\tnombre <- "Ana"\nFinAlgoritmo\n', "", P)
    expect(r.estado).not.toBe("ok")
    const msg = r.error?.mensaje ?? ""
    expect(msg).toMatch(/sin definir/)
    expect(msg).toContain("Cadena")
    expect(msg).not.toContain("Caracter")
  })

  it("C07 · el diagrama muestra Cadena", () => {
    const r = construirDiagramas(
      'Algoritmo a\n\tDefinir n Como Cadena\n\tn <- "Ana"\n\tEscribir n\nFinAlgoritmo\n',
      PERFIL_PLATAFORMA,
    )
    expect(r.ok).toBe(true)
    const etiquetas = JSON.stringify(r)
    expect(etiquetas).toContain("Cadena")
    expect(etiquetas).not.toContain("Caracter")
  })

  it("N01 · Caracter y Cadena siguen andando igual", async () => {
    for (const tipo of ["Caracter", "Cadena"]) {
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
