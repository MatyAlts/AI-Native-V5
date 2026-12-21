import { ENTRADA_PYTHON } from "./entradaPython"
/**
 * Python que se carga en el interprete aislado del editor del alumno.
 *
 * Estos bloques salian de `CodeEditor.tsx` (donde se ejecutaban con
 * `py.runPythonAsync` en el hilo de la app) y se MOVIERON aca byte a byte: los
 * hashes de `tests/hu056PasoAPasoPython.test.tsx` fijan su texto. Lo que cambio
 * es solo el contenedor (`bloque(...)` en vez de `runPythonAsync(...)`) y, por
 * eso, las anclas con las que el test los extrae. 
 *
 * Corren dentro de un recuadro de origen opaco (`@platform/ui`,
 * `crearInterpreteAislado`), sin DOM ni sesion de la app.
 */
import { EXPLICAR_ASSERT_PYTHON } from "./mensajeAssertPython"
import { TRAZADOR_PYTHON } from "./pasoAPasoPython"

/** Presupuesto de computo (segundos) de cada pasada de Ejecutar y de cada caso de Probar. */
export const EXECUTION_TIMEOUT_SECONDS = 5

/** Identidad: marca el texto de un bloque Python para que el test lo ubique. */
const bloque = (texto: string): string => texto

export const PY_WATCHDOG = bloque(`
import sys as _tutor_wd_sys
import time as _tutor_time

_TUTOR_TIMEOUT_SECONDS = ${EXECUTION_TIMEOUT_SECONDS}.0


class _TutorTimeout(BaseException):
    pass


class _TutorCancelado(BaseException):
    """El alumno canceló el diálogo de input().

    Hereda de BaseException y NO de Exception a propósito: el patrón que
    enseña la cátedra envuelve el input() en un try/except dentro de un
    while True, y con una excepción normal el except la traga, hace continue
    y el bucle vuelve a pedir el dato. Cancelar dejaría de cancelar — que es
    exactamente el bug que esto viene a cerrar.
    """


_tutor_watchdog = {"deadline": None}


def _tutor_trace(frame, event, arg):
    # Tracing por opcode: dispara en cada bytecode, no solo al cambiar de
    # línea, para cortar también loops apretados de una sola línea.
    frame.f_trace_opcodes = True
    deadline = _tutor_watchdog["deadline"]
    if deadline is not None and _tutor_time.monotonic() > deadline:
        raise _TutorTimeout()
    return _tutor_trace


def _tutor_pause_deadline():
    # Suspende el watchdog mientras input() bloquea en window.prompt (tiempo
    # humano): con deadline=None, _tutor_trace nunca aborta.
    _tutor_watchdog["deadline"] = None


def _tutor_reset_deadline():
    # Presupuesto de cómputo fresco. Se llama al volver de un input(): el tiempo
    # que el alumno tardó en tipear no cuenta, y el tramo de cómputo siguiente
    # arranca con _TUTOR_TIMEOUT_SECONDS completos.
    _tutor_watchdog["deadline"] = _tutor_time.monotonic() + _TUTOR_TIMEOUT_SECONDS


def __tutor_run_student_code(code):
    _tutor_watchdog["deadline"] = _tutor_time.monotonic() + _TUTOR_TIMEOUT_SECONDS
    _tutor_wd_sys.settrace(_tutor_trace)
    try:
        exec(compile(code, "<editor>", "exec"), globals())
    except _TutorCancelado:
        raise KeyboardInterrupt(
            "Cancelaste el pedido de dato, asi que la ejecucion se detuvo. "
            "Volve a apretar Ejecutar cuando quieras correrlo de nuevo."
        ) from None
    except _TutorTimeout:
        raise TimeoutError(
            f"La ejecucion supero los {int(_TUTOR_TIMEOUT_SECONDS)} segundos y fue interrumpida. "
            "Revisa si tenes un bucle infinito (por ejemplo, un while cuya condicion nunca cambia)."
        ) from None
    finally:
        _tutor_wd_sys.settrace(None)
        _tutor_watchdog["deadline"] = None
`)

// biome-ignore format: el texto de este bloque esta fijado por hash
export const PY_INPUT = bloque(
  "import builtins as __tutor_builtins\n" +
          "def __tutor_input(prompt=''):\n" +
          "    # Pausamos el watchdog mientras el alumno tipea (tiempo humano):\n" +
          "    # sin esto, si tardaba mas que el timeout lo mataba con un falso\n" +
          "    # 'bucle infinito'. Al volver, presupuesto de computo fresco.\n" +
          "    _tutor_pause_deadline()\n" +
          "    try:\n" +
          "        valor = __tutor_ask_input(str(prompt))\n" +
          "    finally:\n" +
          "        _tutor_reset_deadline()\n" +
          "    # None = el alumno cancelo o apreto Escape en window.prompt.\n" +
          "    # Antes JS lo convertia en '' con un `?? \"\"`, y para Python\n" +
          "    # cancelar y 'acepte sin escribir nada' eran lo mismo.\n" +
          "    if valor is None:\n" +
          "        raise _TutorCancelado()\n" +
          "    return valor\n" +
          "__tutor_builtins.input = __tutor_input\n",
)

