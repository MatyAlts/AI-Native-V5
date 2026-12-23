/**
 * Doble del interprete de Python para los tests del editor.
 *
 * `CodeEditor` usa el interprete aislado (`lib/interpretePython.ts`, un recuadro
 * de origen opaco con Pyodide adentro). En jsdom no hay Pyodide ni
 * red: si no carga, los controles quedan deshabilitados para siempre. Este
 * doble reemplaza al interprete ANTES del render.
 *
 * El doble no ejecuta el bootstrap: solo responde a la llamada real.
 * `__tutor_run_tests` devuelve el JSON de resultados que se le configuro.
 * No ejecuta Python: lo que estos tests observan es el cableado del componente
 * (orden de los eventos, conteos que viajan al CTR), no la corrida.
 */

import type { InterpreteAislado } from "@platform/ui"
import { reemplazarInterpretePythonParaTests } from "../src/lib/interpretePython"

export interface ResultadoCasoFalso {
  id: string | null
  name: string | null
  type: "stdin_stdout" | "pytest_assert"
  passed: boolean
  expected: string | null
  actual: string
  /** Buffer de comparacion (sin el prompt de input()) — ver veredictoTests.ts. */
  comparacion: string
  stdin: string
  error: string | null
}

export interface PyodideFake {
  /** Resultados que devolvera la proxima llamada a `__tutor_run_tests`. */
  resultadosDeTests: ResultadoCasoFalso[]
  /** Restaura el interprete real. */
  desinstalar(): void
}

export function instalarPyodideFake(): PyodideFake {
  const control: PyodideFake = {
    resultadosDeTests: [],
    desinstalar() {
      reemplazarInterpretePythonParaTests(null)
    },
  }

  const doble: InterpreteAislado = {
    llamar: async (fn: string): Promise<string> => {
      if (fn === "__tutor_run_tests") return JSON.stringify(control.resultadosDeTests)
      return ""
    },
    destruir: () => {},
    estaListo: () => false,
  }
  reemplazarInterpretePythonParaTests(doble)

  return control
}
