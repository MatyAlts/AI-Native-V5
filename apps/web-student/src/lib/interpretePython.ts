/**
 * Interprete de Python del editor del alumno.
 *
 * Pyodide ya no corre en el hilo ni en el origen de la app: vive en un recuadro
 * de origen opaco (`@platform/ui`, `crearInterpreteAislado`), sin DOM, sin
 * storage ni cookies de la app. Lo que se ejecuta ahi es el codigo del alumno y
 * el codigo de test y de plantilla del ejercicio.
 *
 * Un interprete por pestana, de carga perezosa, que se recrea solo tras un
 * plazo vencido. La pagina nunca le pasa funciones ni referencias: solo
 * strings, y el veredicto se arma de este lado con el JSON que vuelve.
 */
import { type InterpreteAislado, crearInterpreteAislado } from "@platform/ui"
import { BOOTSTRAP_EDITOR_PYTHON } from "./pythonBootstrap"

export const PYODIDE_VERSION = "0.26.3"
export const PYODIDE_URL = `https://cdn.jsdelivr.net/pyodide/v${PYODIDE_VERSION}/full/`

/** Margen sobre el presupuesto de computo antes de cortar el recuadro. */
export const MARGEN_PLAZO_MS = 10_000

let compartido: InterpreteAislado | null = null
let reemplazo: InterpreteAislado | null = null

/** El interprete de la pestana (se crea al primer uso, sin cargar nada todavia). */
export function interpretePython(): InterpreteAislado {
  if (reemplazo) return reemplazo
  if (!compartido) {
    compartido = crearInterpreteAislado({
      bootstrap: BOOTSTRAP_EDITOR_PYTHON,
      pyodideUrl: PYODIDE_URL,
    })
  }
  return compartido
}

/**
 * Solo para tests: reemplaza el interprete por un doble. `null` restaura el
 * real y descarta (destruyendolo) el que hubiera quedado creado.
 */
export function reemplazarInterpretePythonParaTests(doble: InterpreteAislado | null): void {
  reemplazo = doble
  if (doble === null && compartido) {
    compartido.destruir()
    compartido = null
  }
}

/** Plazo duro de una llamada que puede consumir `pasadas` presupuestos de computo. */
export function plazoDuroMs(presupuestoSegundos: number, pasadas = 1): number {
  return presupuestoSegundos * 1000 * pasadas + MARGEN_PLAZO_MS
}
