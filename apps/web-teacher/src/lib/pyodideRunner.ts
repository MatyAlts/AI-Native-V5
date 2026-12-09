/**
 * Harness Pyodide para "Probar ejercicio" (F1, lado DOCENTE).
 *
 * Corre el codigo solucion (o un codigo de prueba) del docente contra los
 * test_cases de un ejercicio, dentro del navegador via WebAssembly. Es una
 * verificacion de autoria: el docente confirma que el ejercicio funciona ANTES
 * de asignarlo. NO emite eventos CTR — eso es exclusivo del alumno dentro de un
 * episodio (write-only al CTR desde tutor-service, ADR-010).
 *
 * Reusa el patron del `web-student/CodeEditor.tsx` (mismo CDN, misma version de
 * Pyodide, mismo watchdog por sys.settrace). NO importa de web-student: replica
 * lo minimo aca para no acoplar los frontends. La diferencia con el editor del
 * alumno es que aca corremos N test_cases en namespaces frescos y comparamos el
 * resultado contra el `expected` — el alumno solo corre su propio codigo suelto.
 *
 * La UNICA excepcion a ese "replica lo minimo" es la comparacion de la salida,
 * que se importa de `@platform/contracts/comparacion-salida`. Ahi el
 * desacoplamiento costaba caro: este archivo tenia su propia `normalize()` con
 * el `\s` de JavaScript, que el corrector canonico prohibe con nombre y
 * apellido. Recortaba 24 code points contra los 28 del alumno y del servidor, y
 * no unificaba el `\r` suelto. El camino que abria: el docente pega el
 * `expected_output` desde un archivo con BOM (`U+FEFF`, que `\s` recorta y
 * `str.isspace()` de Python no) → "Probar" da VERDE → asigna el ejercicio → la
 * cohorte entera recibe WRONG_ANSWER con codigo correcto, en silencio, y eso
 * mueve el `test_count_passed/failed` que alimenta la clasificacion N1–N4.
 * Un corrector de docente que no es el corrector del alumno no valida nada.
 *
 * Semantica de los dos tipos de test_case (contrato TestCaseSchema, ADR-034):
 *  - "pytest_assert": `code` son lineas de assert que referencian las
 *    clases/funciones definidas por la solucion (mismo archivo). Se ejecuta
 *    exec(solucion) y despues exec(asserts) en el MISMO namespace. Pasa si no
 *    salta ninguna excepcion. `expected` es null.
 *  - "stdin_stdout": `code` es la entrada (stdin, una linea por renglon) que se
 *    inyecta al programa; `expected` es la salida exacta esperada. Se ejecuta la
 *    solucion capturando stdout y se compara normalizado contra `expected`.
 *
 * Limitacion heredada del harness del alumno: el watchdog corta bucles a nivel
 * Python (sys.settrace por opcode), pero una unica llamada C larga no es
 * interrumpible. Aceptable para un preview del docente.
 */

import { salidaCoincide } from "@platform/contracts/comparacion-salida"

const PYODIDE_VERSION = "0.26.3"
const PYODIDE_URL = `https://cdn.jsdelivr.net/pyodide/v${PYODIDE_VERSION}/full/`
// Presupuesto de computo por test_case (no de tiempo real: no hay input humano
// aca). Protege el tab del docente contra un bucle infinito en la solucion.
const CASE_TIMEOUT_SECONDS = 5

type PyodideAPI = {
  runPythonAsync(code: string): Promise<unknown>
  globals: { set(name: string, value: unknown): void }
}

type PyodideLoader = (options?: { indexURL?: string }) => Promise<PyodideAPI>

declare global {
  interface Window {
    loadPyodide?: PyodideLoader
  }
}

// Import del tipo del contrato de la vista (no hay dependencia de runtime con
// lib/api.ts — solo el shape del test_case).
export interface TestCaseLike {
  id: string
  name: string
  type: "stdin_stdout" | "pytest_assert" | "junit_assert"
  code: string
  expected: string | null
  is_public: boolean
  weight: number
  /** Comparar la salida sin tildes y con la ñ como n (ignorar-tildes-en-tests). Ausente = false. */
  ignorar_tildes?: boolean
}

/**
 * `skipped`: el caso no se corrio porque este runner es de Python y el tipo del
 * caso pertenece a otro lenguaje. Es un estado explicito y no un `fail`: un
 * caso que no se ejecuto no reprobo. Sin este estado, un `junit_assert` caia en
 * la rama de `stdin_stdout` y se comparaba su codigo de asserts contra el stdout
 * del programa, produciendo verdes y rojos que no significaban nada.
 */
export type TestCaseStatus = "pass" | "fail" | "error" | "skipped"

