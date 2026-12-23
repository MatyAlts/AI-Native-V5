/**
 * HU-056: Paso a paso de Python, con la misma UI que el de PSeInt (HU-032).
 *
 * Dos piezas:
 *
 *   - `TRAZADOR_PYTHON`: Python estándar (`sys.settrace`) que el editor carga
 *     en Pyodide. `__tutor_trazar(codigo, entradas_json, max_pasos)` corre el
 *     programa del alumno ENTERO en un namespace nuevo y devuelve, en JSON,
 *     cada línea ejecutada con las variables después de ejecutarla y lo que
 *     escribió. No usa el watchdog, ni el `input()` de Ejecutar, ni
 *     `window.prompt`: `input()` lee de `entradas_json` y, si se acaban, el
 *     trazador para ahí (`fin.estado = "pide_dato"`).
 *   - `crearDepuradorPython(trazar, opciones)`: recorre esa traza de a un paso
 *     con los MISMOS tipos que `crearDepurador` de `@platform/pseint`. Cuando
 *     falta un dato, lo pide con `leer` en el paso del `input()` y vuelve a
 *     trazar con un dato más (la semilla de `random` es fija, así que los
 *     pasos previos se repiten iguales).
 *
 * El corte por tope (y por falta de dato) no se lo puede tragar el alumno:
 * `sys.settrace` se desactiva solo cuando la función de traza levanta una
 * excepción, así que un `except:` pelado dejaría el programa corriendo sin
 * traza. Por eso el código del alumno se compila con una llamada al inicio de
 * cada `except` y cada `finally` que vuelve a levantar el corte si ya ocurrió.
 * La llamada queda en la misma línea que la primera instrucción del bloque:
 * no agrega pasos.
 *
 * El paso a paso NO emite eventos al CTR (como en PSeInt, HU-032 N03).
 */
import type {
  Depurador,
  EstadoDepuracion,
  FilaPrueba,
  ResultadoDepurador,
  ResultadoEjecucion,
  VariableVisible,
} from "@platform/pseint"

/** Tope de líneas ejecutadas del Paso a paso de Python. */
export const MAX_PASOS_PYTHON = 2000

export interface PasoPython {
  linea: number
  ambito: string
  variables: VariableVisible[]
  salida: string
}

export interface TrazaPython {
  pasos: PasoPython[]
  fin: {
    estado: "ok" | "error" | "tope" | "pide_dato"
    linea: number | null
    mensaje: string | null
    salida: string
    /** Con `pide_dato`: función donde está el `input()` (opcional). */
    ambito?: string
  }
}

export interface OpcionesDepuradorPython {
  /** Se llama una vez por cada dato que pide `input()`. */
  leer: () => Promise<string> | string
  /** Recibe la salida a medida que la escribe cada paso. */
  escribir?: (texto: string) => void
}

