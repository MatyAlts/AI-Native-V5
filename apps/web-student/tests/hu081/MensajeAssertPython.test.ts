/**
 * Aceptación HU-081 (orquestador, antes de construir; el constructor no la
 * modifica).
 *
 * Corrida 07: cuando una prueba de Python (tipo `pytest_assert`, por ejemplo
 * `assert mayor_de_tres(5, 2, 9) == 9`) falla, el alumno solo lee «La
 * comprobacion no se cumplio», porque el `assert` no trae mensaje. No sabe qué
 * se esperaba ni qué devolvió su código.
 *
 * DISEÑO PEDIDO (el contrato que fijan estas pruebas)
 * ---------------------------------------------------
 * Módulo nuevo `apps/web-student/src/lib/mensajeAssertPython.ts`, que exporta:
 *
 *   - `EXPLICAR_ASSERT_PYTHON: string` — Python estándar que define
 *       `__tutor_explicar_assert(codigo_prueba: str, ns: dict) -> str | None`
 *     Recorre los `assert` de `codigo_prueba` EN ORDEN, los evalúa en `ns` (el
 *     namespace donde ya corrió el código del alumno) y para el PRIMERO que no
 *     se cumple devuelve una explicación en castellano:
 *       · `assert A == B`: nombra la expresión `A` tal como está escrita, el
 *         valor esperado (`repr(B)`) y lo que dio (`repr(A)`).
 *       · `assert X` sin comparación: nombra `X` y lo que dio.
 *     Devuelve `None` si no puede explicarlo (no hay asserts, el código de
 *     prueba no parsea, evaluar lanza una excepción, o todos se cumplen).
 *     Lo que el código del alumno imprima al re-evaluar NO sale por stdout.
 *
 *   El harness de Probar en `CodeEditor.tsx` lo carga en Pyodide y lo usa en
 *   la rama `AssertionError` cuando el assert no trae mensaje propio: el error
 *   pasa a ser «La comprobacion no se cumplio: <explicación>». Si el assert
 *   trae mensaje, se muestra ese, como hoy.
 *
 * Se prueba DE VERDAD con python3 local (Pyodide 0.26 = Python 3.12), como el
 * trazador de HU-056 (`tests/_python3.ts`).
 *
 * C01  `assert mayor_de_tres(5, 2, 9) == 9` con una función que da 5: la
 *      explicación nombra `mayor_de_tres(5, 2, 9)`, el 9 esperado y el 5.
 * C02  Con varios asserts explica el PRIMERO que falla.
 * C03  `assert es_par(3)` (sin comparación): nombra la expresión y False.
 * C04  Valores string se muestran con comillas (repr): se ve la diferencia
 *      entre "850" y 850.
 * C05  El harness de CodeEditor carga y usa el explicador.
 * N01  Re-evaluar no imprime nada por stdout.
 * N02  Si evaluar lanza una excepción, o el código no parsea, devuelve None.
 * N03  Si todos los asserts se cumplen, devuelve None.
 */
import { readFileSync } from "node:fs"
import { resolve } from "node:path"
import { describe, expect, it } from "vitest"
import { correrConPython3 } from "../_python3"

async function explicador(): Promise<string> {
  const ruta = "../../src/lib/mensajeAssertPython"
  const m = (await import(/* @vite-ignore */ ruta).catch((e: unknown) => ({
    __falta: String(e),
  }))) as Record<string, unknown>
  expect(m.__falta, "falta src/lib/mensajeAssertPython.ts").toBeUndefined()
  expect(typeof m.EXPLICAR_ASSERT_PYTHON, "EXPLICAR_ASSERT_PYTHON tiene que ser un string").toBe(
    "string",
  )
  return m.EXPLICAR_ASSERT_PYTHON as string
}