export interface TestCaseRunResult {
  id: string
  name: string
  type: "stdin_stdout" | "pytest_assert" | "junit_assert"
  status: TestCaseStatus
  /** entrada del caso: stdin (stdin_stdout) o los asserts (pytest_assert). */
  input: string
  /** salida esperada (solo stdin_stdout). */
  expected: string | null
  /** lo que efectivamente imprimio el programa (stdout capturado), prompts de
      `input()` incluidos. Es lo que se veria en una terminal. */
  got: string
  /** lo que SE COMPARO contra `expected`: el stdout sin los prompts de
      `input()`.

      Difiere de `got` justo cuando el ejercicio usa `input()` con mensaje, y
      esa diferencia es la que confundia al docente igual que al alumno: el
      panel exhibia `got` mientras el veredicto se decidia contra esto. Para
      Java los dos son iguales — ahi el prompt es un `print` comun y no hay
      nada que separar. */
  comparacion: string
  /** mensaje de error/excepcion (ultima linea) si status === "error". */
  error: string | null
  weight: number
}

// Harness Python: define la funcion que corre UN caso y devuelve un JSON con
// {stdout, error}. Se ejecuta una sola vez al cargar el runtime.
const HARNESS_PY = `
import io as _pr_io
import sys as _pr_sys
import time as _pr_time
import json as _pr_json
import builtins as _pr_builtins
import traceback as _pr_tb

_PR_TIMEOUT = ${CASE_TIMEOUT_SECONDS}.0


class _PrTimeout(BaseException):
    pass


_pr_deadline = {"t": None}


def _pr_trace(frame, event, arg):
    # Tracing por opcode: dispara en cada bytecode para cortar tambien loops
    # apretados de una sola linea (ej. while True: pass).
    frame.f_trace_opcodes = True
    d = _pr_deadline["t"]
    if d is not None and _pr_time.monotonic() > d:
        raise _PrTimeout()
    return _pr_trace


def _pr_last_line(exc):
    parts = _pr_tb.format_exception_only(type(exc), exc)
    return parts[-1].strip() if parts else repr(exc)


def __probar_run_case(solution_code, test_code, stdin_text, mode):
    # Namespace fresco por caso (aislamiento entre tests). __name__ == __main__
    # para que el bloque if __name__ == "__main__": de la solucion corra.
    ns = {"__name__": "__main__"}
    # DOS BUFFERS, NO CENTINELAS (comparacion-ignora-el-prompt-del-input).
    # Mismo contrato que el shim del alumno (web-student/CodeEditor.tsx):
    # out es PANTALLA (prompts + prints, lo que ve el docente en "Obtenido").
    # out_comparacion es lo unico que compara evaluateCase contra expected.
    # _fake_input escribe el prompt SOLO en out.
    out = _pr_io.StringIO()
    out_comparacion = _pr_io.StringIO()
    lines = stdin_text.split("\\n") if stdin_text else []
    pos = {"i": 0}

    class _PrDualOut:
        def write(_self, s):
            out.write(s)
            out_comparacion.write(s)
            return len(s)

        def flush(_self):
            pass

    def _fake_input(prompt=""):
        # CPython escribe el prompt a stdout (es salida del programa); el valor
        # tipeado NO va a stdout (seria echo de terminal). Replicamos eso — y
        # SOLO a out (pantalla): el prompt no entra al buffer de comparacion.
        if prompt:
            out.write(str(prompt))
        if pos["i"] < len(lines):
            v = lines[pos["i"]]
            pos["i"] += 1
            return v
        raise EOFError(
            "El programa pidio mas entradas de las que provee el test (stdin agotado)"
        )

    real_stdout = _pr_sys.stdout
    real_input = _pr_builtins.input
    _pr_sys.stdout = _PrDualOut()
    _pr_builtins.input = _fake_input
    _pr_deadline["t"] = _pr_time.monotonic() + _PR_TIMEOUT
    _pr_sys.settrace(_pr_trace)
    exc_msg = None
    try:
        exec(compile(solution_code, "<solucion>", "exec"), ns)
        if mode == "pytest_assert" and test_code.strip():
            exec(compile(test_code, "<test>", "exec"), ns)
    except _PrTimeout:
        exc_msg = (
            "TimeoutError: la ejecucion supero los %d segundos y fue interrumpida "
            "(posible bucle infinito)" % int(_PR_TIMEOUT)
        )
    except AssertionError as e:
        msg = str(e)
        exc_msg = "AssertionError: " + msg if msg else "AssertionError (un assert del test fallo)"
    except BaseException as e:  # noqa: BLE001 — el docente necesita ver cualquier error
        exc_msg = _pr_last_line(e)
    finally:
        _pr_sys.settrace(None)
        _pr_deadline["t"] = None
        _pr_sys.stdout = real_stdout
        _pr_builtins.input = real_input
    return _pr_json.dumps(
        {"stdout": out.getvalue(), "comparacion": out_comparacion.getvalue(), "error": exc_msg}
    )
`

let runtimePromise: Promise<PyodideAPI> | null = null
let runtimeReady = false

/** True si Pyodide ya termino de cargar (para no mostrar "cargando" de mas). */
export function isPyodideRuntimeReady(): boolean {
  return runtimeReady
}