export const TRAZADOR_PYTHON = String.raw`
def __tutor_trazar(codigo, entradas_json, max_pasos):
    # el recuadro aislado recibe todo como string (postMessage).
    max_pasos = int(max_pasos)
    import ast as _t_ast
    import builtins as _t_builtins
    import json as _t_json
    import random as _t_random
    import sys as _t_sys
    import types as _t_types

    ARCHIVO = "<paso_a_paso>"
    PRINCIPAL = "programa principal"
    entradas = list(_t_json.loads(entradas_json))
    pasos = []
    salida_total = []
    estado = {"pendiente": None, "salida_paso": [], "fin": None, "en_foto": False}

    class _TutorCorte(BaseException):
        pass

    def resultado(fin):
        fin.setdefault("salida", "".join(salida_total))
        return _t_json.dumps({"pasos": pasos, "fin": fin}, ensure_ascii=False)

    def escribir(texto):
        salida_total.append(texto)
        estado["salida_paso"].append(texto)

    class _Salida:
        def write(self, texto):
            texto = str(texto)
            escribir(texto)
            return len(texto)

        def flush(self):
            pass

    def ambito_de(frame):
        nombre = frame.f_code.co_name
        return PRINCIPAL if nombre == "<module>" else nombre

    def visible(nombre, valor):
        if nombre.startswith("__") or nombre.startswith("_tutor"):
            return False
        if isinstance(valor, (_t_types.ModuleType, _t_types.FunctionType, _t_types.BuiltinFunctionType, type)):
            return False
        return True

    def repr_corto(valor):
        try:
            texto = repr(valor)
        except Exception:
            texto = "<sin representación>"
        return texto if len(texto) <= 200 else texto[:197] + "..."

    def foto(frame):
        estado["en_foto"] = True
        try:
            return [
                {"nombre": n, "valor": repr_corto(v)}
                for n, v in list(frame.f_locals.items())
                if visible(n, v)
            ]
        finally:
            estado["en_foto"] = False

    def cerrar_pendiente():
        pendiente = estado["pendiente"]
        if pendiente is None:
            return
        frame, linea = pendiente
        pasos.append({
            "linea": linea,
            "ambito": ambito_de(frame),
            "variables": foto(frame),
            "salida": "".join(estado["salida_paso"]),
        })
        estado["pendiente"] = None
        estado["salida_paso"] = []

    def cortar(fin):
        estado["fin"] = fin
        raise _TutorCorte()

    def _tutor_corte_pendiente():
        # Al inicio de cada except/finally del alumno: si ya se cortó, el
        # corte sigue subiendo aunque el alumno lo haya atrapado.
        if estado["fin"] is not None:
            raise _TutorCorte()

    def traza(frame, evento, arg):
        if frame.f_code.co_filename != ARCHIVO:
            return None
        if estado["fin"] is not None or estado["en_foto"]:
            return traza
        if evento == "line":
            cerrar_pendiente()
            if len(pasos) >= max_pasos:
                cortar({
                    "estado": "tope",
                    "linea": frame.f_lineno,
                    "mensaje": "Se cortó en %d pasos: puede haber un bucle que no termina." % max_pasos,
                })
            estado["pendiente"] = (frame, frame.f_lineno)
            estado["salida_paso"] = []
        elif evento == "return":
            pendiente = estado["pendiente"]
            if pendiente is not None and pendiente[0] is frame:
                cerrar_pendiente()
        return traza

    def leer_dato(prompt=""):
        escribir(str(prompt))
        if not entradas:
            pendiente = estado["pendiente"]
            cortar({
                "estado": "pide_dato",
                "linea": pendiente[1] if pendiente else None,
                "mensaje": None,
                "ambito": ambito_de(pendiente[0]) if pendiente else PRINCIPAL,
            })
        dato = str(entradas.pop(0))
        escribir(dato + "\n")
        return dato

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
        return resultado({
            "estado": "error",
            "linea": e.lineno or 1,
            "mensaje": "%s: %s" % (type(e).__name__, e.msg),
        })

    propios = dict(_t_builtins.__dict__)
    propios["input"] = leer_dato
    propios["_tutor_corte_pendiente"] = _tutor_corte_pendiente
    espacio = {"__name__": "__main__", "__builtins__": propios}

    # Semilla fija para que re-trazar repita los pasos; el estado se devuelve
    # al terminar para no dejar sembrado el random de Ejecutar.
    estado_random = _t_random.getstate()
    _t_random.seed(0)
    stdout_antes, stderr_antes = _t_sys.stdout, _t_sys.stderr
    traza_antes = _t_sys.gettrace()
    error = None
    _t_sys.stdout = _t_sys.stderr = _Salida()
    _t_sys.settrace(traza)
    try:
        exec(compilado, espacio)
    except SystemExit:
        pass
    except BaseException as e:
        error = e
    finally:
        _t_sys.settrace(traza_antes)
        _t_sys.stdout, _t_sys.stderr = stdout_antes, stderr_antes
        _t_random.setstate(estado_random)

    if estado["fin"] is not None:
        return resultado(estado["fin"])
    cerrar_pendiente()
    if error is None:
        return resultado({"estado": "ok", "linea": None, "mensaje": None})
    linea = None
    tb = error.__traceback__
    while tb is not None:
        if tb.tb_frame.f_code.co_filename == ARCHIVO:
            linea = tb.tb_lineno
        tb = tb.tb_next
    if linea is None and pasos:
        linea = pasos[-1]["linea"]
    texto = str(error)
    return resultado({
        "estado": "error",
        "linea": linea,
        "mensaje": "%s: %s" % (type(error).__name__, texto) if texto else type(error).__name__,
    })
`

const PRINCIPAL = "programa principal"

