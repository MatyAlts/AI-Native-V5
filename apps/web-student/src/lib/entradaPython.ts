/**
 * HU-083: `input()` de Python sin `window.prompt`.
 *
 * `window.prompt` es un cuadro nativo que congela la pestaña (Corrida 07). PSeInt
 * pide el dato en un campo de la consola (HU-042) porque su intérprete es
 * asíncrono; Pyodide corre `input()` de forma síncrona y no puede esperar.
 *
 * Por eso «Ejecutar» de Python vuelve a correr con los datos: el programa
 * corre ENTERO con una lista de datos ya escritos. Si pide uno más de los que
 * hay, la corrida se corta y avisa qué pidió (`pide_dato`); el editor muestra
 * un campo en la consola y, con el dato, vuelve a correr desde el principio
 * con un dato más. `random` arranca con la misma semilla en cada pasada, así
 * que la repetición muestra lo mismo.
 *
 * `ENTRADA_PYTHON` es Python estándar que el editor carga en Pyodide. Define
 * `__tutor_correr_con_entradas(codigo, entradas_json, semilla, max_segundos)`,
 * que devuelve JSON:
 *
 *   { "estado": "ok" | "error" | "pide_dato",
 *     "salida": str,         # lo mostrado, con el eco prompt + dato + "\n"
 *     "prompt": str | null,  # en "pide_dato": el texto del input() pendiente
 *     "mensaje": str | null, # en "error": "Tipo: texto"
 *     "linea": int | null }  # en "error": línea del alumno, si se sabe
 *
 * Mismo mecanismo que el trazador del Paso a paso (`pasoAPasoPython.ts`,
 * HU-056): el corte (falta un dato o se pasó el tiempo) es una BaseException
 * propia, y el código del alumno se compila con una guarda al inicio de cada
 * `except` y cada `finally` que lo vuelve a levantar, para que un `except:`
 * pelado no lo trague. El límite de tiempo es un `sys.settrace` por opcode con
 * deadline, como el watchdog de Ejecutar.
 */
export const ENTRADA_PYTHON = String.raw`
def _tutor_correr_con_entradas(codigo, entradas_json, semilla, max_segundos):
    import ast as _t_ast
    import builtins as _t_builtins
    import json as _t_json
    import random as _t_random
    import sys as _t_sys
    import time as _t_time

    ARCHIVO = "<editor>"
    entradas = [str(x) for x in _t_json.loads(entradas_json)]
    salida = []
    estado = {"fin": None}

    class _TutorCorte(BaseException):
        pass

    def resultado(est, prompt=None, mensaje=None, linea=None):
        return _t_json.dumps({
            "estado": est,
            "salida": "".join(salida),
            "prompt": prompt,
            "mensaje": mensaje,
            "linea": linea,
        }, ensure_ascii=False)

    class _Salida:
        def write(self, texto):
            texto = str(texto)
            salida.append(texto)
            return len(texto)

        def flush(self):
            pass

    def cortar(fin):
        estado["fin"] = fin
        raise _TutorCorte()

    def _tutor_corte_pendiente():
        if estado["fin"] is not None:
            raise _TutorCorte()

    def leer_dato(prompt=""):
        prompt = str(prompt)
        if not entradas:
            cortar({"estado": "pide_dato", "prompt": prompt})
        dato = entradas.pop(0)
        salida.append(prompt + dato + "\n")
        return dato

    class _Entrada:
        def readline(self, *args):
            if not entradas:
                cortar({"estado": "pide_dato", "prompt": ""})
            dato = entradas.pop(0)
            salida.append(dato + "\n")
            return dato + "\n"

        def read(self, *args):
            resto = "".join(d + "\n" for d in entradas)
            salida.append(resto)
            del entradas[:]
            return resto

        def __iter__(self):
            return self

        def __next__(self):
            if not entradas:
                raise StopIteration
            return self.readline()

    limite = _t_time.monotonic() + float(max_segundos)

    def traza(frame, evento, arg):
        frame.f_trace_opcodes = True
        if estado["fin"] is None and _t_time.monotonic() > limite:
            cortar({
                "estado": "error",
                "mensaje": (
                    "TimeoutError: La ejecución superó el tiempo máximo de %d segundos y fue "
                    "interrumpida. Revisá si tenés un bucle infinito (por ejemplo, un while "
                    "cuya condición nunca cambia)." % int(max_segundos)
                ),
            })
        return traza

    class _Guardas(_t_ast.NodeTransformer):
        def _guarda(self, cuerpo):
            if not cuerpo:
                return cuerpo
            llamada = _t_ast.Expr(_t_ast.Call(_t_ast.Name("_tutor_corte_pendiente", _t_ast.Load()), [], []))
            _t_ast.copy_location(llamada, cuerpo[0])
            _t_ast.copy_location(llamada.value, cuerpo[0])
            _t_ast.copy_location(llamada.value.func, cuerpo[0])
            return [llamada] + cuerpo

        def visit_ExceptHandler(self, nodo):
            self.generic_visit(nodo)
            nodo.body = self._guarda(nodo.body)
            return nodo

        def visit_Try(self, nodo):
            self.generic_visit(nodo)
            nodo.finalbody = self._guarda(nodo.finalbody)
            return nodo

        visit_TryStar = visit_Try

    try:
        arbol = _t_ast.parse(codigo, ARCHIVO, "exec")
        compilado = compile(_Guardas().visit(arbol), ARCHIVO, "exec")
    except SyntaxError as e:
        return resultado("error", mensaje="%s: %s" % (type(e).__name__, e.msg), linea=e.lineno or 1)

    propios = dict(_t_builtins.__dict__)
    propios["input"] = leer_dato
    propios["_tutor_corte_pendiente"] = _tutor_corte_pendiente
    espacio = {"__name__": "__main__", "__builtins__": propios}

    _t_random.seed(semilla)
    stdout_antes, stderr_antes, stdin_antes = _t_sys.stdout, _t_sys.stderr, _t_sys.stdin
    traza_antes = _t_sys.gettrace()
    error = None
    _t_sys.stdout = _t_sys.stderr = _Salida()
    _t_sys.stdin = _Entrada()
    _t_sys.settrace(traza)
    try:
        exec(compilado, espacio)
    except SystemExit:
        pass
    except BaseException as e:
        error = e
    finally:
        _t_sys.settrace(traza_antes)
        _t_sys.stdout, _t_sys.stderr, _t_sys.stdin = stdout_antes, stderr_antes, stdin_antes

    fin = estado["fin"]
    if fin is not None:
        if fin["estado"] == "pide_dato":
            return resultado("pide_dato", prompt=fin["prompt"])
        return resultado("error", mensaje=fin["mensaje"])
    if error is None:
        return resultado("ok")
    linea = None
    tb = error.__traceback__
    while tb is not None:
        if tb.tb_frame.f_code.co_filename == ARCHIVO:
            linea = tb.tb_lineno
        tb = tb.tb_next
    texto = str(error)
    mensaje = "%s: %s" % (type(error).__name__, texto) if texto else type(error).__name__
    return resultado("error", mensaje=mensaje, linea=linea)


# Se publica con un alias para que el texto de este bootstrap no contenga
# la llamada literal (nombre + parentesis) que el editor manda en cada
# corrida: un doble de Pyodide la reconoce por ese texto.
__tutor_correr_con_entradas = _tutor_correr_con_entradas
`

/** Lo que devuelve `__tutor_correr_con_entradas`. */
export interface CorridaConEntradas {
  estado: "ok" | "error" | "pide_dato"
  salida: string
  prompt: string | null
  mensaje: string | null
  linea?: number | null
}