/**
 * Carga Pyodide desde el CDN una sola vez (singleton). Reintenta si fallo la
 * carga previa (deja runtimePromise en null en el catch).
 */
export function loadPyodideRuntime(): Promise<PyodideAPI> {
  if (runtimePromise) return runtimePromise
  runtimePromise = (async () => {
    if (!window.loadPyodide) {
      await new Promise<void>((resolve, reject) => {
        const script = document.createElement("script")
        script.src = `${PYODIDE_URL}pyodide.js`
        script.onload = () => resolve()
        script.onerror = () => reject(new Error("No se pudo cargar Pyodide desde el CDN"))
        document.head.appendChild(script)
      })
    }
    if (!window.loadPyodide) {
      throw new Error("Pyodide no quedo disponible tras cargar el script del CDN")
    }
    const py = await window.loadPyodide({ indexURL: PYODIDE_URL })
    await py.runPythonAsync(HARNESS_PY)
    runtimeReady = true
    return py
  })()
  runtimePromise.catch(() => {
    // Permitir un reintento en la proxima llamada.
    runtimePromise = null
    runtimeReady = false
  })
  return runtimePromise
}

/**
 * Traduce la corrida cruda de UN caso al veredicto que ve el docente.
 *
 * Exportada para poder correrla contra la tabla compartida
 * `tests/fixtures/paridad-salida.json` sin cargar Pyodide. Testear
 * `salidaCoincide` sola no alcanzaria: lo que hay que demostrar es que ESTE
 * camino —el que decide el verde del docente— pasa por el corrector canonico.
 */
export function evaluateCase(
  tc: TestCaseLike,
  parsed: { stdout: string; comparacion: string; error: string | null },
): TestCaseRunResult {
  const base = {
    id: tc.id,
    name: tc.name,
    type: tc.type,
    input: tc.code,
    expected: tc.expected,
    weight: tc.weight,
  }
  if (parsed.error) {
    return {
      ...base,
      status: "error",
      got: parsed.stdout,
      comparacion: parsed.comparacion,
      error: parsed.error,
    }
  }
  if (tc.type === "pytest_assert") {
    // Sin excepcion => todos los asserts pasaron.
    return {
      ...base,
      status: "pass",
      got: parsed.stdout,
      comparacion: parsed.comparacion,
      error: null,
    }
  }
  // stdin_stdout: comparar el buffer de COMPARACION (sin el prompt de
  // input(), comparacion-ignora-el-prompt-del-input) normalizado contra
  // expected, con el MISMO corrector que usan el alumno y el servidor (ver el
  // comentario del import). `got` sigue siendo `parsed.stdout` (pantalla
  // completa, con el prompt) — es lo que el docente ve en "Obtenido".
  const pass = salidaCoincide(parsed.comparacion, tc.expected, {
    ignorarTildes: tc.ignorar_tildes === true,
  })
  return {
    ...base,
    status: pass ? "pass" : "fail",
    got: parsed.stdout,
    comparacion: parsed.comparacion,
    error: null,
  }
}

/**
 * Corre `solutionCode` contra cada test_case (secuencial, namespace fresco por
 * caso) y devuelve el resultado por caso. Carga Pyodide en la primera llamada.
 */
export async function runTestCases(
  solutionCode: string,
  testCases: TestCaseLike[],
): Promise<TestCaseRunResult[]> {
  const py = await loadPyodideRuntime()
  const results: TestCaseRunResult[] = []
  for (const tc of testCases) {
    // Este runner es Pyodide. Un caso de otro lenguaje NO se ejecuta ni se
    // aproxima: se declara no ejecutado. Correrlo por la rama de stdin_stdout
    // daria un veredicto que el docente leeria como valido.
    if (tc.type === "junit_assert") {
      results.push({
        id: tc.id,
        name: tc.name,
        type: tc.type,
        status: "skipped",
        input: tc.code,
        expected: tc.expected,
        got: "",
        comparacion: "",
        error: "No hay entorno de ejecucion de Java todavia: este caso no se corrio.",
        weight: tc.weight,
      })
      continue
    }
    py.globals.set("__pr_solution", solutionCode)
    py.globals.set("__pr_test", tc.type === "pytest_assert" ? tc.code : "")
    py.globals.set("__pr_stdin", tc.type === "stdin_stdout" ? tc.code : "")
    py.globals.set("__pr_mode", tc.type)
    const raw = await py.runPythonAsync(
      "__probar_run_case(__pr_solution, __pr_test, __pr_stdin, __pr_mode)",
    )
    let parsed: { stdout: string; comparacion: string; error: string | null }
    try {
      parsed = JSON.parse(String(raw)) as {
        stdout: string
        comparacion: string
        error: string | null
      }
    } catch {
      parsed = { stdout: "", comparacion: "", error: "No se pudo leer el resultado del runtime" }
    }
    results.push(evaluateCase(tc, parsed))
  }
  return results
}