function resultadoDeFin(fin: TrazaPython["fin"], lineaPorDefecto: number): ResultadoEjecucion {
  const error = { linea: fin.linea ?? lineaPorDefecto, mensaje: fin.mensaje ?? "" }
  if (fin.estado === "error") return { estado: "error_ejecucion", salida: fin.salida, error }
  if (fin.estado === "tope") return { estado: "limite_excedido", salida: fin.salida, error }
  return { estado: "ok", salida: fin.salida, error: null }
}

/**
 * Prepara el paso a paso de Python sobre la traza que devuelve `trazar`.
 * Con un SyntaxError (traza sin pasos y con error) no arranca.
 */
export async function crearDepuradorPython(
  trazar: (entradas: string[]) => TrazaPython | Promise<TrazaPython>,
  opciones: OpcionesDepuradorPython,
): Promise<ResultadoDepurador> {
  const entradas: string[] = []
  let traza = await trazar([])
  if (traza.pasos.length === 0 && traza.fin.estado === "error") {
    return {
      ok: false,
      error: { linea: traza.fin.linea ?? 1, mensaje: traza.fin.mensaje ?? "" },
    }
  }

  const filas: FilaPrueba[] = []
  let indice = 0 // próximo paso de la traza a ejecutar
  let salidaEjecutada = 0 // caracteres de salida de los pasos ya ejecutados
  let escrito = 0 // caracteres de la salida total ya pasados a `escribir`
  let resultado: ResultadoEjecucion | null = null
  let ultimo: PasoPython | null = null

  const escribirHasta = (total: string, hasta: number) => {
    if (hasta > escrito) {
      opciones.escribir?.(total.slice(escrito, hasta))
      escrito = hasta
    }
  }

  const terminarSiCorresponde = () => {
    if (indice < traza.pasos.length || traza.fin.estado === "pide_dato") return
    resultado = resultadoDeFin(traza.fin, ultimo?.linea ?? 1)
  }

  const ejecutar = (p: PasoPython) => {
    const inicio = salidaEjecutada
    salidaEjecutada += p.salida.length
    if (salidaEjecutada > escrito) {
      opciones.escribir?.(p.salida.slice(Math.max(0, escrito - inicio)))
      escrito = salidaEjecutada
    }
    filas.push({
      paso: filas.length + 1,
      linea: p.linea,
      ambito: p.ambito,
      valores: Object.fromEntries(p.variables.map((v) => [v.nombre, v.valor])),
      salida: p.salida,
    })
    ultimo = p
    indice += 1
    terminarSiCorresponde()
  }

  async function avanzar(): Promise<void> {
    if (resultado) return
    // Falta un dato para el próximo paso: se pide en este paso, como `Leer`.
    while (indice >= traza.pasos.length && traza.fin.estado === "pide_dato") {
      escribirHasta(traza.fin.salida, traza.fin.salida.length)
      let dato: string
      try {
        dato = await opciones.leer()
      } catch {
        resultado = {
          estado: "error_ejecucion",
          salida: traza.fin.salida,
          error: {
            linea: traza.fin.linea ?? ultimo?.linea ?? 1,
            mensaje: "Se canceló el ingreso de datos.",
          },
        }
        return
      }
      entradas.push(dato)
      traza = await trazar([...entradas])
    }
    const p = traza.pasos[indice]
    if (p) ejecutar(p)
    else terminarSiCorresponde()
  }

  function estado(): EstadoDepuracion {
    if (resultado) {
      return {
        linea: null,
        ambito: ultimo?.ambito ?? PRINCIPAL,
        variables: ultimo?.variables ?? [],
        terminado: true,
        resultado,
      }
    }
    const proximo = traza.pasos[indice]
    return {
      linea: proximo ? proximo.linea : traza.fin.linea,
      ambito: proximo ? proximo.ambito : (traza.fin.ambito ?? ultimo?.ambito ?? PRINCIPAL),
      variables: ultimo?.variables ?? [],
      terminado: false,
      resultado: null,
    }
  }

  terminarSiCorresponde()

  const depurador: Depurador = {
    estado,
    paso: async () => {
      await avanzar()
      return estado()
    },
    continuar: async () => {
      while (resultado === null) await avanzar()
      return estado()
    },
    filas: () => filas,
  }
  return { ok: true, depurador }
}
