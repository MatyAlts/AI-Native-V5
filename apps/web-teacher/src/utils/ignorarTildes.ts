/**
 * ignorar-tildes-en-tests · la casilla del formulario del ejercicio.
 *
 * El dato vive EN CADA CASO (`ignorar_tildes` del JSON de test_cases), no en el
 * ejercicio: asi viaja solo a la copia en TP, a las plantillas y al
 * execution-service (design.md, D1). El docente lo opera como UNA casilla por
 * ejercicio, que lee y escribe los casos de entrada y salida.
 *
 * Solo `stdin_stdout`: los casos con assert no comparan la salida, asi que la
 * opcion no les cambia nada y no se les escribe.
 */
import type { TestCaseEjercicio } from "../lib/api"

export type EstadoIgnorarTildes = "sin_casos" | "apagada" | "prendida" | "mezcla"

function deSalida(casos: readonly TestCaseEjercicio[]): TestCaseEjercicio[] {
  return casos.filter((c) => c.type === "stdin_stdout")
}

/** Estado de la casilla segun los casos de entrada y salida. Funcion PURA. */
export function estadoIgnorarTildes(casos: readonly TestCaseEjercicio[]): EstadoIgnorarTildes {
  const salida = deSalida(casos)
  if (salida.length === 0) return "sin_casos"
  const prendidos = salida.filter((c) => c.ignorar_tildes === true).length
  if (prendidos === 0) return "apagada"
  if (prendidos === salida.length) return "prendida"
  return "mezcla"
}

/** Cuantos casos de entrada y salida tienen la opcion, y de cuantos. */
export function conteoIgnorarTildes(casos: readonly TestCaseEjercicio[]): {
  prendidos: number
  total: number
} {
  const salida = deSalida(casos)
  return {
    prendidos: salida.filter((c) => c.ignorar_tildes === true).length,
    total: salida.length,
  }
}

/**
 * Escribe la opcion en todos los casos de entrada y salida. Funcion PURA: no
 * muta la entrada. Apagarla BORRA la clave en vez de dejar `false`: el JSON
 * queda como el de un ejercicio que nunca la tuvo (ausente = false).
 */
export function aplicarIgnorarTildes(
  casos: readonly TestCaseEjercicio[],
  valor: boolean,
): TestCaseEjercicio[] {
  return casos.map((c) => {
    if (c.type !== "stdin_stdout") return c
    if (valor) return { ...c, ignorar_tildes: true }
    const { ignorar_tildes: _quitada, ...resto } = c
    return resto
  })
}
