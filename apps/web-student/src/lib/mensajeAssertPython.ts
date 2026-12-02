/**
 * HU-081: cuando una prueba `pytest_assert` falla sin mensaje propio, el
 * alumno ve qué se esperaba y qué dio su código, en vez de solo «La
 * comprobacion no se cumplio».
 *
 * `EXPLICAR_ASSERT_PYTHON` es Python estándar que el harness de Probar
 * (`CodeEditor.tsx`) carga en Pyodide. Define
 *
 *   `__tutor_explicar_assert(codigo_prueba, ns) -> str | None`
 *
 * que recorre las sentencias de `codigo_prueba` en orden sobre una copia de
 * `ns` (el namespace donde ya corrió el código del alumno): ejecuta las que no
 * son `assert` y evalúa los `assert`. Para el PRIMERO que no se cumple
 * devuelve la explicación:
 *
 *   - `assert A == B`: «se esperaba que A diera repr(B) y dio repr(A)».
 *   - `assert X`: «X dio repr(X) (se esperaba un valor verdadero)».
 *   - otra comparación: nombra la condición y lo que dio el lado izquierdo.
 *
 * Usa `repr` para que "850" y 850 se distingan. Devuelve `None` si el código
 * no parsea, si evaluar lanza una excepción o si todos los asserts se cumplen.
 * Lo que imprima el código del alumno al re-evaluar va a un buffer que se
 * descarta: no sale por stdout.
 *
 * Re-evaluar vuelve a llamar a las funciones del alumno: el harness la corre
 * protegida por su watchdog y, si se corta o lanza, se queda con el texto de
 * siempre.
 */
export const EXPLICAR_ASSERT_PYTHON = String.raw`
def __tutor_explicar_assert(codigo_prueba, ns):
    import ast as _x_ast
    import contextlib as _x_contextlib
    import io as _x_io

    try:
        arbol = _x_ast.parse(codigo_prueba, mode="exec")
    except Exception:
        return None

    entorno = dict(ns)

    def _texto(nodo):
        segmento = _x_ast.get_source_segment(codigo_prueba, nodo)
        return segmento if segmento is not None else _x_ast.unparse(nodo)

    def _eval(nodo):
        return eval(compile(_x_ast.Expression(nodo), "<test>", "eval"), entorno)

    def _es_literal(nodo):
        try:
            _x_ast.literal_eval(nodo)
            return True
        except Exception:
            return False

    def _explicar(test):
        if (
            isinstance(test, _x_ast.Compare)
            and len(test.ops) == 1
            and isinstance(test.ops[0], _x_ast.Eq)
        ):
            calculado, esperado = test.left, test.comparators[0]
            # Si lo escribieron al reves (assert 9 == f(x)), el literal es el esperado.
            if _es_literal(calculado) and not _es_literal(esperado):
                calculado, esperado = esperado, calculado
            dio = _eval(calculado)
            quiere = _eval(esperado)
            if dio == quiere:
                return None
            return (
                "se esperaba que " + _texto(calculado) + " diera " + repr(quiere)
                + " y dio " + repr(dio)
            )
        if isinstance(test, _x_ast.Compare):
            if _eval(test):
                return None
            return (
                "se esperaba que se cumpliera " + _texto(test) + ", pero "
                + _texto(test.left) + " dio " + repr(_eval(test.left))
            )
        valor = _eval(test)
        if valor:
            return None
        return _texto(test) + " dio " + repr(valor) + " (se esperaba un valor verdadero)"

    try:
        with _x_contextlib.redirect_stdout(_x_io.StringIO()):
            for sentencia in arbol.body:
                if isinstance(sentencia, _x_ast.Assert):
                    explicacion = _explicar(sentencia.test)
                    if explicacion is not None:
                        return explicacion
                else:
                    modulo = _x_ast.Module(body=[sentencia], type_ignores=[])
                    exec(compile(modulo, "<test>", "exec"), entorno)
    except Exception:
        return None
    return None
`