/** Corre el código del alumno en un ns y le pide la explicación de la prueba. */
async function explicar(codigoAlumno: string, codigoPrueba: string) {
  const script = await explicador()
  const r = correrConPython3(
    script,
    { __t_alumno: codigoAlumno, __t_prueba: codigoPrueba },
    [
      "__t_ns = {'__name__': '__main__'}",
      "exec(compile(__t_alumno, '<editor>', 'exec'), __t_ns)",
      "import sys as __t_sys, io as __t_io",
      "__t_sys.stdout = __t_io.StringIO()",
      "__t_res = __tutor_explicar_assert(__t_prueba, __t_ns)",
      "__t_impreso = __t_sys.stdout.getvalue()",
      "__t_sys.stdout = __t_sys.__stdout__",
      "{'explicacion': __t_res, 'impreso': __t_impreso}",
    ].join("\n"),
  )
  return r.valor as { explicacion: string | null; impreso: string }
}

const MAYOR_MAL = `
def mayor_de_tres(a, b, c):
    if a > b:
        return a
    elif b > c:
        return b
    else:
        return c
`

describe("HU-081 · la prueba fallida de Python dice qué se esperaba y qué dio", () => {
  it("C01 · nombra la llamada, el esperado y lo obtenido", async () => {
    const { explicacion } = await explicar(MAYOR_MAL, "assert mayor_de_tres(5, 2, 9) == 9")
    expect(explicacion).toBeTypeOf("string")
    const e = explicacion as string
    expect(e).toContain("mayor_de_tres(5, 2, 9)")
    expect(e).toMatch(/esperaba/i)
    expect(e).toMatch(/\b9\b/)
    expect(e).toMatch(/\b5\b/)
  })

  it("C02 · con varios asserts explica el primero que falla", async () => {
    const { explicacion } = await explicar(
      MAYOR_MAL,
      [
        "assert mayor_de_tres(3, 9, 4) == 9",
        "assert mayor_de_tres(5, 2, 9) == 9",
        "assert mayor_de_tres(1, 1, 7) == 7",
      ].join("\n"),
    )
    expect(explicacion).toContain("mayor_de_tres(5, 2, 9)")
    expect(explicacion).not.toContain("mayor_de_tres(3, 9, 4)")
  })

  it("C03 · assert sin comparación nombra la expresión y False", async () => {
    const { explicacion } = await explicar(
      "def es_par(n):\n    return n % 2 == 1\n",
      "assert es_par(4)",
    )
    expect(explicacion).toContain("es_par(4)")
    expect(explicacion).toContain("False")
  })

  it("C04 · los strings se ven con comillas", async () => {
    const { explicacion } = await explicar(
      "def precio(p):\n    return str(p)\n",
      "assert precio(850) == 850",
    )
    expect(explicacion).toContain("'850'")
    expect(explicacion).toMatch(/\b850\b/)
  })

  it("C05 · el harness de Probar carga y usa el explicador", () => {
    const fuente = readFileSync(
      resolve(__dirname, "../../src/components/CodeEditor.tsx"),
      "utf-8",
    )
    expect(fuente).toContain("EXPLICAR_ASSERT_PYTHON")
    expect(fuente).toContain("__tutor_explicar_assert")
  })

  it("N01 · re-evaluar no imprime por stdout", async () => {
    const { explicacion, impreso } = await explicar(
      "def doble(n):\n    print('calculando...')\n    return n * 3\n",
      "assert doble(2) == 4",
    )
    expect(explicacion).toContain("doble(2)")
    expect(impreso).toBe("")
  })

  it("N02 · si evaluar lanza o no parsea, devuelve None", async () => {
    const lanza = await explicar("def f(x):\n    return 1 / 0\n", "assert f(1) == 2")
    expect(lanza.explicacion).toBeNull()
    const noParsea = await explicar("def f(x):\n    return x\n", "assert f(1 == ")
    expect(noParsea.explicacion).toBeNull()
  })

  it("N03 · si todo se cumple devuelve None", async () => {
    const { explicacion } = await explicar(MAYOR_MAL, "assert mayor_de_tres(3, 9, 4) == 9")
    expect(explicacion).toBeNull()
  })
})