export const PY_GUARD = bloque(`
import sys as _tutor_sys

_TUTOR_BLOCKED = {"js", "pyodide_js"}


class _TutorImportGuard:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in _TUTOR_BLOCKED:
            raise ImportError("El acceso al navegador esta bloqueado en este editor")
        return None


_tutor_sys.meta_path.insert(0, _TutorImportGuard())
for _m in [k for k in list(_tutor_sys.modules) if k.split(".")[0] in _TUTOR_BLOCKED]:
    del _tutor_sys.modules[_m]
`)

/**
 * Puente de `input()` en el recuadro: no hay `window.prompt` (el recuadro no
 * tiene dialogos) ni forma de preguntarle a la pagina de forma sincrona.
 * Devolver `None` hace que `__tutor_input` levante `_TutorCancelado`. Ejecutar
 * no pasa por aca (usa `__tutor_correr_con_entradas`, con los datos ya
 * escritos). El `sys.stdin` crudo fuera de Ejecutar queda en EOF.
 */
export const PY_SIN_PROMPT = bloque(`
import io as _tutor_eof_io
import sys as _tutor_eof_sys


def __tutor_ask_input(prompt):
    return None


_tutor_eof_sys.stdin = _tutor_eof_io.StringIO("")


def __tutor_listo():
    return "listo"
`)

