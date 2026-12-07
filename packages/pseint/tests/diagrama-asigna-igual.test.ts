/**
 * El diagrama dibuja la asignación con `=` en el perfil de la plataforma.
 *
 * Contexto: la cátedra del Pre enseña a asignar con `=` (el cuestionario del
 * Moodle solo acepta esa respuesta), y el perfil de la plataforma lo acepta
 * (`igualAsigna`, ADR-065). Pero el diagrama de flujo dibujaba siempre `<-`:
 * el alumno escribía `total = a + b` y veía «total <- a + b» (pedido de Neyén
 * y revisión de la comisión Test, 07/12/2026).
 *
 * Regla: con `igualAsigna` el símbolo que se dibuja es `=`, en los tres
 * lugares donde el diagrama escribe una asignación (la instrucción, la
 * cabecera del `Para` y la variable de retorno de una `Funcion`), escriba el
 * alumno `=` o `<-`. Con el perfil oficial sigue siendo `<-`.
 */
import { describe, expect, it } from "vitest"
import {
  PERFIL_OFICIAL,
  PERFIL_PLATAFORMA,
  construirDiagramas,
  ejecutar,
  verificarSintaxis,
} from "../src/index"

const FUENTE = `Funcion r <- doble(x)
	Definir r Como Entero
	r <- x * 2
FinFuncion
Algoritmo suma
	Definir a, total, i Como Entero
	a = 3
	total <- a + 1
	Para i = 1 Hasta 3 Hacer
		total = total + i
	FinPara
	Escribir doble(total)
FinAlgoritmo`

function etiquetas(perfil: typeof PERFIL_OFICIAL): string[] {
  const r = construirDiagramas(FUENTE, perfil)
  if (!r.ok) throw new Error(`no dibujó: línea ${r.error.linea}: ${r.error.mensaje}`)
  return r.diagramas.flatMap((d) => d.nodos.map((n) => n.etiqueta))
}

describe("símbolo de asignación en el diagrama", () => {
  it("con el perfil de la plataforma, toda asignación se dibuja con =", () => {
    const e = etiquetas(PERFIL_PLATAFORMA)
    expect(e).toContain("a = 3")
    expect(e).toContain("total = a + 1") // el alumno escribió <-
    expect(e).toContain("total = total + i")
    expect(e).toContain("i = 1 Hasta 3")
    expect(e).toContain("r = x * 2")
    expect(e).toContain("Funcion r = doble(x)")
    expect(e.some((t) => t.includes("<-"))).toBe(false)
  })

  it("con el perfil oficial se sigue dibujando <-", () => {
    // `a = 3` no es asignación en el oficial: se arma el fuente sin `=`.
    const r = construirDiagramas(FUENTE.replace(/ = /g, " <- "), PERFIL_OFICIAL)
    if (!r.ok) throw new Error(r.error.mensaje)
    const e = r.diagramas.flatMap((d) => d.nodos.map((n) => n.etiqueta))
    expect(e).toContain("a <- 3")
    expect(e).toContain("i <- 1 Hasta 3")
    expect(e).toContain("Funcion r <- doble(x)")
  })

  it("las comparaciones con = no cambian", () => {
    const r = construirDiagramas(
      `Algoritmo cmp
	Definir n Como Entero
	n = 5
	Si n = 5 Entonces
		Escribir "cinco"
	FinSi
FinAlgoritmo`,
      PERFIL_PLATAFORMA,
    )
    if (!r.ok) throw new Error(r.error.mensaje)
    const e = r.diagramas[0]!.nodos.map((n) => n.etiqueta)
    expect(e).toContain("n = 5")
    expect(e.filter((t) => t === "n = 5")).toHaveLength(2) // la asignación y la condición
  })
})

describe("los mensajes nombran el mismo símbolo que el diagrama", () => {
  it("Para sin asignación: con la plataforma pide =, con el oficial pide <-", () => {
    const fuente = `Algoritmo p
	Definir i Como Entero
	Para i Hasta 3 Hacer
		Escribir i
	FinPara
FinAlgoritmo`
    expect(verificarSintaxis(fuente, PERFIL_PLATAFORMA)[0]?.mensaje).toBe(
      "Falta = para darle el valor inicial a i.",
    )
    expect(verificarSintaxis(fuente, PERFIL_OFICIAL)[0]?.mensaje).toBe(
      "Falta <- para darle el valor inicial a i.",
    )
  })

  it("función predefinida usada como instrucción: el ejemplo usa =", async () => {
    const fuente = `Algoritmo f
	Definir x Como Real
	raiz(4)
FinAlgoritmo`
    const plataforma = await ejecutar(fuente, { perfil: PERFIL_PLATAFORMA })
    expect(plataforma.estado).toBe("error_ejecucion")
    expect(plataforma.error?.mensaje).toContain("por ejemplo  x = raiz(...)")
    const oficial = await ejecutar(fuente, { perfil: PERFIL_OFICIAL })
    expect(oficial.error?.mensaje).toContain("por ejemplo  x <- raiz(...)")
  })
})
