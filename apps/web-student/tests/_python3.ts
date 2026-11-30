/**
 * HU-056: corre Python de verdad (python3 local) para probar el trazador del
 * Paso a paso de Python, que es Python estándar (`sys.settrace`) y corre
 * igual en Pyodide (Python 3.12) que en un python3 3.12 local.
 *
 * Imita lo justo de `pyodide.runPythonAsync`: ejecuta un preludio (el
 * bootstrap que el componente le carga a Pyodide), define los globals que el
 * componente pasó con `globals.set(...)` y devuelve el valor de la ÚLTIMA
 * expresión del código, como hace Pyodide.
 *
 * Si no hay python3 en la máquina, falla con un mensaje claro: no se saltea.
 */
import { spawnSync } from "node:child_process"

const DRIVER = `
import ast, json, sys
datos = json.loads(sys.stdin.read())
ns = {"__name__": "__main__"}
exec(compile(datos["preludio"], "<exec>", "exec"), ns)
ns.update(datos["globales"])
arbol = ast.parse(datos["codigo"], mode="exec")
ultimo = None
if arbol.body and isinstance(arbol.body[-1], ast.Expr):
    expr = ast.Expression(arbol.body.pop().value)
    exec(compile(arbol, "<exec>", "exec"), ns)
    ultimo = eval(compile(expr, "<exec>", "eval"), ns)
else:
    exec(compile(arbol, "<exec>", "exec"), ns)
sys.__stdout__.write("\\n@@RESULTADO@@" + json.dumps(ultimo))
sys.__stdout__.flush()
`

export interface CorridaPython3 {
  /** Valor de la última expresión (pasado por JSON). */
  valor: unknown
  /** Lo que llegó al stdout REAL del proceso antes del resultado. */
  stdoutCrudo: string
}

export function correrConPython3(
  preludio: string,
  globales: Record<string, unknown>,
  codigo: string,
): CorridaPython3 {
  const r = spawnSync("python3", ["-I", "-c", DRIVER], {
    input: JSON.stringify({ preludio, globales, codigo }),
    encoding: "utf-8",
    timeout: 30_000,
  })
  if (r.error) throw new Error(`no se pudo correr python3: ${String(r.error)}`)
  const out = r.stdout ?? ""
  const i = out.lastIndexOf("@@RESULTADO@@")
  if (i < 0) {
    throw new Error(`python3 no devolvió resultado (código ${r.status}):\n${r.stderr}\n${out}`)
  }
  return {
    valor: JSON.parse(out.slice(i + "@@RESULTADO@@".length)),
    stdoutCrudo: out.slice(0, i).replace(/\n$/, ""),
  }
}