export const PY_RUNNER = bloque(`
import io as _tutor_io
import json as _tutor_json
import contextlib as _tutor_contextlib


def __tutor_run_tests(student_code, cases_json):
    cases = _tutor_json.loads(cases_json)
    results = []
    for case in cases:
        ctype = case.get("type") or "stdin_stdout"
        stdin_text = (case.get("code") or "") if ctype == "stdin_stdout" else ""
        assert_code = (case.get("code") or "") if ctype == "pytest_assert" else ""
        expected = case.get("expected")
        # El ultimo "" que regala el split NO se le entrega a nadie.
        #
        # \`"1\\n2\\n".split("\\n")\` da \`["1","2",""]\`, y ese "" terminaba en un
        # tercer \`input()\` que en CPython habria recibido EOFError. O sea que un
        # programa que lee de mas —un \`for\` con un rango de mas, un \`while\` que
        # no corta— seguia de largo con un string vacio en vez de fallar, y el
        # caso podia dar verde por una razon que no existe fuera del frasco.
        # Con el stdin vacio es peor: \`"".split("\\n")\` da \`[""]\`, asi que el
        # PRIMER \`input()\` recibia "" en lugar del EOFError.
        #
        # NO se usa \`splitlines()\`, que seria lo obvio: ese ademas se come el
        # "\\r" de un caso escrito en Windows, y CPython SI se lo entrega al
        # programa (verificado contra \`python p.py < archivo-crlf\`: \`input()\`
        # devuelve "Juan\\r"). Cambiarlo romperia la paridad en vez de arreglarla.
        _partes = stdin_text.split("\\n")
        if _partes and _partes[-1] == "":
            _partes.pop()
        _lines = iter(_partes)
        # DOS BUFFERS, NO CENTINELAS (comparacion-ignora-el-prompt-del-input).
        #
        # buf es el buffer de PANTALLA: prompts + prints, lo que el alumno
        # veria si mirara la salida completa. Sigue viajando en "actual" para
        # el panel "Obtenido". NO CAMBIA.
        #
        # buf_comparacion es lo unico que se coteja contra el expected del
        # banco (ver resolverVeredictosPython en lib/veredictoTests.ts). Recibe
        # el print()/sys.stdout.write() del alumno via el redirect_stdout de
        # abajo, pero el prompt de input() NUNCA llega aca: _feed lo escribe
        # directo en buf, nunca en buf_comparacion.
        buf = _tutor_io.StringIO()
        buf_comparacion = _tutor_io.StringIO()

        class _DualOut:
            # stdout "normal" del alumno (print, sys.stdout.write) tiene que
            # verse en los DOS buffers por igual. Solo el prompt de _feed
            # (abajo) se escribe aparte, directo a buf.
            def write(_self, s):
                buf.write(s)
                buf_comparacion.write(s)
                return len(s)

            def flush(_self):
                pass

        def _feed(prompt="", _it=_lines, _out=buf):
            # EL PROMPT DE input() ES SALIDA DEL PROGRAMA, Y VA A stdout.
            #
            # CPython lo escribe: \`python p.py < entrada\` sobre
            # \`input("Nombre: ")\` imprime "Nombre: " y NO hace eco del valor
            # tipeado (eso lo hace la terminal, no el programa).
            #
            # Esta funcion lo TIRABA, y era el unico de los tres runners que lo
            # hacia. Reportado por un docente el 2026-09-10: "tenia todo bien y
            # me daba mal las pruebas".
            #
            #   - \`web-teacher/lib/pyodideRunner.ts::_fake_input\` — donde el
            #     docente valida el ejercicio ANTES de asignarlo — SI lo escribe,
            #     con un comentario que explica exactamente esto.
            #   - El \`execution-service\` de Java devuelve \`result.stdout\` crudo
            #     del contenedor, asi que el \`System.out.print("Nombre: ")\` VA.
            #   - Este lo descartaba.
            #
            # O sea que el docente validaba en VERDE, el \`expected_output\`
            # quedaba guardado CON los prompts, y despues el alumno apretaba el
            # frasco y le daba ROJO con el mismo codigo correcto. Y en silencio:
            # nadie ve la diferencia mirando la pantalla, porque lo que falta es
            # justo el texto que el alumno da por sentado que esta.
            #
            # Es la MISMA falla que \`comparacionSalida.ts\` documenta —"Probar da
            # verde, la cohorte entera recibe WRONG_ANSWER con codigo correcto"—
            # una capa mas arriba: ahi se unifico el COMPARADOR y quedo sin
            # unificar lo que se compara.
            #
            # Y no es solo UI: mueve \`test_count_passed/failed\`, que es la senal
            # con la que el labeler v1.2.0 separa N3 de N4.
            if prompt:
                _out.write(str(prompt))
            try:
                return next(_it)
            except StopIteration:
                raise EOFError(
                    "El programa pidio mas datos (input) de los que este test provee."
                )

        ns = {"__name__": "__main__", "input": _feed}
        error = None
        _explicar_assert = False
        passed = False
        actual = ""
        comparacion = ""
        _tutor_watchdog["deadline"] = _tutor_time.monotonic() + _TUTOR_TIMEOUT_SECONDS
        _tutor_wd_sys.settrace(_tutor_trace)
        try:
            with _tutor_contextlib.redirect_stdout(_DualOut()):
                exec(compile(student_code, "<editor>", "exec"), ns)
                if ctype == "pytest_assert":
                    exec(compile(assert_code, "<test>", "exec"), ns)
            actual = buf.getvalue()
            comparacion = buf_comparacion.getvalue()
            if ctype == "stdin_stdout":
                # JAVA-1: la comparacion NO se decide aca. La resuelve
                # salidaCoincide() de comparacionSalida.ts, del lado JS, que es
                # el gemelo exacto de la que aplica el execution-service para
                # Java. Un solo criterio por runtime: dos implementaciones de
                # la misma regla se separan con el tiempo y el mismo codigo
                # termina aprobando en un lenguaje y fallando en el otro.
                # Este False es un placeholder que el lado JS pisa.
                passed = False
            else:
                passed = True
        except _TutorTimeout:
            actual = buf.getvalue()
            comparacion = buf_comparacion.getvalue()
            error = "La ejecucion supero el limite de tiempo (posible bucle infinito)."
        except AssertionError as _e:
            actual = buf.getvalue()
            comparacion = buf_comparacion.getvalue()
            _msg = str(_e)
            error = "La comprobacion no se cumplio" + (": " + _msg if _msg else "")
            # HU-081: un assert sin mensaje propio se explica despues del
            # finally, con el trace de este caso ya apagado.
            _explicar_assert = not _msg and ctype == "pytest_assert"
        except BaseException as _e:
            actual = buf.getvalue()
            comparacion = buf_comparacion.getvalue()
            error = type(_e).__name__ + ": " + str(_e)
        finally:
            _tutor_wd_sys.settrace(None)
            _tutor_watchdog["deadline"] = None
        if _explicar_assert:
            # HU-081: "se esperaba X y dio Y". Re-evalua la prueba sobre ns
            # (vuelve a llamar al codigo del alumno), asi que corre con su
            # propio plazo del watchdog; el stdout lo silencia el explicador.
            # Si se corta o lanza, queda el texto de siempre.
            _explicacion = None
            _tutor_watchdog["deadline"] = _tutor_time.monotonic() + _TUTOR_TIMEOUT_SECONDS
            _tutor_wd_sys.settrace(_tutor_trace)
            try:
                _explicacion = __tutor_explicar_assert(assert_code, ns)
            except BaseException:
                _explicacion = None
            finally:
                _tutor_wd_sys.settrace(None)
                _tutor_watchdog["deadline"] = None
            if _explicacion:
                error = "La comprobacion no se cumplio: " + str(_explicacion)
        results.append({
            "id": case.get("id"),
            "name": case.get("name"),
            "type": ctype,
            "passed": passed,
            "expected": expected,
            "actual": actual,
            "comparacion": comparacion,
            "stdin": stdin_text,
            "error": error,
            # ignorar-tildes-en-tests: el runner no compara, solo devuelve la
            # opcion del caso para que \`resolverVeredictosPython\` la aplique.
            "ignorar_tildes": case.get("ignorar_tildes") is True,
        })
    return _tutor_json.dumps(results)
`)

/** Bloques en el orden en que se cargan en el interprete aislado. */
export const BOOTSTRAP_EDITOR_PYTHON: string[] = [
  PY_WATCHDOG,
  PY_INPUT,
  PY_SIN_PROMPT,
  PY_GUARD,
  PY_RUNNER,
  TRAZADOR_PYTHON,
  ENTRADA_PYTHON,
  EXPLICAR_ASSERT_PYTHON,
]
