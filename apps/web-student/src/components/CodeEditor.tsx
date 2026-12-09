import {
  type Depurador,
  type ErrorPseint,
  type EstadoDepuracion,
  type FilaPrueba,
  PERFIL_PLATAFORMA,
  VERSION as PSEINT_VERSION,
  type ResultadoEjecucion as ResultadoPseint,
  construirDiagramas,
  crearDepurador,
  ejecutar as ejecutarPseint,
  ejecutarConEntrada as ejecutarPseintConEntrada,
} from "@platform/pseint"
import { DiagramaFlujo, Modal } from "@platform/ui"
/**
 * Editor de código con Monaco + ejecución Python en Pyodide.
 *
 * PSeInt (HU-030) también corre en el navegador, con el intérprete propio de
 * `@platform/pseint` (no carga Pyodide). Su `Leer` pide el dato en un campo
 * de la consola ("Dato para Leer", HU-042), sin `window.prompt`: el intérprete
 * es asíncrono y puede esperar sin congelar la página. Python tampoco usa
 * `window.prompt` (HU-083): Pyodide corre `input()` de forma síncrona y no
 * puede esperar, así que «Ejecutar» corre el programa con los datos ya
 * escritos (`lib/entradaPython.ts`); si pide uno más, muestra el campo
 * "Dato para input" en la consola y vuelve a correr desde el principio con
 * ese dato, con la misma semilla de `random`.
 *
 * Pyodide corre Python completo en el navegador vía WebAssembly. Se
 * carga desde CDN la primera vez (~6 MB) y queda cacheado.
 *
 * Ventajas respecto a ejecución backend:
 *  - Cero costo por ejecución (no consume budget de LLM ni infra)
 *  - Cero riesgo de abuso (cada alumno tiene su propia VM en el browser)
 *  - Latencia mínima tras el primer load
 *
 * Limitaciones:
 *  - Network calls bloqueadas (Pyodide corre en worker aislado)
 *  - Stdlib completa, pero paquetes PyPI requieren micropip
 *  - Ejecución sincrónica en el main thread: un bucle infinito congela la
 *    pestaña, pero el watchdog (sys.settrace + deadline de 3s) lo corta con
 *    TimeoutError. Solo cubre loops a nivel Python — una única llamada C
 *    larga (ej. 10**10**8) no dispara trace events y no es interrumpible.
 */
import {
  FastForward,
  FlaskConical,
  Footprints,
  Maximize2,
  Minimize2,
  Minus,
  Plus,
  RotateCcw,
  Square,
  StepForward,
} from "lucide-react"
import type * as Monaco from "monaco-editor"
import type { editor as MonacoEditor } from "monaco-editor"
import {
  type MutableRefObject,
  type ReactNode,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react"
import { Group, Panel, Separator } from "react-resizable-panels"
import {
  DEFAULT_LANGUAGE,
  ExecutionQuotaError,
  type ExecutionResult,
  ExecutionUnavailableError,
  LANGUAGE_LABELS,
  LANGUAGE_PLACEHOLDER,
  type Language,
  type TestCasePublic,
  type TokenGetter,
} from "../lib/api"
import { salidaCoincide } from "../lib/comparacionSalida"
import { mensajeDeCorrida } from "../lib/corridaRemota"
import { type PasteOrigen, resolverEdicionPendiente } from "../lib/edicionPendiente"
import { type CorridaConEntradas, ENTRADA_PYTHON } from "../lib/entradaPython"
import { armarMensajeDeInput } from "../lib/inputDialogo"
import { parseJavaError } from "../lib/javaError"
import { registerJavaSnippets } from "../lib/javaSnippets"
import { EXPLICAR_ASSERT_PYTHON } from "../lib/mensajeAssertPython"
import {
  MAX_PASOS_PYTHON,
  TRAZADOR_PYTHON,
  type TrazaPython,
  crearDepuradorPython,
} from "../lib/pasoAPasoPython"
import {
  explicarDiferencia,
  explicarDiferenciaSinTildes,
  muestraAvisoSoloTildes,
} from "../lib/primeraDiferencia"
import { registerPseintSnippets, registrarLenguajePseint } from "../lib/pseintSnippets"
import { extractPyodideErrorLine, extractPyodideErrorLineNumber } from "../lib/pyodideError"
import { registerPythonSnippets } from "../lib/pythonSnippets"
import { runRemote } from "../lib/runRemote"
import { SINTAXIS_EN_VIVO_DEBOUNCE_MS, errorDeSintaxisEnVivo } from "../lib/sintaxisEnVivo"
import { type TestCaseResult, contarTests, resolverVeredictosPython } from "../lib/veredictoTests"

type PyodideAPI = {
  runPythonAsync(code: string): Promise<unknown>
  setStdout(opts: { batched: (text: string) => void }): void
  setStderr(opts: { batched: (text: string) => void }): void
  setStdin(opts: { stdin: () => string | null }): void
  globals: { set(name: string, value: unknown): void }
}

type PyodideLoader = (options?: { indexURL?: string }) => Promise<PyodideAPI>

declare global {
  interface Window {
    loadPyodide?: PyodideLoader
  }
}

const PYODIDE_VERSION = "0.26.3"
/** Runtime que viaja al CTR en `codigo_ejecutado` (HU-030, C09). */
const RUNTIME_PYODIDE = "pyodide-0.26"
const RUNTIME_PSEINT = `pseint-ts-${PSEINT_VERSION}`
const PYODIDE_URL = `https://cdn.jsdelivr.net/pyodide/v${PYODIDE_VERSION}/full/`

// Fix plataforma 2026-06-10 #1: presupuesto de ejecución del código del
// alumno. Desde HU-083 Ejecutar lo aplica en `lib/entradaPython.ts` a cada
// pasada (cada pasada corre de nuevo, sin esperas humanas adentro). Pasado
// este tiempo, el watchdog Python (sys.settrace) aborta la
// corrida con TimeoutError — protege contra bucles infinitos sin mover
// Pyodide a un Web Worker (que rompería input() vía window.prompt y
// exigiría COOP/COEP para SharedArrayBuffer).
//
// IMPORTANTE: es presupuesto de CÓMPUTO, no de tiempo real. Mientras el
// programa espera input() (tiempo humano), el watchdog se pausa por completo
// y al volver arranca un presupuesto fresco (ver __tutor_input). Antes el
// reloj corría durante el input y, si el alumno tardaba > timeout en tipear,
// lo mataba con un falso "bucle infinito" (bug reportado por alumnos 2026-06).
const EXECUTION_TIMEOUT_SECONDS = 5

export interface CodeEditorProps {
  initialCode?: string
  onCodeExecuted?: (result: {
    code: string
    output: string
    error: string | null
    durationMs: number
    /** Motor que corrió el código, para el CTR: `pyodide-0.26` (Python) o
     * `pseint-ts-X.Y.Z` (PSeInt). Sin valor en un lenguaje remoto: el
     * tutor-service deja su default. */
    runtime?: string
  }) => void
  /** Callback de edición con debouncing de 1s. Recibe el snapshot actual
   * del buffer, `diffChars` = delta de caracteres respecto a la última
   * emisión (positivo si agregó, negativo si borró), y `origin` (F6) que
   * indica de dónde vinieron los cambios desde la última emisión: tipeo
   * directo, paste del clipboard, o expansión de un snippet de ceremonia
   * del editor. Pensado para alimentar el evento CTR `edicion_codigo` sin
   * saturar al backend con cada tecla.
   */
  onEditDebounced?: (
    snapshot: string,
    diffChars: number,
    origin: "student_typed" | "pasted_external" | "pasted_internal" | "snippet_expanded",
  ) => void
  /** El editor deja acá una función para forzar la emisión del debounce
   * pendiente. La llama el caller antes de entregar: sin eso, el submit sale
   * con lo que el alumno tenía hace hasta un segundo, no con lo que escribió. */
  flushRef?: MutableRefObject<(() => void) | null>
  /** Espejo del buffer en el caller, en CADA cambio (sin debounce).
   *
   * Monaco posee el buffer y este componente lo siembra UNA sola vez con
   * `initialCode`. Si el caller no sigue el buffer, todo re-montaje re-siembra
   * con un valor viejo y el alumno pierde lo tipeado — pasa al cruzar el
   * breakpoint mobile, porque el editor vive en dos subarboles distintos.
   *
   * NO es un evento de trazabilidad: no dispara nada al CTR. El evento
   * `edicion_codigo` sigue saliendo por `onEditDebounced`, con su debounce.
   */
  onCodeChange?: (code: string) => void
  /** Disparado cuando el alumno intenta pegar. La accion fue bloqueada
   * por el editor — solo registrar en CTR + mostrar feedback. */
  onPasteAttempt?: (payload: {
    contenidoLongitud: number
    contenidoPreview: string
    metodo: "shortcut" | "menu_contextual" | "drag_drop"
  }) => void
  /** Disparado cuando el alumno intenta copiar. La accion fue bloqueada. */
  onCopyAttempt?: (payload: {
    seleccionChars: number
    metodo: "shortcut" | "menu_contextual"
  }) => void
  /** F1: test cases PUBLICOS del ejercicio/TP. Si trae al menos uno, se
   * muestra el boton "Probar" que corre el codigo contra ellos en Pyodide.
   * El alumno NUNCA recibe los ocultos (el backend sanea por rol, A0.3). */
  testCases?: TestCasePublic[]
  /** F1: notifica el resultado agregado de una corrida de tests (conteos) para
   * que el caller emita el evento CTR `tests_ejecutados`. No incluye la lista
   * detallada ni el codigo — solo conteos (privacidad + cardinalidad CTR). */
  onTestsRun?: (result: {
    total: number
    passed: number
    failed: number
    failedNames: string[]
    durationMs: number
  }) => void
  /** ED-1: cuando se define, muestra el boton de maximizar/restaurar el
   * editor. El caller (EpisodePage) controla el layout de paneles; este
   * componente solo dispara el toggle. Sin este prop (o undefined en mobile)
   * el boton no aparece. */
  onToggleMaximize?: (() => void) | undefined
  /** ED-1: estado actual de maximizacion (para el icono del boton). */
  isMaximized?: boolean
  /** Lenguaje del ejercicio. Determina el modo de Monaco, el rotulo accesible
   * de los controles y por donde se ejecuta (navegador o servidor). */
  language?: Language
  /** UUID del Ejercicio del banco. Necesario para la ejecucion server-side: el
   * servicio lee su definicion completa (con los casos ocultos) para correrlos.
   * Sin esto, un lenguaje remoto no puede ejecutarse. */
  ejercicioId?: string | undefined
  /** Episodio de la corrida. Viaja al execution-service para que pueda
   * emitir `tests_ejecutados` al CTR: sin esto el evento no se emite y el
   * episodio queda sin la señal que el labeler usa para N3/N4. */
  episodeId?: string | undefined
  /** Comision del episodio. Viaja al execution-service para la habilitacion
   * progresiva (`EXECUTION_ENABLED_COMISIONES`): sin esto, con una lista de
   * comisiones configurada el backend rechaza TODAS las corridas de alumno. */
  comisionId?: string | undefined
  /** Para autenticar contra el execution-service. */
  getToken?: TokenGetter | undefined
}

/**
 * Lenguajes que corren EN EL NAVEGADOR. Instantaneos y gratis.
 *
 * Python (Pyodide) sigue acá y no se toca: no hay razon para mandarlo al
 * servidor. PSeInt (HU-030) corre con su interprete propio, sin Pyodide.
 */
const LANGUAGES_RUNTIME_LOCAL: readonly Language[] = ["python", "pseint"]

/** HU-031: espera desde la ultima tecla hasta redibujar el diagrama. */
const DIAGRAMA_DEBOUNCE_MS = 500

/**
 * HU-032: tope de instrucciones del paso a paso. Mas bajo que el de Ejecutar
 * porque cada paso guarda una fila de la prueba de escritorio: un ciclo
 * infinito con "Continuar" cortaria recien a los 2 millones de filas.
 */
const MAX_PASOS_PASO_A_PASO = 100_000

/** HU-032: una sesion de paso a paso. `id` distingue una sesion vieja que sigue corriendo. */
interface SesionPasoAPaso {
  id: number
  depurador: Depurador
  estado: EstadoDepuracion
  filas: FilaPrueba[]
}

/** Arma el error que ve el alumno (y que viaja al CTR) de una corrida PSeInt. */
function errorDePseint(r: ResultadoPseint): string | null {
  return r.error ? `Línea ${r.error.linea}: ${r.error.mensaje}` : null
}

/**
 * Lenguajes que corren EN EL SERVIDOR (ADR-059).
 *
 * No hay forma de correr una JVM en el navegador, asi que Java pasa por el
 * execution-service. Diferencia que el alumno percibe: la espera ocurre en
 * CADA corrida, no solo la primera — por eso el indicador de espera es propio
 * y explica que se esta compilando en el servidor.
 */
const LANGUAGES_RUNTIME_REMOTO: readonly Language[] = ["java"]

const EDIT_DEBOUNCE_MS = 1000

/**
 * Config de autocompletado del editor. No es cosmetica: con los defaults de
 * Monaco no se puede escribir un f-string de Python.
 *
 * `acceptSuggestionOnCommitCharacter` viene en `true` por default y hace que
 * cualquier "caracter de commit" acepte la sugerencia resaltada. El alumno
 * tipea `f`, Monaco abre la lista de sugerencias con alguna palabra que empieza
 * con f (`for`, `float`, `filter`) resaltada, y la comilla siguiente commitea
 * esa sugerencia en vez de insertarse: la `f` se convierte en otra cosa y el
 * f-string nunca se escribe. Es el primer formateo de strings que se ensena en
 * la cursada, asi que el editor volvia inusable justo el ejercicio tipico.
 *
 * `quickSuggestions` apagado dentro de strings y comentarios por el mismo
 * motivo: prosa en castellano no debe disparar la lista. Se deja prendido en
 * `other` (codigo) y se conserva `suggestOnTriggerCharacters` para que el
 * autocompletado siga existiendo donde ayuda — el fix no es "apagar
 * IntelliSense", es que deje de robar teclas.
 *
 * `wordBasedSuggestions: "currentDocument"` fija una decision que hoy sostiene
 * un default implicito de Monaco. El criterio del docente de la materia fue
 * textual: "obvio no haga toda una funcion, pero si que le ahorre escribir la
 * misma funcion 90 veces" — eso es exactamente lo que hace el autocompletado
 * por palabra (no genera codigo nuevo, solo completa un identificador que ya
 * aparecio en el documento). Se deja `"currentDocument"` y no
 * `"matchingDocuments"`: el alumno tiene un solo archivo abierto por
 * ejercicio, y `matchingDocuments` abriria la puerta a sugerir palabras de
 * OTROS modelos de Monaco (otro ejercicio, otro episodio) que comparten
 * lenguaje — sugerir de otro ejercicio no es "ahorrale tipeo". Consecuencia
 * declarada, no accidente: con esto, las sugerencias por palabra incluyen las
 * palabras del scaffold que dejo el docente, porque estan en el documento
 * desde que el editor abre.
 */
export const SUGERENCIAS_OPTIONS = {
  acceptSuggestionOnCommitCharacter: false,
  quickSuggestions: { other: true, comments: false, strings: false },
  suggestOnTriggerCharacters: true,
  wordBasedSuggestions: "currentDocument",
} as const

// ED-3: control de tamano de fuente del editor. Persistido en localStorage
// para que el alumno no lo re-ajuste en cada episodio.
const FONT_SIZE_KEY = "web-student.editor.fontSize"
const FONT_SIZE_MIN = 11
const FONT_SIZE_MAX = 24
const FONT_SIZE_DEFAULT = 14

function readStoredFontSize(): number {
  if (typeof window === "undefined") return FONT_SIZE_DEFAULT
  const raw = Number.parseInt(window.localStorage.getItem(FONT_SIZE_KEY) ?? "", 10)
  if (!Number.isFinite(raw)) return FONT_SIZE_DEFAULT
  return Math.min(FONT_SIZE_MAX, Math.max(FONT_SIZE_MIN, raw))
}

// Panel de salida (editor/consola redimensionable, `Group orientation="vertical"`
// mas abajo): persistencia del tamano, mismo patron ED-2 que ya usa EpisodePage
// para sus 3 paneles horizontales (`PANELS_STORAGE_KEY`, lectura con
// `useMemo` + try/catch, escritura en `onLayoutChanged` + try/catch). Acá se
// expone como funciones puras (como `readStoredFontSize` arriba) en vez de
// quedar inline: es lo unico de esta persistencia que se puede ejercitar sin
// layout real — ver el docstring de
// `tests/CodeEditorPanelDeSalida.test.tsx`.
export const OUTPUT_PANEL_STORAGE_KEY = "web-student.editor.outputPanel.v1"

export function readStoredOutputPanelLayout(): Record<string, number> | undefined {
  if (typeof window === "undefined") return undefined
  try {
    const raw = window.localStorage.getItem(OUTPUT_PANEL_STORAGE_KEY)
    return raw ? (JSON.parse(raw) as Record<string, number>) : undefined
  } catch {
    return undefined
  }
}

export function persistOutputPanelLayout(layout: Record<string, number>): void {
  if (typeof window === "undefined") return
  try {
    window.localStorage.setItem(OUTPUT_PANEL_STORAGE_KEY, JSON.stringify(layout))
  } catch {
    // best-effort: modo privado / cuota llena no puede romper el editor.
  }
}

// ED-7: historial de corridas. Guardamos las ultimas N (no solo la ultima)
// con su salida/error para que el alumno pueda repasar corridas previas.
const MAX_RUN_HISTORY = 8

// HU-107: el aviso del Paso a paso se muestra hasta que el alumno lo cierra.
const AVISO_PASO_A_PASO_KEY = "web-student.editor.avisoPasoAPaso.v1"

function leerAvisoPasoAPasoVisto(): boolean {
  if (typeof window === "undefined") return true
  try {
    return window.localStorage.getItem(AVISO_PASO_A_PASO_KEY) === "1"
  } catch {
    return false
  }
}

interface RunHistoryEntry {
  id: number
  ok: boolean
  durationMs: number
  output: string
  error: string | null
  at: number
}

export function CodeEditor({
  // Sin `initialCode` el buffer arranca en el andamio del lenguaje por omision.
  // El caller (EpisodePage) normalmente pasa uno ya resuelto por lenguaje.
  initialCode = LANGUAGE_PLACEHOLDER[DEFAULT_LANGUAGE],
  onCodeExecuted,
  onEditDebounced,
  onCodeChange,
  onPasteAttempt,
  onCopyAttempt,
  testCases,
  onTestsRun,
  onToggleMaximize,
  isMaximized = false,
  language = DEFAULT_LANGUAGE,
  ejercicioId,
  episodeId,
  comisionId,
  getToken,
  flushRef,
}: CodeEditorProps): ReactNode {
  // Un solo lugar decide POR DONDE se ejecuta. Todo lo que dependa de eso
  // (carga de Pyodide, estado de los controles, rotulos accesibles) sale de
  // acá, para que no vuelva a pasar que el efecto salga temprano y el boton
  // quede habilitado igual.
  const isLocal = LANGUAGES_RUNTIME_LOCAL.includes(language)
  // De los locales, solo Python carga Pyodide (~6 MB). PSeInt tiene su propio
  // interprete, ya incluido en el bundle.
  const usaPyodide = language === "python"
  const esPseint = language === "pseint"
  // Un lenguaje remoto sin `ejercicioId` NO es ejecutable: el servicio necesita
  // la definicion del ejercicio para inyectar los casos ocultos.
  const isRemoto = LANGUAGES_RUNTIME_REMOTO.includes(language) && Boolean(ejercicioId)
  const hasRuntime = isLocal || isRemoto
  const languageLabel = LANGUAGE_LABELS[language]
  // Texto de espera de la corrida remota. La espera pasa en CADA corrida, no
  // solo la primera: el alumno tiene que saber que se esta compilando en el
  // servidor y no que se colgo.
  const [remoteWait, setRemoteWait] = useState<string | null>(null)
  const editorContainerRef = useRef<HTMLDivElement>(null)
  const editorRef = useRef<MonacoEditor.IStandaloneCodeEditor | null>(null)
  // ED-4: guardamos el modulo monaco para poder pintar markers de error en la
  // linea exacta (setModelMarkers) sin re-importarlo.
  const monacoRef = useRef<typeof Monaco | null>(null)
  const pyodideRef = useRef<PyodideAPI | null>(null)
  // Espejo síncrono de `output`: window.prompt() bloquea el event loop, así que
  // React no alcanza a repintar el panel con los print() previos antes de que
  // aparezca la ventanita de input(). Leemos de este ref para mostrarle al
  // alumno los mensajes que orientan qué dato ingresar.
  const outputBufferRef = useRef<string>("")
  // Cuánto del buffer ya se le mostró al alumno dentro de un diálogo de
  // `input()`. Sin esto, cada `window.prompt` repetiría la salida ENTERA del
  // programa y el mensaje que importa —el `print(e)` del `except` de esta
  // vuelta— quedaría sepultado bajo las diez iteraciones anteriores.
  const outputMostradoRef = useRef<number>(0)

  const [code, setCode] = useState(initialCode)
  const [output, setOutput] = useState<string>("")
  const [error, setError] = useState<string | null>(null)
  // Solo Python carga un runtime (Pyodide): los textos "Cargando Python..."
  // dependen de este estado, asi que PSeInt y los remotos arrancan sin carga.
  const [loading, setLoading] = useState(usaPyodide)
  const [running, setRunning] = useState(false)
  // ED-8: segundos transcurridos cargando Pyodide (para mostrar progreso vivo
  // en vez de una pantalla muerta durante los ~6 MB del primer load).
  const [loadSeconds, setLoadSeconds] = useState(0)
  // ED-3: tamano de fuente del editor (persistido).
  const [fontSize, setFontSize] = useState<number>(readStoredFontSize)
  // F1: estado de la corrida de tests y sus resultados por caso.
  const [testing, setTesting] = useState(false)
  const [testResults, setTestResults] = useState<TestCaseResult[] | null>(null)
  // Panel de salida (ED-6): pestana activa consola vs pruebas (y, en PSeInt,
  // el diagrama de flujo, HU-031).
  const [outputTab, setOutputTab] = useState<"consola" | "pruebas" | "diagrama">("consola")
  // HU-031: diagrama del buffer. Se recalcula con debounce mientras el alumno
  // escribe; con un error de sintaxis se conserva el ultimo diagrama valido y
  // se avisa la linea. Mirarlo no emite nada al CTR ni ejecuta el codigo.
  const [diagramaFuente, setDiagramaFuente] = useState<string | null>(() =>
    esPseint && construirDiagramas(initialCode, PERFIL_PLATAFORMA).ok ? initialCode : null,
  )
  const [diagramaError, setDiagramaError] = useState<ErrorPseint | null>(null)
  // HU-107: el diagrama en un diálogo grande. Solo se abre con «Ver en grande».
  const [diagramaGrande, setDiagramaGrande] = useState(false)
  // HU-107: aviso que presenta el Paso a paso la primera vez. Cerrarlo se
  // recuerda en el navegador, para todos los ejercicios.
  const [avisoPasoVisto, setAvisoPasoVisto] = useState<boolean>(leerAvisoPasoAPasoVisto)
  const cerrarAvisoPasoAPaso = () => {
    setAvisoPasoVisto(true)
    try {
      window.localStorage.setItem(AVISO_PASO_A_PASO_KEY, "1")
    } catch {
      // best-effort: modo privado o cuota llena no pueden romper el editor.
    }
  }
  // HU-107: al terminar una corrida la consola baja hasta la última línea.
  // Solo en la transición corriendo → terminada: no en cada render, así no
  // pelea con el alumno que sube a leer.
  const cuerpoSalidaRef = useRef<HTMLDivElement | null>(null)
  const corriendoAntesRef = useRef(false)
  // HU-032: paso a paso con prueba de escritorio. El ref es el espejo sincrono
  // (lo leen el listener de edicion de Monaco y las promesas en vuelo).
  const [sesionPaso, setSesionPaso] = useState<SesionPasoAPaso | null>(null)
  const sesionPasoRef = useRef<SesionPasoAPaso | null>(null)
  const [pasoOcupado, setPasoOcupado] = useState(false)
  const pasoOcupadoRef = useRef(false)
  const contadorSesionesRef = useRef(0)
  // HU-042: `Leer` de PSeInt pendiente. El ref guarda con qué responderle al
  // interprete (null = se cancelo); el state solo muestra el campo.
  const leerPendienteRef = useRef<((valor: string | null) => void) | null>(null)
  const [pidiendoDato, setPidiendoDato] = useState(false)
  const [datoLeer, setDatoLeer] = useState("")
  // HU-083: el mismo campo pide el dato de `input()` en Ejecutar de Python;
  // cambia solo el rotulo. El paso a paso de Python sigue con "Dato para Leer".
  const [rotuloDato, setRotuloDato] = useState("Dato para Leer")
  const campoLeerRef = useRef<HTMLInputElement | null>(null)
  const responderLeer = (valor: string | null) => {
    const responder = leerPendienteRef.current
    leerPendienteRef.current = null
    setPidiendoDato(false)
    setDatoLeer("")
    responder?.(valor)
  }
  // El foco va al campo apenas aparece, para que el alumno escriba directo.
  useEffect(() => {
    if (pidiendoDato) campoLeerRef.current?.focus()
  }, [pidiendoDato])
  // Al desmontar, un `Leer` en espera se cancela para que el interprete no
  // quede colgado.
  useEffect(() => () => leerPendienteRef.current?.(null), [])
  const decoracionesPasoRef = useRef<MonacoEditor.IEditorDecorationsCollection | null>(null)
  useEffect(() => {
    if (!esPseint) return
    const t = setTimeout(() => {
      const r = construirDiagramas(code, PERFIL_PLATAFORMA)
      if (r.ok) {
        setDiagramaFuente(code)
        setDiagramaError(null)
      } else {
        setDiagramaError(r.error)
      }
    }, DIAGRAMA_DEBOUNCE_MS)
    return () => clearTimeout(t)
  }, [code, esPseint])
  useEffect(() => {
    const termino = corriendoAntesRef.current && !running
    corriendoAntesRef.current = running
    if (!termino || outputTab !== "consola") return
    const cuerpo = cuerpoSalidaRef.current
    if (cuerpo) cuerpo.scrollTop = cuerpo.scrollHeight
  }, [running, outputTab])
  // P10 (07/12/2026): errores de sintaxis de PSeInt mientras se escribe. Marca
  // la linea (subrayado + mensaje al pasar el mouse) y muestra la misma frase
  // debajo del editor. Dueno de marcadores propio, para no pisar ni ser pisado
  // por el de la corrida ("pyodide-run"). Local: no emite nada al CTR.
  const [errorVivo, setErrorVivo] = useState<ErrorPseint | null>(null)
  useEffect(() => {
    if (!esPseint) return
    const t = setTimeout(() => {
      const err = errorDeSintaxisEnVivo(code, plantillaRef.current)
      setErrorVivo(err)
      const model = editorRef.current?.getModel()
      const monaco = monacoRef.current
      if (!model || !monaco) return
      if (!err || err.linea < 1 || err.linea > model.getLineCount()) {
        monaco.editor.setModelMarkers(model, "pseint-vivo", [])
        return
      }
      monaco.editor.setModelMarkers(model, "pseint-vivo", [
        {
          startLineNumber: err.linea,
          endLineNumber: err.linea,
          startColumn: 1,
          endColumn: model.getLineMaxColumn(err.linea),
          message: err.mensaje,
          severity: monaco.MarkerSeverity.Error,
        },
      ])
    }, SINTAXIS_EN_VIVO_DEBOUNCE_MS)
    return () => clearTimeout(t)
  }, [code, esPseint])
  // Persistencia del tamano del panel editor/salida (patron ED-2, ver las
  // funciones puras declaradas arriba del componente).
  const savedOutputPanelLayout = useMemo(() => readStoredOutputPanelLayout(), [])
  const handleOutputPanelLayoutChanged = useCallback((layout: Record<string, number>) => {
    persistOutputPanelLayout(layout)
  }, [])
  // ED-7: historial de corridas + cual se esta viendo (null = la corrida viva).
  const [runHistory, setRunHistory] = useState<RunHistoryEntry[]>([])
  const [viewingRunId, setViewingRunId] = useState<number | null>(null)
  const runCounterRef = useRef(0)
  // ED-5: confirmacion antes de restaurar la plantilla inicial (destructivo).
  const [showResetConfirm, setShowResetConfirm] = useState(false)
  // Refs estables para callbacks que cambian por render (evita re-mount).
  const onTestsRunRef = useRef<typeof onTestsRun>(onTestsRun)
  useEffect(() => {
    onTestsRunRef.current = onTestsRun
  }, [onTestsRun])
  const publicTestCases = (testCases ?? []).filter((tc) => tc.is_public !== false)
  const hasTests = publicTestCases.length > 0
  /**
   * "Ejecutar" corre el programa y muestra su salida. "Probar" corre los casos.
   *
   * Hasta el 2026-08-28 en un lenguaje REMOTO eran la MISMA llamada: las dos
   * posteaban a `/executions` y el servidor corria los casos. El navegador no
   * tiene runtime de Java, asi que la unica corrida posible era contra los
   * casos y "Ejecutar" era una corrida de tests con otro nombre. Sobre un
   * ejercicio sin casos no ejecutaba nada, le devolvia al alumno una consola
   * vacia, y el `failed == 0` resultante le daba N4 al labeler.
   *
   * Ahora "Ejecutar" manda `modo: "libre"`: el servidor corre el programa una
   * vez con el `stdin` que escribio el alumno y devuelve la salida, sin evaluar
   * nada y sin emitir `tests_ejecutados`. El ciclo escribir-correr-ver, que en
   * Python siempre existio, ahora existe tambien en Java.
   *
   * Por eso el guard de `hasTests` que estuvo acá entre medio ya no hace falta:
   * una corrida libre no puede producir conteos falsos porque no produce
   * conteos. El backend lo cierra por su lado (`debe_emitir_conteos`).
   */
  const puedeEjecutar = hasRuntime
  // Toast naranja cuando el alumno intenta copiar/pegar; auto-oculta en 4s.
  const [clipboardWarning, setClipboardWarning] = useState<string | null>(null)
  /** Entrada del programa para la corrida libre (solo lenguajes remotos).
   *
   * En Python el `input()` se intercepta y se le pregunta al alumno en el
   * momento. En un contenedor efimero eso no existe: el proceso corre hasta
   * terminar sin canal de vuelta, asi que lo que el programa vaya a leer tiene
   * que estar escrito ANTES de apretar Ejecutar. Es el mismo modelo que usan
   * los jueces online, y se muestra explicito para que el alumno entienda por
   * que su `Scanner` no le pregunta nada. */
  const [stdinLibre, setStdinLibre] = useState("")
  // Refs estables para los callbacks de clipboard (evita re-mount del editor).
  const onPasteAttemptRef = useRef<typeof onPasteAttempt>(onPasteAttempt)
  const onCopyAttemptRef = useRef<typeof onCopyAttempt>(onCopyAttempt)
  // Ref a runCode para que el shortcut Ctrl+Enter del editor Monaco
  // (registrado una sola vez al mount) llame siempre a la version mas
  // reciente sin re-mountear el editor.
  const runCodeRef = useRef<() => void>(() => {})
  useEffect(() => {
    onPasteAttemptRef.current = onPasteAttempt
  }, [onPasteAttempt])
  useEffect(() => {
    onCopyAttemptRef.current = onCopyAttempt
  }, [onCopyAttempt])

  function flashClipboardWarning(message: string) {
    setClipboardWarning(message)
    window.setTimeout(() => setClipboardWarning(null), 4000)
  }

  // Debounce de edicion_codigo: timeout pendiente + último snapshot emitido.
  // El delta se calcula como (len(snapshotActual) - len(snapshotEmitidoAnterior)),
  // arrancando contra `initialCode` para que la primera emisión refleje lo
  // que el alumno tipeó después del template.
  const editTimeoutRef = useRef<number | null>(null)
  const lastFiredSnapshotRef = useRef<string>(initialCode)
  // F6 + change `portapapeles-interno-editor`: si el usuario pego antes del
  // flush, marcamos el origin segun DE DONDE vino el pegado ("interno" = su
  // propio codigo, "externo" = cualquier otra cosa); sino default a
  // "student_typed". Una vez emitido el evento, reseteamos para no contaminar
  // la siguiente ventana.
  const pasteSinceLastFlushRef = useRef<PasteOrigen>(null)
  /**
   * Portapapeles interno del editor, EN MEMORIA.
   *
   * Guarda lo ultimo que el alumno copio o corto adentro del editor. Es lo
   * unico que `Ctrl+V` puede insertar: no se lee el clipboard del sistema
   * operativo en ningun momento.
   *
   * Esa es la decision de diseno entera, y tiene dos consecuencias buscadas.
   * La primera es que el codigo NO SALE de la plataforma: `Ctrl+C` nunca llega
   * a escribir al clipboard del SO, asi que seguir el consejo de "copiatelo a
   * VS Code" sigue siendo imposible. La segunda es que el bloqueo del pegado
   * externo se queda en los `addCommand`, que es donde se sabe que funciona.
   *
   * Medido en Chrome el 2026-10-01, y es la razon por la que NO se usa el
   * clipboard real: para compararlo hay que leerlo, para leerlo hace falta el
   * evento `paste` nativo, y para que exista hay que sacar el
   * `addCommand(Ctrl+V)`. Sacandolo, el listener DOM en captura sobre el
   * contenedor NO recibe el evento —uno a nivel `document` si— con lo cual el
   * `preventDefault()` nunca corre: el pegado externo entra al buffer sin
   * cartel y sin `pega_intentada`, con la suite entera en verde.
   *
   * Vive en un ref, no en state: no dispara render, y si el editor se
   * re-monta arrancar en blanco es lo correcto — no hay portapapeles "viejo"
   * mas legitimo que "ninguno".
   */
  const portapapelesInternoRef = useRef<string | null>(null)
  // Mismo mecanismo que el paste, para las expansiones de snippets de
  // ceremonia. Sin esto una expansión de 8 líneas entra al CTR como
  // `student_typed` — mentira invisible: el evento se ve igual y un diff
  // grande no llama la atención.
  const snippetSinceLastFlushRef = useRef<boolean>(false)
  const onEditDebouncedRef = useRef<typeof onEditDebounced>(onEditDebounced)
  useEffect(() => {
    onEditDebouncedRef.current = onEditDebounced
  }, [onEditDebounced])
  const onCodeChangeRef = useRef<typeof onCodeChange>(onCodeChange)
  useEffect(() => {
    onCodeChangeRef.current = onCodeChange
  }, [onCodeChange])
  // Plantilla original del ejercicio, congelada al montar. Con `onCodeChange`
  // cableado, `initialCode` deja de ser "la plantilla" y pasa a ser el ultimo
  // buffer conocido: sin esta copia, "Restaurar plantilla inicial" restauraria
  // el codigo del alumno sobre si mismo, o sea nada.
  const plantillaRef = useRef<string>(initialCode)

  /**
   * Emite YA la edicion que el debounce tiene pendiente, y cancela el timer.
   *
   * Existe por el ORDEN de la cadena CTR. `codigo_ejecutado` /
   * `tests_ejecutados` salen en el instante en que el alumno aprieta el boton,
   * pero el `edicion_codigo` del MISMO snapshot puede seguir esperando hasta un
   * segundo en el debounce — y llegar despues. La linea de tiempo del episodio
   * queda entonces mostrando una ejecucion antes de la edicion que la produjo,
   * que es una imposibilidad causal, y es sobre esa linea de tiempo que se
   * calculan CCD (codigo-discurso) y CII (inter-iteracion).
   *
   * Solo toca refs, asi que es estable: se puede llamar desde el efecto de
   * montaje sin re-crear el editor.
   */
  const flushEdicionPendiente = useCallback(() => {
    if (editTimeoutRef.current !== null) {
      window.clearTimeout(editTimeoutRef.current)
      editTimeoutRef.current = null
    }
    const editor = editorRef.current
    const cb = onEditDebouncedRef.current
    if (!editor || !cb) return
    const pendiente = resolverEdicionPendiente(editor.getValue(), lastFiredSnapshotRef.current, {
      paste: pasteSinceLastFlushRef.current,
      snippet: snippetSinceLastFlushRef.current,
    })
    // Las marcas se limpian acá, ANTES del early return: describen UNA ventana
    // de debounce, y la ventana se cierra en este punto — emita o no.
    //
    // Antes se limpiaban solo al emitir, y entonces un Ctrl+Z dentro del
    // segundo del debounce las dejaba vivas indefinidamente: el pegado se
    // deshacia, no habia nada que emitir, y el PROXIMO tramo —tipeado a mano,
    // sin tocar el clipboard— salia con `origin: "pasted_external"`. Esa marca
    // lleva override a N4 en el labeler, o sea que la plataforma afirmaba que
    // el alumno pego codigo que en realidad escribio, justo sobre la señal que
    // decide su nivel de apropiacion.
    //
    // Empeoro cuando "Ejecutar"/"Probar" pasaron a llamar a este mismo flush:
    // cada corrida es otra oportunidad de cerrar la ventana sin emitir.
    pasteSinceLastFlushRef.current = null
    snippetSinceLastFlushRef.current = false
    if (!pendiente) return
    lastFiredSnapshotRef.current = pendiente.snapshot
    cb(pendiente.snapshot, pendiente.diffChars, pendiente.origin)
  }, [])

  /**
   * Emite la edición pendiente, si el contenido cambió desde la última.
   *
   * Se llama desde el timer del debounce y desde el flush forzado. Una sola
   * definición para las dos: cuando el cálculo del `origin` y el reseteo de
   * los flags viven duplicados, una de las dos copias se olvida y el evento
   * sale con el origin equivocado — y `pasted_external` es la única señal que
   * lleva override a N4 en el labeler.
   */

  // 1. Cargar Monaco dinámicamente (evita tamaño inicial del bundle).
  // `code` se usa sólo como valor inicial del editor — Monaco luego posee
  // el buffer. Agregarlo al array de deps re-crearía el editor en cada
  // keystroke, desbaratando cursor/undo y saturando al GC.
  // biome-ignore lint/correctness/useExhaustiveDependencies: code — seed-only; ver comentario arriba.
  useEffect(() => {
    if (!editorContainerRef.current) return
    if (editorRef.current) return // ya cargado

    let disposed = false
    // HU-102: en una recarga (F5) o al cerrar la pestaña React NO corre la
    // limpieza de abajo, así que el flush del desmontaje nunca llega y lo
    // escrito dentro del último segundo del debounce se perdía (borrador y
    // `edicion_codigo`). `pagehide` es lo único que el navegador garantiza al
    // irse (también en móviles, donde `beforeunload` no es confiable). Es el
    // MISMO flush del debounce, las corridas y el desmontaje: cancela el timer
    // y, si nada cambió desde la última emisión, no emite ni guarda nada — por
    // eso un `pagehide` sin tipear no escribe la plantilla como borrador.
    const alIrseDeLaPagina = () => flushEdicionPendiente()
    window.addEventListener("pagehide", alIrseDeLaPagina)
    ;(async () => {
      const monaco = await import(/* @vite-ignore */ "monaco-editor")
      if (disposed || !editorContainerRef.current) return
      monacoRef.current = monaco
      // Monaco no trae PSeInt: se registra antes de crear el modelo.
      registrarLenguajePseint(monaco)

      const editor = monaco.editor.create(editorContainerRef.current, {
        value: code,
        language,
        theme: "vs-dark",
        fontSize: readStoredFontSize(),
        minimap: { enabled: false },
        automaticLayout: true,
        scrollBeyondLastLine: false,
        renderWhitespace: "selection",
        tabSize: 4,
        insertSpaces: true,
        // El código largo fluye a la línea siguiente en vez de escaparse
        // horizontal a la derecha — clave para principiantes que pierden de
        // vista lo que escriben fuera del viewport.
        wordWrap: "on",
        wrappingIndent: "indent",
        // Arrastrar-y-soltar texto al editor entra por una via propia de
        // Monaco que NO pasa por `onDidPaste`. Apagarla es la mitad del
        // cierre; la otra mitad son los listeners `dragover`/`drop` de mas
        // abajo, porque esto solo desactiva el widget de Monaco y no impide
        // que el navegador inserte el texto por su cuenta.
        dropIntoEditor: { enabled: false },
        // El `Panel` del editor ahora recorta su contenido (ver `style` mas
        // abajo, en el JSX) para que Monaco no le tape el manubrio del
        // divisor. Sin esto, cualquier widget que Monaco posicione por fuera
        // del area visible (sugerencias, parametros, busqueda) quedaria
        // recortado por ese mismo `overflow: hidden`. `fixedOverflowWidgets`
        // es la opcion de Monaco para exactamente este caso: monta esos
        // widgets con `position: fixed` en un nodo propio que ignora
        // cualquier `overflow: hidden` ancestro.
        //
        // Verificado contra un caso que PARECIA romper esto (QA round 2):
        // `EpisodePage.tsx` envuelve la `section` del editor en
        // `animate-fade-in-up` (fill-mode `both`), que deja un
        // `transform: translateY(0)` PERMANENTE en ese ancestro una vez
        // terminada la animacion — y un ancestro con `transform` se convierte
        // en el "containing block" de cualquier descendiente `position: fixed`,
        // lo cual en teoria anularia exactamente esta opcion (el widget de
        // Monaco quedaria fijo relativo a ESE ancestro, no al viewport).
        // Probado a mano en un browser real (no en jsdom, que no mide layout):
        // se monto el mismo editor dos veces, con y sin ese `transform` en un
        // ancestro, dentro de un panel con `overflow: hidden` identico al de
        // produccion. El widget de sugerencias aparecio en las MISMAS
        // coordenadas en los dos casos y se desbordo igual fuera del panel
        // recortado (42px) — exactamente lo que `fixedOverflowWidgets` deberia
        // lograr. Monaco posiciona sus widgets con coordenadas MEDIDAS, no con
        // CSS puro, y esa medicion absorbe el cambio de containing block.
        // Conclusion: NO tocar este flag por el `transform` de la animacion.
        //
        // Lo que ese chequeo NO cubrio (declarado, no verificado): la
        // geometria extrema donde el editor ocupa casi toda la altura
        // disponible y el widget tendria que salirse por el borde INFERIOR de
        // la `section` (no solo del panel con overflow:hidden). No se logro
        // reproducir esa geometria a mano — queda sin probar si en ese caso
        // limite el popup se corta igual. Si alguien lo repite con el panel
        // de salida arrastrado al minimo, confirmar ahi antes de asumir que
        // sigue sosteniendo.
        fixedOverflowWidgets: true,
        ...SUGERENCIAS_OPTIONS,
      })

      // F6: detectar paste del clipboard. Monaco dispara onDidPaste *antes*
      // de onDidChangeModelContent, así marcamos el flag y lo lee el flush.
      //
      // ⚠ HOY ESTE CALLBACK NO SE DISPARA NUNCA, y es a proposito. Es el UNICO
      // setter de `pasteSinceLastFlushRef`, o sea la unica fuente de
      // `origin: "pasted_external"`, y el componente bloquea el pegado por dos
      // vias independientes que corren ANTES:
      //
      //   1. el `addCommand(Ctrl+V)` de abajo, que reemplaza el keybinding de
      //      Monaco (y con el, su `preventDefault`, asi que el navegador ni
      //      llega a generar un evento `paste` nativo);
      //   2. el listener DOM `paste` en fase de CAPTURA sobre el contenedor,
      //      con `preventDefault()` + `stopPropagation()`: el evento se corta
      //      bajando, antes de llegar al textarea oculto que Monaco escucha.
      //
      // El pegado no se "trackea", se PROHIBE: en su lugar sale un evento CTR
      // `pega_intentada`. Eso hace que la rama `pasted_external` del override a
      // N4 del labeler sea inalcanzable DESDE ESTE EDITOR — no rota, sino
      // deliberadamente vacia. La linea se conserva porque si algun dia se
      // levanta el bloqueo, esta es la costura correcta.
      //
      // El arrastrar-y-soltar era la puerta de al lado y estaba abierta:
      // `dropIntoEditor` (default `true` en Monaco) NO pasa por `onDidPaste`
      // ni por ningun listener de clipboard, asi que el texto arrastrado
      // desde otra ventana entraba al buffer y salia rotulado
      // `origin: "student_typed"` — la plataforma afirmando que el alumno
      // tipeo codigo que no tipeo. Se cerro el 2026-08-28 (decision del
      // equipo) con el MISMO criterio que el clipboard: se bloquea y se
      // registra el intento, no se trackea y se deja pasar.
      //
      // No agrega un tipo de evento nuevo a la cadena: `drag_drop` ya estaba
      // declarado en el `metodo` de `pega_intentada` (contrato, ruta del
      // tutor y cliente) y simplemente no lo emitia nadie.
      editor.onDidPaste(() => {
        // Si un pegado NATIVO llego hasta el modelo, no paso por el
        // portapapeles interno: el camino interno inserta con `executeEdits`,
        // que no dispara este callback. O sea que todo lo que caiga aca vino
        // de afuera, y "afuera" es el lado que lleva override a N4. Con el
        // bloqueo puesto no deberia dispararse nunca; se conserva para que un
        // camino de pegado imprevisto caiga del lado seguro en vez de
        // perderse en silencio como `student_typed`.
        pasteSinceLastFlushRef.current = "externo"
      })

      // ── Clipboard: interno permitido, todo lo demas bloqueado ──────────
      // Sobrescribir los keybindings nativos de Monaco. addCommand reemplaza
      // el handler default, y con el su `preventDefault`: el navegador ni
      // llega a generar un evento de clipboard. Esa es la propiedad que hace
      // que el codigo no salga de la plataforma, y la razon por la que estos
      // tres comandos se conservan en vez de pasar a listeners DOM.
      // Codigos en https://microsoft.github.io/monaco-editor/
      const ctrl = monaco.KeyMod.CtrlCmd
      /** Lo seleccionado en el editor, leido con la API de MONACO.
       *
       * NO con `window.getSelection()`: Monaco mantiene la seleccion en un
       * textarea oculto, y en Chrome y Firefox `getSelection().toString()`
       * devuelve "" cuando la seleccion vive adentro de un control de
       * formulario. Con ese lector el portapapeles interno nunca se llenaria
       * y "copiar adentro del editor" quedaria roto en produccion, en verde.
       */
      const leerSeleccion = (): string => {
        const selection = editor.getSelection()
        return selection ? (editor.getModel()?.getValueInRange(selection) ?? "") : ""
      }
      /** Registra el copiado en el CTR y lo guarda en el portapapeles interno.
       *
       * El evento `copia_intentada` se sigue emitiendo aunque el copiado ya
       * no se bloquee: es el rastro de que el alumno movio codigo. OJO al
       * leer la serie historica — no es continua: antes de este change el
       * evento significaba "intento fallido" y ahora significa "copiado
       * real". Cortar por `event_type` sin cortar por fecha mezcla las dos
       * cosas. El `event_type` no se renombra porque esta en la cadena
       * firmada de los episodios ya cerrados.
       */
      const registrarCopiado = (
        seleccion: string,
        metodo: "shortcut" | "menu_contextual" = "shortcut",
      ) => {
        onCopyAttemptRef.current?.({
          seleccionChars: seleccion.length,
          metodo,
        })
        // Una seleccion vacia NO llena el portapapeles: si contara, el Ctrl+V
        // siguiente insertaria "" y el bloqueo quedaria desactivado por una
        // tecla de mas.
        if (seleccion) portapapelesInternoRef.current = seleccion
      }
      // Ctrl+V → pega SOLO lo copiado adentro del editor. Lo demas, bloqueado.
      editor.addCommand(ctrl | monaco.KeyCode.KeyV, () => {
        const interno = portapapelesInternoRef.current
        if (interno === null) {
          onPasteAttemptRef.current?.({
            contenidoLongitud: 0,
            contenidoPreview: "",
            metodo: "shortcut",
          })
          flashClipboardWarning(
            "Pegar está bloqueado. Escribí el código vos mismo. Quedó registrado.",
          )
          return
        }
        // Sin cursor no hay donde insertar. Monaco devuelve una seleccion
        // VACIA en la posicion del cursor cuando no hay nada seleccionado, asi
        // que `null` solo pasa si no hay modelo ni view state. Se sale sin
        // emitir `pega_intentada`: no es un pegado bloqueado —el alumno tiene
        // algo copiado y la regla se lo permite— es un editor sin cursor, y
        // registrarlo como intento fallido ensuciaria la serie.
        const rango = editor.getSelection()
        if (rango === null) return
        // Insertamos NOSOTROS el texto, y por eso la marca de origen va a
        // mano: `executeEdits` es una edicion programatica, no un pegado, asi
        // que NO dispara `onDidPaste` —el unico otro lugar que la pone—. Sin
        // esta linea el pegado interno saldria al CTR como `student_typed`:
        // la plataforma afirmando que el alumno tipeo codigo que movio de
        // lugar, justo sobre la señal que mide su elaboracion.
        pasteSinceLastFlushRef.current = "interno"
        editor.executeEdits("portapapeles-interno", [
          { range: rango, text: interno, forceMoveMarkers: true },
        ])
      })
      /** Borra lo seleccionado. Comparte los dos llamadores del corte
       * (atajo y menu contextual) para que no se desincronicen. */
      const borrarSeleccion = () => {
        const rango = editor.getSelection()
        if (rango === null) return
        editor.executeEdits("corte-interno", [{ range: rango, text: "", forceMoveMarkers: true }])
      }
      // Ctrl+C → copia adentro del editor. No escribe al clipboard del SO.
      editor.addCommand(ctrl | monaco.KeyCode.KeyC, () => {
        registrarCopiado(leerSeleccion())
      })
      // Ctrl+X → cortar es copiar + borrar, y comparte el mismo registro.
      editor.addCommand(ctrl | monaco.KeyCode.KeyX, () => {
        const seleccion = leerSeleccion()
        registrarCopiado(seleccion)
        if (!seleccion) return
        borrarSeleccion()
      })
      // Ctrl/Cmd+Enter → ejecutar codigo (Etapa 1.7). Shortcut estandar de
      // IDEs ("Run" en VSCode/JetBrains). Llamamos via ref para mantener
      // la captura sincronizada con el render actual.
      editor.addCommand(ctrl | monaco.KeyCode.Enter, () => {
        runCodeRef.current?.()
      })

      // Listeners DOM para cubrir menu contextual y eventos no atrapados
      // por addCommand (drag&drop, paste via clipboard API en algunos browsers).
      const containerEl = editorContainerRef.current
      if (containerEl) {
        // El pegado por esta via se bloquea SIEMPRE, incluso con algo en el
        // portapapeles interno. Dos razones: no hay forma de saber si el
        // contenido del clipboard es el mismo que el alumno copio adentro
        // (habria que leerlo y compararlo, que es el camino que medimos
        // roto), y este listener no se dispara de forma confiable con una
        // tecla real — Ctrl+V lo resuelve el `addCommand`, que si funciona.
        // Construir logica fina sobre un evento que a veces no llega es
        // apoyarse en arena; bloquear es el lado seguro.
        const onPasteDom = (ev: ClipboardEvent) => {
          ev.preventDefault()
          ev.stopPropagation()
          const text = ev.clipboardData?.getData("text") ?? ""
          onPasteAttemptRef.current?.({
            contenidoLongitud: text.length,
            contenidoPreview: text.slice(0, 200),
            metodo: "menu_contextual",
          })
          flashClipboardWarning("Pegar está bloqueado. Quedó registrado en la trazabilidad.")
        }
        // Copiar/cortar por menu contextual. El `preventDefault()` se queda:
        // es lo que impide que el texto llegue al clipboard del SO, o sea lo
        // que mantiene el codigo adentro de la plataforma. Lo que cambia es
        // que ademas alimenta el portapapeles interno, para que copiar por
        // menu y pegar con Ctrl+V haga lo que el alumno espera.
        const onCopyDom = (ev: ClipboardEvent) => {
          ev.preventDefault()
          ev.stopPropagation()
          registrarCopiado(leerSeleccion(), "menu_contextual")
        }
        const onCutDom = (ev: ClipboardEvent) => {
          ev.preventDefault()
          ev.stopPropagation()
          const seleccion = leerSeleccion()
          registrarCopiado(seleccion, "menu_contextual")
          if (!seleccion) return
          borrarSeleccion()
        }
        const onContextMenu = (_ev: MouseEvent) => {
          // No bloqueamos el menu (Monaco lo necesita) — solo registramos
          // que esta proximo a usarlo. Los listeners de paste/copy van a
          // capturar la accion final.
        }
        // `drop` solo llega si `dragover` acepta el arrastre; cancelar
        // `dragover` es lo que impide que el navegador inserte el texto.
        // Se registran los dos, pero el evento se emite UNA sola vez (en el
        // `drop`) para no inflar la cadena con un evento por cada pixel que
        // el mouse se mueve sobre el editor.
        const onDragOverDom = (ev: DragEvent) => {
          ev.preventDefault()
          ev.stopPropagation()
          if (ev.dataTransfer) ev.dataTransfer.dropEffect = "none"
        }
        const onDropDom = (ev: DragEvent) => {
          ev.preventDefault()
          ev.stopPropagation()
          const text = ev.dataTransfer?.getData("text") ?? ""
          onPasteAttemptRef.current?.({
            contenidoLongitud: text.length,
            contenidoPreview: text.slice(0, 200),
            metodo: "drag_drop",
          })
          flashClipboardWarning(
            "Arrastrar código está bloqueado. Escribilo vos mismo. Quedó registrado.",
          )
        }
        containerEl.addEventListener("dragover", onDragOverDom, true)
        containerEl.addEventListener("drop", onDropDom, true)
        containerEl.addEventListener("paste", onPasteDom, true)
        containerEl.addEventListener("copy", onCopyDom, true)
        containerEl.addEventListener("cut", onCutDom, true)
        containerEl.addEventListener("contextmenu", onContextMenu)
        ;(editor as unknown as { __clipboardListeners?: () => void }).__clipboardListeners = () => {
          containerEl.removeEventListener("dragover", onDragOverDom, true)
          containerEl.removeEventListener("drop", onDropDom, true)
          containerEl.removeEventListener("paste", onPasteDom, true)
          containerEl.removeEventListener("copy", onCopyDom, true)
          containerEl.removeEventListener("cut", onCutDom, true)
          containerEl.removeEventListener("contextmenu", onContextMenu)
        }
      }

      editor.onDidChangeModelContent(() => {
        const value = editor.getValue()
        setCode(value)
        // HU-032 (N04): editar detiene el paso a paso; no se sigue con un
        // codigo que ya no es el que se ve.
        if (sesionPasoRef.current) {
          sesionPasoRef.current = null
          setSesionPaso(null)
          responderLeer(null)
        }
        // Espejo en el caller para que un re-montaje re-siembre con ESTE buffer
        // y no con el de hace media hora. Se dispara SOLO desde un cambio real
        // del modelo: la siembra de `editor.create` no pasa por aca, asi que un
        // re-montaje no puede inventar un `edicion_codigo` que el alumno no hizo.
        onCodeChangeRef.current?.(value)

        // Reseteamos el timer en cada keystroke; emitimos sólo cuando el
        // alumno hizo una pausa de EDIT_DEBOUNCE_MS. Capturamos el snapshot
        // dentro del setTimeout para emitir el último estado, no el actual.
        if (editTimeoutRef.current !== null) {
          window.clearTimeout(editTimeoutRef.current)
        }
        editTimeoutRef.current = window.setTimeout(() => {
          // Mismas reglas que el flush forzado antes de una corrida — una sola
          // implementacion, en `resolverEdicionPendiente`.
          flushEdicionPendiente()
        }, EDIT_DEBOUNCE_MS)
      })

      editorRef.current = editor
      // Handle imperativo para que el caller fuerce la emisión antes de una
      // acción que no puede esperar al debounce (entregar, sobre todo). Sin
      // esto, en la TP monolítica el submit sale ANTES de que el editor se
      // desmonte, así que el flush del unmount llega tarde: el último tramo
      // que el alumno escribió no entraría en lo que entrega.
      // Apunta a la MISMA implementacion que usa el debounce y las corridas.
      // Habia dos: `flushPendingEdit` (para la entrega, del epic de Active-IA) y
      // `flushEdicionPendiente` (para el orden causal, BUG-11). Hacian el mismo
      // trabajo con reglas distintas — la segunda ademas arrastra las marcas de
      // pegado y snippet, asi que dos flushes podian emitir el mismo cambio con
      // `origin` distinto segun quien disparara primero.
      if (flushRef) flushRef.current = flushEdicionPendiente
    })()

    return () => {
      disposed = true
      window.removeEventListener("pagehide", alIrseDeLaPagina)
      // FLUSH, no cancel. Cancelar acá tiraba la última edición del alumno:
      // si escribía y navegaba antes de que venciera el debounce, esos
      // keystrokes nunca llegaban al CTR. Justo la ventana en la que más se
      // edita — los retoques finales antes de entregar.
      flushEdicionPendiente()
      if (flushRef) flushRef.current = null
      // Cleanup de los listeners DOM de clipboard (instalados en el effect).
      const cleanup = (editorRef.current as unknown as { __clipboardListeners?: () => void } | null)
        ?.__clipboardListeners
      cleanup?.()
      editorRef.current?.dispose?.()
      // Las decoraciones del paso a paso eran de ESTE editor (HU-032).
      decoracionesPasoRef.current = null
    }
  }, [language, flushEdicionPendiente])

  // Snippets de ceremonia. Java: System.out.println, getters/setters,
  // constructores, overrides, import del Scanner. Python: print, input y la
  // guarda `if __name__ == "__main__"`. Effect propio con deps vacías a
  // propósito: los proveedores se registran a nivel del *lenguaje* en Monaco,
  // no del editor, así que sobreviven los re-montajes del effect de arriba sin
  // duplicarse. Monaco consulta cada uno solo sobre modelos de su lenguaje, por
  // eso no hace falta gatearlos por `language`.
  //
  // Ambos comparten el MISMO `onAccept`: la marca que distingue
  // `snippet_expanded` de `student_typed` es del buffer, no del lenguaje. Si un
  // proveedor se registrara sin ella, el código que inserta el editor entraría
  // a la cadena CTR como tipeado por el alumno.
  useEffect(() => {
    const disposables: { dispose: () => void }[] = []
    let cancelled = false
    ;(async () => {
      const monaco = await import(/* @vite-ignore */ "monaco-editor")
      if (cancelled) return
      const marcarSnippet = () => {
        snippetSinceLastFlushRef.current = true
      }
      disposables.push(registerJavaSnippets(monaco, marcarSnippet))
      disposables.push(registerPythonSnippets(monaco, marcarSnippet))
      registrarLenguajePseint(monaco)
      disposables.push(registerPseintSnippets(monaco, marcarSnippet))
    })()
    return () => {
      cancelled = true
      for (const d of disposables) d.dispose()
    }
  }, [])

  // ED-3: aplicar el tamano de fuente al editor + persistir. updateOptions no
  // re-crea el editor (preserva cursor/undo/buffer).
  useEffect(() => {
    editorRef.current?.updateOptions({ fontSize })
    if (typeof window !== "undefined") {
      window.localStorage.setItem(FONT_SIZE_KEY, String(fontSize))
    }
  }, [fontSize])

  // ED-8: mientras Pyodide carga, contamos segundos para el progreso visible.
  useEffect(() => {
    if (!loading) return
    const t = window.setInterval(() => setLoadSeconds((s) => s + 1), 1000)
    return () => window.clearInterval(t)
  }, [loading])

  // 2. Cargar Pyodide en background — SOLO para Python. Un lenguaje remoto, o
  //    PSeInt (que tiene su propio interprete), no necesita los ~6 MB.
  useEffect(() => {
    if (!usaPyodide) {
      setLoading(false)
      return
    }
    if (pyodideRef.current) {
      setLoading(false)
      return
    }

    let cancelled = false
    ;(async () => {
      if (!window.loadPyodide) {
        // Inyectar el script de Pyodide del CDN
        await new Promise<void>((resolve, reject) => {
          const script = document.createElement("script")
          script.src = `${PYODIDE_URL}pyodide.js`
          script.onload = () => resolve()
          script.onerror = () => reject(new Error("Failed to load Pyodide"))
          document.head.appendChild(script)
        })
      }

      if (cancelled || !window.loadPyodide) return
      const py = await window.loadPyodide({ indexURL: PYODIDE_URL })
      if (cancelled) return

      // Capturar stdout/stderr con saltos de línea. Mantenemos el espejo
      // síncrono (outputBufferRef) además del state de React.
      py.setStdout({
        batched: (text: string) => {
          outputBufferRef.current += `${text}\n`
          setOutput((prev) => `${prev}${text}\n`)
        },
      })
      py.setStderr({
        batched: (text: string) => {
          outputBufferRef.current += `${text}\n`
          setOutput((prev) => `${prev}${text}\n`)
        },
      })
      // Soporte para input(). Pyodide manda el prompt inline de input("texto")
      // a stdout SIN salto de línea, así que el handler `batched` lo bufferea y
      // no llega a la ventanita a tiempo. Para no depender de stdout,
      // interceptamos input() en Python (override de builtins.input) y recibimos
      // el texto del prompt como argumento, explícito.
      //
      // HU-083: «Ejecutar» ya no pasa por acá (usa `__tutor_correr_con_entradas`
      // de `lib/entradaPython.ts`, sin `window.prompt`). Esto queda para el
      // `sys.stdin` crudo fuera de Ejecutar (setStdin, abajo).
      const askForInput = (promptText: string): string | null => {
        const raw = promptText ?? ""
        const inline = raw.trim()
        // Lo que el programa imprimió DESDE EL ÚLTIMO input, no todo el buffer:
        // repetir la salida entera en cada diálogo sepulta el mensaje que
        // importa bajo las diez iteraciones anteriores.
        const pendiente = outputBufferRef.current.slice(outputMostradoRef.current).trim()
        // CONCATENAR, NO ALTERNAR (QA 2026-08-31). Acá había un `||`, o sea una
        // ALTERNATIVA: `inline || pendiente`. Y `inline` es el texto de
        // `input("...")` — que TODO alumno pasa; nadie escribe `input()` pelado.
        // Así que `inline` siempre ganaba el cortocircuito y `pendiente` no se
        // mostraba NUNCA. La mitigación estaba escrita, era la correcta, y sólo
        // funcionaba en el único caso que no ocurre.
        //
        // Y hace falta, porque `window.prompt` es SÍNCRONO: congela el event
        // loop, React no repinta el panel SALIDA, y los `print()` del programa
        // —incluidos los mensajes de error de un `except`— son invisibles hasta
        // que la corrida termina. Sobre el patrón que enseña la cátedra
        //
        //     while True:
        //         try:
        //             nombre = input("Ingrese su nombre: ")
        //             if nombre == "": raise ValueError("no puede quedar vacio")
        //             break
        //         except ValueError as e:
        //             print(e); continue
        //
        // el try/except corría PERFECTO y el alumno no veía un solo mensaje.
        // Se reportó como "pide todos los inputs de una y se saltea el try".
        const mensaje = armarMensajeDeInput(pendiente, inline)

        const value = window.prompt(mensaje)

        // `null` = el alumno canceló o apretó Escape. Acá había un `?? ""`, que
        // volvía CANCELAR y "acepté sin escribir nada" indistinguibles para
        // Python. La intención de abandonar se perdía en dos caracteres.
        //
        // Y no era cosmético: con el patrón de arriba, cancelar devolvía "", el
        // `raise ValueError` saltaba, el `except` hacía `continue` y el bucle
        // REINICIABA en vez de romperse. El watchdog no rescataba: se pausa
        // durante `input()` por diseño (para no matar al alumno que tarda en
        // tipear), así que un ciclo prompt→cancelar→prompt nunca acumula
        // cómputo y la única protección contra bucles infinitos está
        // estructuralmente ciega justo a éste. La única salida era cerrar la
        // pestaña — que dispara `beforeunload` → `POST /episodes/{id}/abandoned`
        // → episodio cerrado sin código guardado, que es la materia prima de
        // BUG-1. Los dos bugs eran uno produciendo al otro.
        //
        // Devolvemos `null` y `__tutor_input` lo convierte en la BaseException
        // del watchdog: aborta la corrida y NINGÚN `except` del alumno la traga.
        // Con un `EOFError` normal, un `except Exception` la tragaría y el
        // bucle seguiría girando igual.
        if (value === null) {
          const aviso = `${raw}\n[Cancelaste el pedido de dato. La ejecución se detuvo.]\n`
          outputBufferRef.current += aviso
          setOutput((prev) => `${prev}${aviso}`)
          outputMostradoRef.current = outputBufferRef.current.length
          return null
        }

        // Echo del prompt inline (que no pasó por stdout) + el valor, para que la
        // terminal muestre la interacción completa, como una consola real.
        const echo = `${raw}${value}\n`
        outputBufferRef.current += echo
        setOutput((prev) => `${prev}${echo}`)
        // Todo lo de arriba ya se mostró: el próximo diálogo arranca de acá.
        outputMostradoRef.current = outputBufferRef.current.length
        return value
      }
      py.globals.set("__tutor_ask_input", askForInput)

      // Watchdog de ejecución (fix 2026-06-10 #1, endurecido 2026-06-19):
      // sys.settrace chequea un deadline en cada trace event y aborta con una
      // BaseException propia (un `except Exception:` del alumno no la traga).
      // El límite es de 5s de cómputo CONTINUO entre inputs (NO acumulado en
      // toda la sesión): mientras el programa espera input() —que bloquea en
      // window.prompt, tiempo humano— el watchdog se pausa (deadline=None) y al
      // volver arranca un presupuesto fresco. Así una sesión interactiva larga
      // (muchos input, el alumno tardando lo que quiera en tipear) NO da falso
      // positivo; solo se corta una ráfaga de cómputo ininterrumpida > 5s.
      //
      // Refuerzo 2026-06-19: tracing por OPCODE (f_trace_opcodes). Sin esto
      // settrace solo dispara al CAMBIAR de línea, y un loop apretado de una
      // sola línea (ej. `while True: pass`) nunca re-invocaba el watchdog → no
      // cortaba. Con opcodes dispara en cada bytecode y corta igual.
      // (Sigue sin cubrir una única llamada C eterna —ej. time.sleep(1e9)—:
      // eso requeriría mover Pyodide a un Web Worker con terminate().)
      // `exec(..., globals())` preserva que las variables persistan entre corridas.
      await py.runPythonAsync(`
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

      await py.runPythonAsync(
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
      // Fallback para sys.stdin.read() crudo (sin prompt inline).
      // `null` acá es EOF para Pyodide, que es la semántica correcta de un
      // `sys.stdin.read()` cancelado. No pasa por `__tutor_input`, así que no
      // aborta la corrida: levanta el `EOFError` normal de Python.
      py.setStdin({ stdin: () => askForInput("") })

      // FIX-22 (F-13): sandbox del editor. En Pyodide `import js` le da al
      // código del alumno acceso al navegador (DOM, cookies, localStorage).
      // Lo cerramos con un finder que rechaza js / pyodide_js + lo sacamos de
      // sys.modules (sino `import js` devuelve la copia cacheada sin pasar por
      // el finder). Los imports normales (math, random, etc.) no se tocan.
      await py.runPythonAsync(`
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

      // F1: runner de test cases publicos. Corre el codigo del alumno contra
      // cada caso en un NAMESPACE FRESCO (aislado entre casos) capturando su
      // propia stdout (no toca la terminal interactiva) y alimentando input()
      // desde el `code` del caso (NO window.prompt). Reusa el mismo watchdog de
      // computo (_tutor_trace) que la corrida interactiva. Dos tipos:
      //   - stdin_stdout: compara stdout (trim) contra `expected`.
      //   - pytest_assert: corre el snippet de asercion tras el codigo; pasa si
      //     no levanta excepcion.
      // Devuelve JSON (lista de dicts) para que el lado JS lo parsee.
      await py.runPythonAsync(`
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

      // HU-056: trazador del Paso a paso de Python. Autocontenido: no usa el
      // watchdog ni el input() de arriba (lee los datos de una lista).
      await py.runPythonAsync(TRAZADOR_PYTHON)
      // HU-083: Ejecutar de Python. Corre con los datos ya escritos y avisa
      // cuando falta uno, en vez de abrir `window.prompt`.
      await py.runPythonAsync(ENTRADA_PYTHON)

      // HU-081: explicador de los assert sin mensaje que usa el harness de
      // Probar ("se esperaba X y dio Y").
      await py.runPythonAsync(EXPLICAR_ASSERT_PYTHON)

      pyodideRef.current = py
      setLoading(false)
    })().catch((e: unknown) => {
      if (!cancelled) {
        setError(`Error cargando Pyodide: ${String(e)}`)
        setLoading(false)
      }
    })

    return () => {
      cancelled = true
    }
  }, [usaPyodide])

  // ED-4: pintar / limpiar markers de error en la linea exacta del editor.
  function clearErrorMarkers() {
    const model = editorRef.current?.getModel()
    if (model && monacoRef.current) {
      monacoRef.current.editor.setModelMarkers(model, "pyodide-run", [])
    }
  }
  /**
   * Marca UNA linea del editor. Compartida por el camino local y el remoto: la
   * diferencia entre ambos es de donde sale el numero de linea, no como se
   * pinta.
   *
   * Si la linea no existe en el buffer (por ejemplo, el alumno borro codigo
   * despues de la corrida) se limpia en vez de marcar cualquier cosa.
   */
  function setErrorMarkerAtLine(line: number, message: string) {
    const model = editorRef.current?.getModel()
    const monaco = monacoRef.current
    if (!model || !monaco) return
    if (line < 1 || line > model.getLineCount()) {
      monaco.editor.setModelMarkers(model, "pyodide-run", [])
      return
    }
    monaco.editor.setModelMarkers(model, "pyodide-run", [
      {
        startLineNumber: line,
        endLineNumber: line,
        startColumn: 1,
        endColumn: model.getLineMaxColumn(line),
        message,
        severity: monaco.MarkerSeverity.Error,
      },
    ])
  }

  function setErrorMarker(rawError: string, message: string) {
    const line = extractPyodideErrorLineNumber(rawError)
    if (line == null) {
      clearErrorMarkers()
      return
    }
    setErrorMarkerAtLine(line, message)
  }

  // ED-7: registra la corrida en el historial (cap MAX_RUN_HISTORY).
  function pushRunHistory(ok: boolean, durationMs: number, out: string, err: string | null) {
    runCounterRef.current += 1
    const entry: RunHistoryEntry = {
      id: runCounterRef.current,
      ok,
      durationMs,
      output: out,
      error: err,
      at: Date.now(),
    }
    setRunHistory((prev) => [entry, ...prev].slice(0, MAX_RUN_HISTORY))
  }

  /**
   * Corrida server-side (tarea 6.1). El resultado tiene la MISMA forma que el
   * de Pyodide, asi que la vista de resultados y el evento CTR no cambian.
   */
  const runCodeRemoto = async () => {
    if (!ejercicioId) return
    setRunning(true)
    setOutput("")
    outputBufferRef.current = ""
    // Junto con el buffer: si no, el cursor queda apuntando mas alla del final
    // del buffer nuevo, `slice()` devuelve "" y el output pendiente deja de
    // mostrarse en los dialogos de input de la SEGUNDA corrida en adelante.
    outputMostradoRef.current = 0
    setError(null)
    setViewingRunId(null)
    setOutputTab("consola")
    clearErrorMarkers()
    setRemoteWait("Enviando al servidor...")
    const started = performance.now()

    let result: ExecutionResult
    try {
      result = await runRemote({
        ejercicioId,
        sourceCode: code,
        modo: "libre",
        stdin: stdinLibre,
        ...(episodeId ? { episodeId } : {}),
        ...(comisionId ? { comisionId } : {}),
        getToken,
        onStateChange: (state) => {
          setRemoteWait(
            state === "queued"
              ? "En cola en el servidor..."
              : `Compilando y ejecutando ${languageLabel} en el servidor...`,
          )
        },
      })
    } catch (e) {
      // Tarea 6.6: "no hay entorno" NO se confunde con "tu codigo falla". El
      // alumno tiene que poder distinguir si el problema es suyo o nuestro.
      const esNuestro = e instanceof ExecutionUnavailableError || e instanceof ExecutionQuotaError
      const msg = esNuestro
        ? (e as Error).message
        : `No se pudo ejecutar: ${e instanceof Error ? e.message : String(e)}`
      setError(msg)
      setRunning(false)
      setRemoteWait(null)
      return
    } finally {
      setRemoteWait(null)
    }

    const elapsed = performance.now() - started

    if (result.outcome === "infrastructure_failure") {
      // Fallo NUESTRO. No se emite `codigo_ejecutado` ni se cuenta como corrida
      // del alumno: la trazabilidad no debe registrar como actividad pedagogica
      // algo que no llego a ejecutarse.
      setError(
        "El servicio de ejecución no pudo correr tu código. No es un error tuyo: " +
          "volvé a intentar en un momento. Podés seguir con el tutor mientras tanto.",
      )
      setRunning(false)
      return
    }

    // En modo libre no hay casos: el programa corrio una vez y su salida viene
    // en `stdout`. El `?? ""` de `cases[0]?.got` queda como respaldo para una
    // respuesta en modo tests (un backend viejo, o un rollback del servicio):
    // sin eso, la consola quedaria en blanco justo durante un deploy a medias.
    const primero = result.cases[0]
    const salida = result.stdout ?? primero?.got ?? ""
    outputBufferRef.current = salida
    outputMostradoRef.current = 0
    setOutput(salida)

    // EL TIMEOUT TIENE QUE HABLAR (reporte de una alumna de Prog 2, 2026-09-01).
    //
    // `timed_out` existia en el tipo desde siempre y NO LO LEIA NADIE: el
    // backend lo medía, lo mandaba, y el frontend lo tiraba. Con lo cual, en un
    // lenguaje remoto, un bucle infinito del alumno terminaba asi:
    //
    //   - el contenedor se mata a los 10s;
    //   - el payload de modo libre manda `outcome: "completed"` SIEMPRE, asi
    //     que no entra por la rama de `infrastructure_failure`;
    //   - `stderr` viene vacio (lo matamos nosotros, no tiro una excepcion
    //     Java), asi que `parseJavaError` no encuentra nada y no se setea error;
    //   - y el alumno ve su salida parcial, sin un solo mensaje.
    //
    // Desde su lado el programa "anduvo". Entonces vuelve a apretar Ejecutar. Y
    // otra vez. Eso es lo que se reporta como "se queda en un bucle infinito y
    // no puede avanzar": el bucle es el de los intentos.
    //
    // Lo que mas duele es que la plataforma YA SABE decirlo, en los otros dos
    // caminos:
    //   - Python: el watchdog levanta "La ejecucion supero los 5 segundos...
    //     Revisa si tenes un bucle infinito".
    //   - Java modo "Probar": `_ERROR_MESSAGE[TIME_LIMIT_EXCEEDED]` dice
    //     "posible bucle infinito".
    // El unico mudo era "Ejecutar" en un lenguaje remoto — que es justo el
    // boton que se aprieta mientras se escribe el programa.
    //
    // Se menciona la entrada a proposito: en Java el stdin viaja entero y por
    // adelantado, no hay `input()` interactivo. El bucle infinito mas comun de
    // quien recien arranca es el `while (!sc.hasNextInt())` que no consume
    // nada: con la caja de entrada vacia, `hasNextInt()` da false para siempre
    // y el bucle gira sin leer. Sin esta pista el alumno busca el error en su
    // condicion, que esta bien; lo que falta es la entrada.
    // La compilacion fallida viaja en `compile_output` en los dos modos. El
    // error de EJECUCION sale de `stderr` en libre (no hay caso que lo lleve) y
    // de `cases[0].error` en tests.
    const errorDeEjecucion = result.stderr ?? primero?.error ?? ""
    const javaErr = result.compile_output
      ? parseJavaError(result.compile_output, "")
      : parseJavaError("", errorDeEjecucion)

    // `mensajeDeCorrida` decide entre el error de Java y el timeout. Vive en
    // `lib/` y no aca porque adentro de este handler `async` no hay forma de
    // ejercitarla sin montar Monaco y mockear tres llamadas de red — que es
    // exactamente como `timed_out` llego a existir en el tipo, viajar en cada
    // respuesta, y no tener un solo lector (reporte de Prog 2, 2026-09-01).
    const mensaje = mensajeDeCorrida({
      timed_out: result.timed_out,
      errorJava: javaErr?.message ?? null,
      // La pista del Scanner solo sirve si la caja esta vacia. Con datos
      // adentro manda al alumno a revisar su entrada, que esta bien.
      stdinVacio: stdinLibre.trim() === "",
    })

    if (mensaje) setError(mensaje)
    // Tarea 6.5: se marca la linea SOLO si el error la trae. Un marcador en la
    // linea equivocada manda al alumno a buscar donde no esta. El timeout no
    // trae linea: no hay una sola linea culpable de un bucle.
    if (javaErr?.line != null) setErrorMarkerAtLine(javaErr.line, javaErr.message)

    // UNA CORRIDA CORTADA NO ES UNA CORRIDA EXITOSA.
    //
    // Aca decia `pushRunHistory(!javaErr, ...)` y `error: javaErr?.message ?? null`.
    // Con un timeout, `javaErr` es null —el contenedor lo matamos nosotros, no
    // hubo excepcion Java que parsear— asi que la corrida entraba al historial
    // con el tilde verde Y viajaba al CTR como `codigo_ejecutado` sin error.
    //
    // O sea que el registro decia que el alumno ejecuto su programa con exito
    // en el momento exacto en que su programa no termino. Para una plataforma
    // cuyo producto es la traza, eso no es un detalle de UI: `codigo_ejecutado`
    // es una de las señales que el etiquetador mira.
    const exito = mensaje === null
    pushRunHistory(exito, elapsed, salida, mensaje)
    onCodeExecuted?.({
      code,
      output: salida,
      error: mensaje,
      durationMs: elapsed,
    })
    setRunning(false)
  }

  const runCode = async () => {
    // El boton esta deshabilitado sin runtime, pero el atajo de teclado no pasa
    // por el boton: sin esto, Ctrl+Enter en un ejercicio Java volveria a ser un
    // no-op silencioso, que es justo lo que esta change elimina.
    if (!hasRuntime) {
      setError(
        `No hay entorno de ejecucion de ${languageLabel} todavía. Podés seguir escribiendo código y consultando al tutor: tus ediciones se registran igual.`,
      )
      setOutputTab("consola")
      return
    }
    // Mismo motivo que el guard de arriba: el atajo de teclado no pasa por el
    // boton. Sin esto, Ctrl+Enter en un ejercicio remoto sin casos manda igual
    // la corrida que emite el `tests_ejecutados` con `failed == 0` sobre codigo
    // que nunca se ejecuto. Ver el comentario de `puedeEjecutar`.
    if (!puedeEjecutar) {
      setError(
        `Este ejercicio todavía no tiene casos de prueba, y en ${languageLabel} el código se corre contra ellos en el servidor. Avisale a tu docente. Podés seguir escribiendo código y consultando al tutor: tus ediciones se registran igual.`,
      )
      setOutputTab("consola")
      return
    }
    // Candado contra doble envio (tarea 6.3). En remoto importa mas que en
    // local: cada corrida consume cuota y dinero, y el alumno que no ve
    // respuesta inmediata tiende a apretar de nuevo.
    if (running || testing) return
    // La edicion que produjo ESTA corrida tiene que estar en la cadena ANTES
    // que la corrida. Sincrono y previo a cualquier await: el evento de edicion
    // se encola primero y la cola del CTR es FIFO.
    flushEdicionPendiente()
    if (isRemoto) {
      await runCodeRemoto()
      return
    }
    if (esPseint) {
      await runCodePseint()
      return
    }
    cerrarPasoAPaso()
    if (!pyodideRef.current) return
    setRunning(true)
    setOutput("")
    outputBufferRef.current = ""
    // Junto con el buffer: si no, el cursor queda apuntando mas alla del final
    // del buffer nuevo, `slice()` devuelve "" y el output pendiente deja de
    // mostrarse en los dialogos de input de la SEGUNDA corrida en adelante.
    outputMostradoRef.current = 0
    setError(null)
    setViewingRunId(null) // volver a la corrida viva
    setOutputTab("consola")
    clearErrorMarkers() // ED-4: limpiar markers de la corrida anterior
    const started = performance.now()

    const py = pyodideRef.current
    // HU-083: sin `window.prompt`. El programa corre con los datos ya
    // escritos; si pide uno mas, se muestra el campo "Dato para input" en la
    // consola y se vuelve a correr desde el principio con ese dato. La semilla
    // de `random` es la misma en cada pasada de esta corrida (la repeticion
    // muestra lo mismo) y nueva al apretar Ejecutar otra vez.
    const semilla = Math.floor(Math.random() * 2 ** 31)
    const entradas: string[] = []
    const mostrar = (texto: string) => {
      outputBufferRef.current = texto
      outputMostradoRef.current = texto.length
      setOutput(texto)
    }
    const terminar = (errMsg: string | null) => {
      const elapsed = performance.now() - started
      pushRunHistory(errMsg === null, elapsed, outputBufferRef.current, errMsg)
      onCodeExecuted?.({
        code,
        output: outputBufferRef.current,
        error: errMsg,
        durationMs: elapsed,
        runtime: RUNTIME_PYODIDE,
      })
    }

    try {
      for (;;) {
        // El código viaja por globals para no escaparlo dentro de un literal
        // Python. Cada pasada corre en un namespace nuevo, con su propio
        // limite de tiempo (EXECUTION_TIMEOUT_SECONDS).
        py.globals.set("__tutor_entrada_codigo", code)
        py.globals.set("__tutor_entrada_datos", JSON.stringify(entradas))
        py.globals.set("__tutor_entrada_semilla", semilla)
        py.globals.set("__tutor_entrada_max", EXECUTION_TIMEOUT_SECONDS)
        const crudo = await py.runPythonAsync(
          "__tutor_correr_con_entradas(__tutor_entrada_codigo, __tutor_entrada_datos, __tutor_entrada_semilla, __tutor_entrada_max)",
        )
        let r: CorridaConEntradas
        try {
          r = JSON.parse(String(crudo)) as CorridaConEntradas
        } catch {
          throw new Error(`Respuesta inesperada del entorno de Python: ${String(crudo)}`)
        }

        if (r.estado === "pide_dato") {
          // Salida parcial + el prompt pendiente, y el campo debajo. No se
          // avisa la corrida (onCodeExecuted) mientras espera.
          mostrar(`${r.salida}${r.prompt ?? ""}`)
          setViewingRunId(null)
          setOutputTab("consola")
          const valor = await new Promise<string | null>((resolve) => {
            leerPendienteRef.current?.(null)
            leerPendienteRef.current = resolve
            setDatoLeer("")
            setRotuloDato("Dato para input")
            setPidiendoDato(true)
          })
          if (valor === null) {
            // Escape (o desmontar) corta la corrida, como el cancelar de antes.
            mostrar(
              `${r.salida}${r.prompt ?? ""}\n[Cancelaste el pedido de dato. La ejecución se detuvo.]\n`,
            )
            const errMsg =
              "KeyboardInterrupt: Cancelaste el pedido de dato, asi que la ejecucion se detuvo. " +
              "Volve a apretar Ejecutar cuando quieras correrlo de nuevo."
            setError(errMsg)
            terminar(errMsg)
            return
          }
          entradas.push(valor)
          continue
        }

        mostrar(r.salida)
        if (r.estado === "ok") {
          terminar(null)
          return
        }
        // Mostramos SOLO "Tipo: mensaje" (el timeout con ⏱), nunca un
        // traceback. El CTR registra lo mismo que ve el alumno.
        const errMsg = extractPyodideErrorLine(r.mensaje ?? "Error")
        setError(errMsg)
        if (r.linea != null) setErrorMarkerAtLine(r.linea, errMsg)
        else clearErrorMarkers()
        terminar(errMsg)
        return
      }
    } catch (e) {
      const errMsg = extractPyodideErrorLine(String(e))
      setError(errMsg)
      setErrorMarker(String(e), errMsg) // ED-4: marca la linea del traceback
      terminar(errMsg)
    } finally {
      responderLeer(null)
      setRunning(false)
    }
  }

  /**
   * "Ejecutar" de PSeInt (HU-030, C03): corre en el navegador con el
   * interprete de `@platform/pseint`. Cada `Leer` pide el dato en el momento
   * en el campo "Dato para Leer" de la consola (HU-042; antes era
   * `window.prompt`, que congelaba la pagina), y la salida llega a la consola
   * a medida que se escribe. No llama al servidor.
   */
  /**
   * Consola y `Leer` de PSeInt: los comparten Ejecutar y el paso a paso
   * (HU-032, C09: el mismo campo). `vigente` corta la salida de una sesion
   * de paso a paso que ya se detuvo.
   */
  const reiniciarConsolaPseint = () => {
    setOutput("")
    outputBufferRef.current = ""
    outputMostradoRef.current = 0
    setError(null)
    setViewingRunId(null)
    setOutputTab("consola")
    clearErrorMarkers()
  }
  const entradaSalidaPseint = (
    vigente: () => boolean = () => true,
    // HU-056: el paso a paso de Python trae el eco del dato en la salida del
    // paso (como la consola de Ejecutar), así que acá no se repite.
    { eco = true }: { eco?: boolean } = {},
  ) => {
    const escribir = (texto: string) => {
      if (!vigente()) return
      outputBufferRef.current += texto
      setOutput((prev) => `${prev}${texto}`)
    }
    const leer = async (): Promise<string> => {
      if (!vigente()) throw new Error("detenido")
      // HU-042: el dato se pide en la consola, debajo de lo que el programa
      // ya escribio. Enter lo confirma; Escape (o detener el paso a paso)
      // lo cancela.
      setViewingRunId(null)
      setOutputTab("consola")
      const valor = await new Promise<string | null>((resolve) => {
        leerPendienteRef.current?.(null)
        leerPendienteRef.current = resolve
        setDatoLeer("")
        setRotuloDato("Dato para Leer")
        setPidiendoDato(true)
      })
      if (!vigente()) throw new Error("detenido")
      if (valor === null) {
        // Cancelar corta la ejecucion (como en Python): el interprete lo
        // convierte en un error de ejecucion en la linea del `Leer`.
        escribir("[Cancelaste el pedido de dato. La ejecución se detuvo.]\n")
        outputMostradoRef.current = outputBufferRef.current.length
        throw new Error("cancelado")
      }
      // Eco del dato, como una consola real.
      if (eco) escribir(`${valor}\n`)
      outputMostradoRef.current = outputBufferRef.current.length
      return valor
    }
    return { leer, escribir }
  }

  const runCodePseint = async () => {
    cerrarPasoAPaso()
    setRunning(true)
    reiniciarConsolaPseint()
    const started = performance.now()
    const { leer, escribir } = entradaSalidaPseint()
    try {
      const r = await ejecutarPseint(code, { leer, escribir, perfil: PERFIL_PLATAFORMA })
      const elapsed = performance.now() - started
      const errMsg = errorDePseint(r)
      if (errMsg && r.error) {
        setError(errMsg)
        setErrorMarkerAtLine(r.error.linea, r.error.mensaje)
      }
      pushRunHistory(errMsg === null, elapsed, outputBufferRef.current, errMsg)
      onCodeExecuted?.({
        code,
        output: outputBufferRef.current,
        error: errMsg,
        durationMs: elapsed,
        runtime: RUNTIME_PSEINT,
      })
    } finally {
      setRunning(false)
    }
  }

  /**
   * "Probar" de PSeInt (HU-030, C05): corre los casos visibles en el navegador
   * con la entrada por adelantado, y compara con `salidaCoincide`, la misma
   * normalizacion que usan Python y el servidor. Como en Python, el conteo lo
   * emite el frontend via `onTestsRun`.
   */
  /**
   * HU-032: paso a paso con prueba de escritorio. Corre en el navegador con
   * el mismo interprete que Ejecutar, pero NO avisa `onCodeExecuted` ni
   * `onTestsRun` (N03): no entra a los datos del estudio.
   */
  const cerrarPasoAPaso = () => {
    sesionPasoRef.current = null
    setSesionPaso(null)
    responderLeer(null)
  }

  const mostrarFinPasoAPaso = (estado: EstadoDepuracion) => {
    const r = estado.resultado
    const errMsg = r ? errorDePseint(r) : null
    if (errMsg && r?.error) {
      setError(errMsg)
      setErrorMarkerAtLine(r.error.linea, r.error.mensaje)
    }
  }

  const iniciarPasoAPaso = () => {
    if (running || testing || sesionPasoRef.current) return
    reiniciarConsolaPseint()
    contadorSesionesRef.current += 1
    const id = contadorSesionesRef.current
    const { leer, escribir } = entradaSalidaPseint(() => sesionPasoRef.current?.id === id)
    const r = crearDepurador(code, {
      leer,
      escribir,
      maxPasos: MAX_PASOS_PASO_A_PASO,
      perfil: PERFIL_PLATAFORMA,
    })
    if (!r.ok) {
      // N02: con un error de sintaxis no arranca y dice la linea.
      setError(`Línea ${r.error.linea}: ${r.error.mensaje}`)
      setErrorMarkerAtLine(r.error.linea, r.error.mensaje)
      return
    }
    const sesion: SesionPasoAPaso = {
      id,
      depurador: r.depurador,
      estado: r.depurador.estado(),
      filas: [],
    }
    sesionPasoRef.current = sesion
    setSesionPaso(sesion)
    if (sesion.estado.terminado) mostrarFinPasoAPaso(sesion.estado)
  }

  /**
   * HU-056: paso a paso de Python con la misma UI que PSeInt. El trazador
   * corre el programa entero en Pyodide y el depurador recorre la traza; un
   * `input()` pide el dato en su paso, en el campo "Dato para Leer", y se
   * vuelve a trazar con ese dato. Tampoco avisa al CTR.
   */
  const iniciandoPasoPythonRef = useRef(false)
  const iniciarPasoAPasoPython = async () => {
    const py = pyodideRef.current
    if (!py || running || testing || sesionPasoRef.current || iniciandoPasoPythonRef.current) return
    iniciandoPasoPythonRef.current = true
    reiniciarConsolaPseint()
    contadorSesionesRef.current += 1
    const id = contadorSesionesRef.current
    const codigoSesion = code
    const { leer, escribir } = entradaSalidaPseint(() => sesionPasoRef.current?.id === id, {
      eco: false,
    })
    const trazar = async (entradas: string[]): Promise<TrazaPython> => {
      py.globals.set("__tutor_paso_codigo", codigoSesion)
      py.globals.set("__tutor_paso_entradas", JSON.stringify(entradas))
      py.globals.set("__tutor_paso_max", MAX_PASOS_PYTHON)
      const crudo = await py.runPythonAsync(
        "__tutor_trazar(__tutor_paso_codigo, __tutor_paso_entradas, __tutor_paso_max)",
      )
      return JSON.parse(String(crudo)) as TrazaPython
    }
    try {
      const r = await crearDepuradorPython(trazar, { leer, escribir })
      // Se empezó otra cosa (otra sesión, una edición) mientras trazaba.
      if (contadorSesionesRef.current !== id) return
      if (!r.ok) {
        setError(`Línea ${r.error.linea}: ${r.error.mensaje}`)
        setErrorMarkerAtLine(r.error.linea, r.error.mensaje)
        return
      }
      const sesion: SesionPasoAPaso = {
        id,
        depurador: r.depurador,
        estado: r.depurador.estado(),
        filas: [],
      }
      sesionPasoRef.current = sesion
      setSesionPaso(sesion)
      if (sesion.estado.terminado) mostrarFinPasoAPaso(sesion.estado)
    } catch (e) {
      setError(extractPyodideErrorLine(String(e)))
    } finally {
      iniciandoPasoPythonRef.current = false
    }
  }

  const avanzarPasoAPaso = async (hastaElFinal: boolean) => {
    const sesion = sesionPasoRef.current
    if (!sesion || pasoOcupadoRef.current || sesion.estado.terminado) return
    pasoOcupadoRef.current = true
    setPasoOcupado(true)
    try {
      const estado = hastaElFinal
        ? await sesion.depurador.continuar()
        : await sesion.depurador.paso()
      // Se detuvo (o se edito el codigo) mientras corria: no se pisa nada.
      if (sesionPasoRef.current?.id !== sesion.id) return
      const nueva: SesionPasoAPaso = { ...sesion, estado, filas: [...sesion.depurador.filas()] }
      sesionPasoRef.current = nueva
      setSesionPaso(nueva)
      if (estado.terminado) mostrarFinPasoAPaso(estado)
    } finally {
      pasoOcupadoRef.current = false
      setPasoOcupado(false)
    }
  }

  // HU-032: resalta en Monaco la linea de la proxima instruccion.
  const lineaPaso = sesionPaso && !sesionPaso.estado.terminado ? sesionPaso.estado.linea : null
  useEffect(() => {
    const editor = editorRef.current
    if (!editor) return
    if (lineaPaso === null) {
      decoracionesPasoRef.current?.clear()
      return
    }
    if (!decoracionesPasoRef.current) {
      decoracionesPasoRef.current = editor.createDecorationsCollection()
    }
    decoracionesPasoRef.current.set([
      {
        range: {
          startLineNumber: lineaPaso,
          startColumn: 1,
          endLineNumber: lineaPaso,
          endColumn: 1,
        },
        options: {
          isWholeLine: true,
          className: "pseint-linea-actual",
          linesDecorationsClassName: "pseint-linea-actual-margen",
        },
      },
    ])
    editor.revealLineInCenterIfOutsideViewport(lineaPaso)
  }, [lineaPaso])

  const runTestsPseint = async () => {
    cerrarPasoAPaso()
    setTesting(true)
    setOutputTab("pruebas")
    clearErrorMarkers()
    const started = performance.now()
    try {
      const resultados: TestCaseResult[] = []
      for (const tc of publicTestCases) {
        const tipoEjecutable = (tc.type ?? "stdin_stdout") === "stdin_stdout"
        const r = tipoEjecutable
          ? await ejecutarPseintConEntrada(code, tc.code ?? "", { perfil: PERFIL_PLATAFORMA })
          : null
        const errMsg = r
          ? errorDePseint(r)
          : "Este tipo de caso no se puede correr en PSeInt: solo entrada y salida."
        if (r?.estado === "error_sintaxis" && r.error) {
          setErrorMarkerAtLine(r.error.linea, r.error.mensaje)
        }
        resultados.push({
          id: tc.id ?? null,
          name: tc.name ?? null,
          type: "stdin_stdout",
          passed:
            r !== null &&
            errMsg === null &&
            salidaCoincide(r.salida, tc.expected ?? null, {
              ignorarTildes: tc.ignorar_tildes === true,
            }),
          expected: tc.expected ?? null,
          actual: r?.salida ?? "",
          comparacion: r?.salida ?? "",
          stdin: tc.code ?? "",
          error: errMsg,
          ignorar_tildes: tc.ignorar_tildes === true,
        })
      }
      setTestResults(resultados)
      const durationMs = performance.now() - started
      onTestsRunRef.current?.({ ...contarTests(resultados), durationMs })
    } finally {
      setTesting(false)
    }
  }

  /** "Probar" para lenguajes remotos: los casos los corre el execution-service.
   *
   * NO llama a `onTestsRun`, y eso es a proposito: el evento `tests_ejecutados`
   * lo emite el BACKEND (ver `tutor_client.py` del execution-service). Si lo
   * emitieran los dos, cada corrida de Java dejaria el evento duplicado en la
   * cadena del CTR.
   *
   * El reparto queda asi:
   *   - Python (Pyodide, local): emite el frontend — el backend no ve la corrida.
   *   - Java (remoto): emite el backend — es quien corrio los casos y el unico
   *     que sabe cuales eran ocultos.
   */
  const runTestsRemoto = async () => {
    if (!ejercicioId) return
    setTesting(true)
    setOutputTab("pruebas")
    clearErrorMarkers()
    setError(null)
    try {
      const result = await runRemote({
        ejercicioId,
        sourceCode: code,
        getToken,
        ...(episodeId ? { episodeId } : {}),
        ...(comisionId ? { comisionId } : {}),
        onStateChange: (state) => {
          setRemoteWait(
            state === "queued"
              ? "En cola en el servidor..."
              : "Compilando y corriendo las pruebas en el servidor...",
          )
        },
      })
      setTestResults(
        result.cases.map((c) => ({
          id: c.id,
          name: c.name,
          // El backend tipa `type` como string libre; el panel solo entiende
          // estos dos. `pytest_assert` no aplica a Java, asi que el fallback
          // razonable es el otro.
          type: c.type === "pytest_assert" ? ("pytest_assert" as const) : ("stdin_stdout" as const),
          // Solo `pass` es aprobado. `error` (no compila, timeout, crash) NO es
          // aprobado — el mismo criterio que `RunResult.failed` aplica del lado
          // del servidor.
          passed: c.status === "pass",
          expected: c.expected ?? null,
          actual: c.got ?? "",
          // Mismo valor que `actual`, y NO la cadena vacia: en Java el prompt
          // del input es un `System.out.print` comun, indistinguible de
          // cualquier otra salida (ver el comentario en docker_runner.py), asi
          // que no hay nada que separar y lo que se compara ES el stdout crudo.
          //
          // Hoy esta rama no llama a `resolverVeredictosPython` —el veredicto
          // lo trae el servidor en `c.status`— asi que el campo no se lee. Por
          // eso mismo un `""` aca no rompe nada HOY y rompe todo el dia que
          // alguien rutee Java por el resolvedor: cada caso compararia contra
          // vacio y fallaria. El valor honesto es el stdout.
          comparacion: c.got ?? "",
          stdin: c.input ?? "",
          error: c.error ?? null,
        })),
      )
      // Un error de compilacion no produce casos: sin esto el alumno ve el panel
      // de pruebas vacio y sin explicacion.
      if (result.compile_output && result.cases.length === 0) {
        setError(result.compile_output)
        setOutputTab("consola")
      }
    } catch (e) {
      // Distinguir "no hay entorno / te pasaste de cuota" de "tu codigo falla"
      // es justo lo que la tarea 6.6 pide no confundir.
      setError(e instanceof Error ? e.message : "No se pudieron correr las pruebas.")
      setOutputTab("consola")
    } finally {
      setRemoteWait(null)
      setTesting(false)
    }
  }

  // F1: corre el codigo del alumno contra los test cases PUBLICOS. NO emite
  // codigo_ejecutado (eso es "Ejecutar"); notifica conteos via onTestsRun para
  // que el caller emita `tests_ejecutados`. Aislado de la terminal interactiva:
  // el runner Python captura su propia stdout.
  const runTests = async () => {
    if (!hasRuntime) {
      setError(`No hay entorno de ejecucion de ${languageLabel} todavía.`)
      setOutputTab("consola")
      return
    }
    if (running || testing || !hasTests) return
    // Igual que en "Ejecutar": `tests_ejecutados` no puede preceder al
    // `edicion_codigo` del snapshot que se esta probando.
    flushEdicionPendiente()
    // Lenguaje remoto: los casos los corre el servidor. Antes esta funcion era
    // Pyodide-only y salia en silencio — el boton quedaba habilitado (hasRuntime
    // es true para Java) y no pasaba absolutamente nada al apretarlo.
    if (isRemoto) {
      await runTestsRemoto()
      return
    }
    if (esPseint) {
      await runTestsPseint()
      return
    }
    cerrarPasoAPaso()
    if (!pyodideRef.current) return
    setTesting(true)
    setOutputTab("pruebas")
    clearErrorMarkers()
    const started = performance.now()
    try {
      pyodideRef.current.globals.set("__tutor_test_code", code)
      pyodideRef.current.globals.set(
        "__tutor_test_cases_json",
        JSON.stringify(
          publicTestCases.map((tc) => ({
            id: tc.id ?? null,
            name: tc.name ?? null,
            type: tc.type ?? "stdin_stdout",
            code: tc.code ?? "",
            expected: tc.expected ?? null,
            ignorar_tildes: tc.ignorar_tildes === true,
          })),
        ),
      )
      const raw = await pyodideRef.current.runPythonAsync(
        "__tutor_run_tests(__tutor_test_code, __tutor_test_cases_json)",
      )
      // JAVA-1: el runner Python devuelve la salida cruda y `passed: False`
      // fijo para los casos `stdin_stdout`; el veredicto real lo pone
      // `resolverVeredictosPython`. Vive en `lib/veredictoTests` y no acá
      // porque de ese veredicto sale el conteo que viaja al CTR como
      // `tests_ejecutados` — inline en este `.map()` no habia forma de
      // ejercitarlo sin montar Monaco + Pyodide, y no lo ejercitaba nadie.
      const parsed = resolverVeredictosPython(JSON.parse(String(raw)) as TestCaseResult[])
      setTestResults(parsed)
      const durationMs = performance.now() - started
      onTestsRunRef.current?.({ ...contarTests(parsed), durationMs })
    } catch (e) {
      // Fallo del runner mismo (no de un test) — lo mostramos como un unico
      // "caso" en error para no dejar al alumno sin feedback.
      setTestResults([
        {
          id: "runner",
          name: "No se pudieron correr las pruebas",
          type: "stdin_stdout",
          passed: false,
          expected: null,
          actual: "",
          comparacion: "",
          stdin: "",
          error: extractPyodideErrorLine(String(e)),
        },
      ])
    } finally {
      setTesting(false)
    }
  }

  // ED-5: restaurar la plantilla inicial (destructivo — pisa el buffer actual).
  function restoreTemplate() {
    // `plantillaRef`, no `initialCode`: ver el comentario donde se declara.
    const plantilla = plantillaRef.current
    const editor = editorRef.current
    if (editor) {
      editor.setValue(plantilla)
      editor.focus()
    }
    setCode(plantilla)
    clearErrorMarkers()
    setShowResetConfirm(false)
  }

  function changeFontSize(delta: number) {
    setFontSize((s) => Math.min(FONT_SIZE_MAX, Math.max(FONT_SIZE_MIN, s + delta)))
  }

  // Mantenemos el ref de runCode sincronizado para el shortcut Ctrl+Enter
  // registrado al mount del editor.
  useEffect(() => {
    runCodeRef.current = runCode
  })

  // Atajo platform-aware para el hint visible en el boton.
  const isMac = typeof navigator !== "undefined" && /mac/i.test(navigator.platform)
  const shortcutLabel = isMac ? "⌘↵" : "Ctrl+↵"

  // ED-7: si el alumno esta viendo una corrida vieja, mostramos SU salida; sino
  // la corrida viva (output/error del state).
  const viewingRun =
    viewingRunId != null ? (runHistory.find((r) => r.id === viewingRunId) ?? null) : null
  const consoleOutput = viewingRun ? viewingRun.output : output
  const consoleError = viewingRun ? viewingRun.error : error
  const testsPassed = testResults ? testResults.filter((r) => r.passed).length : 0
  const testsTotal = testResults ? testResults.length : 0
  const iconBtn =
    "inline-flex h-7 w-7 items-center justify-center rounded-md border border-border-soft text-muted hover:text-ink hover:bg-surface-alt disabled:opacity-40 disabled:cursor-not-allowed transition-colors"

  return (
    <div data-testid="code-editor-root" className="flex flex-col h-full min-h-0 relative">
      {/* ── Toolbar ─────────────────────────────────────────────────────── */}
      <div className="flex items-center justify-between gap-2 border-b border-border-soft px-3 py-2">
        <h2 className="text-sm font-medium text-ink shrink-0">Código</h2>
        <div className="flex items-center gap-1.5">
          {/* ED-3: tamano de fuente */}
          <div className="hidden sm:inline-flex items-center rounded-md border border-border-soft bg-surface-alt overflow-hidden">
            <button
              type="button"
              onClick={() => changeFontSize(-1)}
              disabled={fontSize <= FONT_SIZE_MIN}
              aria-label="Reducir tamano de fuente"
              title="Reducir tamano de fuente"
              className="inline-flex h-7 w-7 items-center justify-center text-muted hover:text-ink hover:bg-surface disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
            >
              <Minus className="h-3.5 w-3.5" />
            </button>
            <span className="px-1 text-[11px] font-mono tabular-nums text-muted select-none">
              {fontSize}
            </span>
            <button
              type="button"
              onClick={() => changeFontSize(1)}
              disabled={fontSize >= FONT_SIZE_MAX}
              aria-label="Aumentar tamano de fuente"
              title="Aumentar tamano de fuente"
              className="inline-flex h-7 w-7 items-center justify-center text-muted hover:text-ink hover:bg-surface disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
            >
              <Plus className="h-3.5 w-3.5" />
            </button>
          </div>

          {/* ED-5: restaurar plantilla inicial (con confirmacion) */}
          <button
            type="button"
            onClick={() => setShowResetConfirm(true)}
            disabled={loading}
            aria-label="Restaurar plantilla inicial"
            title="Restaurar plantilla inicial"
            data-testid="restore-template-button"
            className={iconBtn}
          >
            <RotateCcw className="h-3.5 w-3.5" />
          </button>

          {/* ED-1: maximizar / restaurar el editor (solo si el caller lo cablea) */}
          {onToggleMaximize && (
            <button
              type="button"
              onClick={onToggleMaximize}
              aria-pressed={isMaximized}
              aria-label={isMaximized ? "Restaurar tamano del editor" : "Maximizar editor"}
              title={isMaximized ? "Restaurar tamano del editor" : "Maximizar editor"}
              data-testid="maximize-editor-button"
              className={iconBtn}
            >
              {isMaximized ? (
                <Minimize2 className="h-3.5 w-3.5" />
              ) : (
                <Maximize2 className="h-3.5 w-3.5" />
              )}
            </button>
          )}

          <span className="mx-0.5 hidden h-5 w-px bg-border-soft sm:block" aria-hidden="true" />

          {/* Ejecucion no disponible: se dice, no se insinua. Un control que al
              accionarse no produce ningun efecto es peor que uno deshabilitado
              con motivo. */}
          {!hasRuntime && (
            <span className="text-xs text-muted" data-testid="sin-runtime-aviso">
              Ejecutar {languageLabel} todavía no está disponible. El tutor sí.
            </span>
          )}

          {/* F1: Probar mi codigo contra los test cases publicos */}
          {hasTests && (
            <button
              type="button"
              onClick={runTests}
              disabled={!hasRuntime || loading || running || testing}
              data-testid="run-tests-button"
              title={
                hasRuntime ? undefined : `No hay entorno de ejecucion de ${languageLabel} todavía`
              }
              aria-label={
                hasRuntime
                  ? "Probar mi código contra los tests del ejercicio"
                  : `Probar no disponible: no hay entorno de ejecución de ${languageLabel} todavía`
              }
              className="inline-flex items-center gap-1.5 rounded-md border border-accent-brand/40 bg-accent-brand/5 px-3 py-1.5 text-sm font-medium text-accent-brand transition-colors hover:bg-accent-brand/10 disabled:opacity-50 disabled:cursor-not-allowed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-brand/40"
            >
              {testing ? (
                <span className="inline-block h-4 w-4 rounded-full border-2 border-accent-brand/30 border-t-accent-brand motion-safe:animate-spin" />
              ) : (
                <FlaskConical className="h-4 w-4" />
              )}
              <span>{testing ? "Probando..." : "Probar"}</span>
            </button>
          )}

          {/* HU-032: paso a paso con prueba de escritorio (PSeInt y, desde
              HU-056, Python). No emite al CTR: es para entender el algoritmo,
              no una corrida. */}
          {(esPseint || usaPyodide) && !sesionPaso && (
            <button
              type="button"
              onClick={esPseint ? iniciarPasoAPaso : () => void iniciarPasoAPasoPython()}
              disabled={running || testing || (usaPyodide && loading)}
              data-testid="paso-a-paso-button"
              title="Ejecutar una instrucción por vez y ver la prueba de escritorio"
              className="inline-flex items-center gap-1.5 rounded-md border border-accent-brand/40 bg-accent-brand/5 px-3 py-1.5 text-sm font-medium text-accent-brand transition-colors hover:bg-accent-brand/10 disabled:opacity-50 disabled:cursor-not-allowed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-brand/40"
            >
              <Footprints className="h-4 w-4" aria-hidden="true" />
              <span>Paso a paso</span>
            </button>
          )}

          {/* Ejecutar (corrida interactiva — emite codigo_ejecutado) */}
          <button
            type="button"
            onClick={runCode}
            disabled={!puedeEjecutar || loading || running || testing}
            data-tour="ejecutar-codigo"
            aria-keyshortcuts="Control+Enter Meta+Enter"
            title={
              !hasRuntime
                ? `No hay entorno de ejecucion de ${languageLabel} todavía`
                : puedeEjecutar
                  ? undefined
                  : "Este ejercicio todavía no tiene casos de prueba"
            }
            aria-label={
              !hasRuntime
                ? `Ejecutar no disponible: no hay entorno de ejecución de ${languageLabel} todavía`
                : !puedeEjecutar
                  ? "Ejecutar no disponible: este ejercicio todavía no tiene casos de prueba"
                  : running
                    ? `Ejecutando código ${languageLabel}`
                    : `Ejecutar código ${languageLabel}`
            }
            className="inline-flex items-center gap-2 px-4 py-2 text-sm font-semibold rounded-md bg-emerald-600 hover:bg-emerald-700 disabled:bg-border-strong disabled:cursor-not-allowed text-white shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 focus-visible:ring-offset-1"
          >
            {/* Icono Play SVG inline (evita dep extra para este botón). */}
            {loading || running ? (
              <svg
                aria-hidden="true"
                className="h-4 w-4 animate-spin"
                viewBox="0 0 24 24"
                fill="none"
                xmlns="http://www.w3.org/2000/svg"
              >
                <circle
                  cx="12"
                  cy="12"
                  r="10"
                  stroke="currentColor"
                  strokeWidth="3"
                  strokeOpacity="0.25"
                />
                <path
                  d="M22 12a10 10 0 0 0-10-10"
                  stroke="currentColor"
                  strokeWidth="3"
                  strokeLinecap="round"
                />
              </svg>
            ) : (
              <svg
                aria-hidden="true"
                className="h-4 w-4"
                viewBox="0 0 24 24"
                fill="currentColor"
                xmlns="http://www.w3.org/2000/svg"
              >
                <path d="M8 5v14l11-7L8 5z" />
              </svg>
            )}
            <span>
              {loading
                ? `Cargando Python... (${loadSeconds}s)`
                : running
                  ? "Ejecutando..."
                  : "Ejecutar"}
            </span>
            {!loading && !running && (
              <kbd className="hidden sm:inline-flex items-center rounded border border-white/30 bg-white/10 px-1.5 py-0.5 text-[11px] font-mono font-medium leading-none">
                {shortcutLabel}
              </kbd>
            )}
          </button>
        </div>
      </div>

      {/* HU-107: presenta el Paso a paso la primera vez. Va en su propia
          línea debajo de la barra (no flota encima) para no tapar ningún
          botón; mientras corre el paso a paso le deja el lugar a su barra. */}
      {(esPseint || usaPyodide) && !avisoPasoVisto && !sesionPaso && (
        <div
          data-testid="aviso-paso-a-paso"
          className="flex items-center gap-2 border-b border-border-soft bg-accent-brand/5 px-3 py-1.5 text-xs text-body"
        >
          <Footprints className="h-3.5 w-3.5 shrink-0 text-accent-brand" aria-hidden="true" />
          <p className="mr-auto">
            <span className="font-medium text-ink">Paso a paso</span> corre tu algoritmo de a una
            instrucción y arma la prueba de escritorio con el valor de cada variable.
          </p>
          <button
            type="button"
            onClick={cerrarAvisoPasoAPaso}
            className="shrink-0 rounded-md border border-border-soft bg-surface px-2.5 py-1 text-xs font-medium text-ink transition-colors hover:bg-surface-alt focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-brand/40"
          >
            Entendido
          </button>
        </div>
      )}

      {/* HU-032: controles del paso a paso, debajo de la barra del editor. */}
      {sesionPaso && (
        <BarraPasoAPaso
          estado={sesionPaso.estado}
          ocupado={pasoOcupado}
          onPaso={() => void avanzarPasoAPaso(false)}
          onContinuar={() => void avanzarPasoAPaso(true)}
          onDetener={cerrarPasoAPaso}
        />
      )}

      {/* Toast naranja cuando se intenta usar el clipboard (auto-oculta en 4s). */}
      {clipboardWarning && (
        <div
          role="alert"
          data-testid="clipboard-blocked-toast"
          className="absolute top-12 left-1/2 -translate-x-1/2 z-20 bg-amber-500 text-amber-950 px-4 py-2 rounded-lg shadow-lg text-sm font-medium border border-amber-700"
        >
          🚫 {clipboardWarning}
        </div>
      )}

      {/* ED-6: editor + salida como panel vertical redimensionable real. */}
      <Group
        orientation="vertical"
        className="flex-1 min-h-0"
        defaultLayout={savedOutputPanelLayout}
        onLayoutChanged={handleOutputPanelLayoutChanged}
      >
        <Panel
          id="editor-code"
          defaultSize={62}
          minSize={25}
          className="flex flex-col min-h-0"
          // `react-resizable-panels` le pone a este div un `overflow: "auto"`
          // inline por default — una clase de Tailwind no le gana a eso. Este
          // `style` se mergea DESPUES en el mismo componente, es la unica via
          // que lo pisa. Sin esto, Monaco (que no recorta solo) puede volver
          // a taparle el manubrio al divisor pase lo que pase con el redondeo
          // de alturas.
          style={{ overflow: "hidden" }}
        >
          {/* El testid es el unico asidero para observar los listeners de
              clipboard desde un test: son los que impiden que el codigo
              llegue al portapapeles del SO. */}
          <div
            ref={editorContainerRef}
            data-testid="code-editor-container"
            className="flex-1 min-h-[140px]"
          />
          {esPseint && errorVivo && (
            <output
              data-testid="sintaxis-en-vivo"
              className="flex items-start gap-2 border-t border-border bg-danger-soft px-3 py-2 text-xs text-danger"
            >
              <span aria-hidden="true">⚠</span>
              <span>
                <b className="font-semibold">Línea {errorVivo.linea}:</b> {errorVivo.mensaje}
                <span className="mt-0.5 block text-muted">
                  Se revisa mientras escribís. Podés Ejecutar igual.
                </span>
              </span>
            </output>
          )}
        </Panel>

        {/* Manubrio del divisor editor/salida. Area de agarre mas alta que el
            grip visible (h-3 vs h-1) para que el cursor row-resize aparezca
            con margen real y no justo sobre una linea de 2px — mismo
            problema, resuelto igual, que el area de 8px que ya usan los
            divisores laterales (EpisodePage, consigna/tutor). El grip en
            reposo usa `border-strong` (no `border-soft`, que sobre fondo
            claro es casi invisible) para que se vea SIN necesitar hover. */}
        <Separator
          aria-label="Redimensionar el panel de salida"
          className="group relative my-0.5 flex h-3 items-center justify-center cursor-row-resize focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-brand/40"
        >
          <span className="block h-1 w-14 rounded-full bg-border-strong transition-colors group-hover:bg-accent-brand group-focus-visible:bg-accent-brand group-data-[resize-handle-active]:bg-accent-brand" />
        </Separator>

        <Panel
          id="editor-output"
          defaultSize={38}
          minSize={14}
          className="flex flex-col min-h-0 bg-ink"
        >
          {/* Header del panel de salida: pestanas + historial de corridas */}
          <div className="flex items-center gap-2 px-3 py-1.5 border-b border-white/5">
            <div
              role="tablist"
              aria-label="Vista de salida"
              className="inline-flex items-center gap-0.5 rounded-md bg-white/5 p-0.5"
            >
              <button
                type="button"
                role="tab"
                aria-selected={outputTab === "consola"}
                onClick={() => setOutputTab("consola")}
                className={`rounded px-2.5 py-1 text-[11px] font-semibold uppercase tracking-wider transition-colors ${
                  outputTab === "consola"
                    ? "bg-white/10 text-surface"
                    : "text-muted hover:text-surface"
                }`}
              >
                Salida
              </button>
              {hasTests && (
                <button
                  type="button"
                  role="tab"
                  aria-selected={outputTab === "pruebas"}
                  onClick={() => setOutputTab("pruebas")}
                  data-testid="tests-tab"
                  className={`inline-flex items-center gap-1.5 rounded px-2.5 py-1 text-[11px] font-semibold uppercase tracking-wider transition-colors ${
                    outputTab === "pruebas"
                      ? "bg-white/10 text-surface"
                      : "text-muted hover:text-surface"
                  }`}
                >
                  Pruebas
                  {testResults && (
                    <span
                      className={`inline-flex items-center rounded-full px-1.5 py-px text-[10px] font-bold tabular-nums ${
                        testsPassed === testsTotal
                          ? "bg-emerald-500/20 text-emerald-300"
                          : "bg-danger/20 text-danger"
                      }`}
                    >
                      {testsPassed}/{testsTotal}
                    </span>
                  )}
                </button>
              )}
              {esPseint && (
                <button
                  type="button"
                  role="tab"
                  aria-selected={outputTab === "diagrama"}
                  onClick={() => setOutputTab("diagrama")}
                  data-testid="diagrama-tab"
                  className={`rounded px-2.5 py-1 text-[11px] font-semibold uppercase tracking-wider transition-colors ${
                    outputTab === "diagrama"
                      ? "bg-white/10 text-surface"
                      : "text-muted hover:text-surface"
                  }`}
                >
                  Diagrama
                </button>
              )}
            </div>

            {/* HU-107: el panel de salida es bajo; el diagrama se abre en grande. */}
            {outputTab === "diagrama" && diagramaFuente !== null && (
              <button
                type="button"
                onClick={() => setDiagramaGrande(true)}
                data-testid="diagrama-ver-en-grande"
                className="ml-auto inline-flex items-center gap-1.5 rounded px-2 py-1 text-[11px] font-semibold text-muted transition-colors hover:bg-white/10 hover:text-surface focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-brand/40"
              >
                <Maximize2 className="h-3.5 w-3.5" aria-hidden="true" />
                Ver en grande
              </button>
            )}

            {/* ED-7: historial de corridas (solo en la pestana Salida) */}
            {outputTab === "consola" && runHistory.length > 0 && (
              <div className="ml-auto flex items-center gap-1 overflow-x-auto">
                <span className="shrink-0 text-[10px] uppercase tracking-wider text-muted-soft">
                  Historial
                </span>
                {runHistory.map((h) => {
                  const active = viewingRunId === h.id
                  return (
                    <button
                      key={h.id}
                      type="button"
                      onClick={() => setViewingRunId((cur) => (cur === h.id ? null : h.id))}
                      title={`Corrida ${h.id} · ${h.ok ? "sin error" : "con error"} · ${Math.round(h.durationMs)} ms`}
                      className={`shrink-0 inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-mono text-[10px] tabular-nums transition-colors ${
                        active
                          ? "bg-accent-brand text-white"
                          : h.ok
                            ? "bg-emerald-500/15 text-emerald-300 hover:bg-emerald-500/25"
                            : "bg-danger/15 text-danger hover:bg-danger/25"
                      }`}
                    >
                      {h.ok ? "✓" : "✗"}
                      {h.id}
                    </button>
                  )
                })}
              </div>
            )}
          </div>

          {/* Entrada del programa — solo en lenguajes remotos.
              En Python el `input()` pide el dato en la consola durante la
              corrida (HU-083); acá
              el contenedor no tiene canal de vuelta, asi que los datos se
              escriben ANTES. Se muestra siempre (no detras de un toggle) para
              que el alumno cuyo `Scanner` "no le pregunta nada" encuentre por
              que sin tener que adivinar. */}
          {isRemoto && outputTab === "consola" && (
            <div className="border-b border-white/10 px-4 py-2">
              <label
                htmlFor="stdin-libre"
                className="mb-1 block text-[10px] uppercase tracking-wider text-muted-soft"
              >
                Entrada del programa
              </label>
              <textarea
                id="stdin-libre"
                value={stdinLibre}
                onChange={(e) => setStdinLibre(e.target.value)}
                rows={2}
                spellCheck={false}
                placeholder={
                  "Un dato por linea, en el orden en que tu programa los lee.\nSe manda entero al apretar Ejecutar."
                }
                className="w-full resize-y rounded border border-white/10 bg-black/30 px-2 py-1 font-mono text-xs leading-relaxed text-surface placeholder:text-muted-soft focus:border-white/30 focus:outline-none"
              />
            </div>
          )}

          {/* Cuerpo del panel */}
          <div ref={cuerpoSalidaRef} className="flex-1 min-h-0 overflow-auto">
            {outputTab === "consola" ? (
              // `status` + `aria-live` para que un error de ejecucion (o el aviso
              // de que el lenguaje no tiene runtime) se anuncie solo. Antes habia
              // que navegar hasta acá para enterarse de que algo fallo.
              <output
                aria-live="polite"
                aria-atomic="false"
                className="block p-4 font-mono text-sm leading-relaxed text-surface"
              >
                {viewingRun && (
                  <div className="mb-2 flex items-center gap-2 text-[11px] text-muted">
                    <span>Viendo la corrida {viewingRun.id} (historial).</span>
                    <button
                      type="button"
                      onClick={() => setViewingRunId(null)}
                      className="rounded bg-white/10 px-1.5 py-0.5 font-sans font-medium text-surface hover:bg-white/20"
                    >
                      Ver corrida actual
                    </button>
                  </div>
                )}
                {/* Espera de la corrida remota. La local no lo necesita: es
                    instantanea salvo la carga inicial de Pyodide. */}
                {remoteWait && (
                  <div className="flex items-center gap-2 text-muted">
                    <span className="inline-block h-3 w-3 shrink-0 rounded-full border-2 border-muted/30 border-t-muted motion-safe:animate-spin" />
                    <span>{remoteWait}</span>
                  </div>
                )}
                {sesionPaso && !viewingRun && <PruebaDeEscritorio filas={sesionPaso.filas} />}
                {consoleOutput && <pre className="whitespace-pre-wrap">{consoleOutput}</pre>}
                {pidiendoDato && (
                  <input
                    ref={campoLeerRef}
                    type="text"
                    aria-label={rotuloDato}
                    placeholder="Escribí el dato y apretá Enter"
                    value={datoLeer}
                    onChange={(e) => setDatoLeer(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        e.preventDefault()
                        responderLeer(datoLeer)
                      } else if (e.key === "Escape") {
                        e.preventDefault()
                        responderLeer(null)
                      }
                    }}
                    className="mt-1 w-full max-w-md rounded border border-white/20 bg-white/5 px-2 py-1 font-mono text-sm text-surface placeholder:text-muted focus:outline-none focus-visible:ring-2 focus-visible:ring-accent-brand/40"
                  />
                )}
                {consoleError && (
                  <pre className="whitespace-pre-wrap text-danger">{consoleError}</pre>
                )}
                {!consoleOutput && !consoleError && !running && !sesionPaso && (
                  <span className="text-muted">
                    {!hasRuntime
                      ? `Todavía no hay entorno de ejecución de ${languageLabel}. Podés escribir código y trabajarlo con el tutor: tus ediciones se registran igual.`
                      : loading
                        ? `Cargando runtime Python en el navegador (primera vez ~6 MB)... (${loadSeconds}s)`
                        : isRemoto
                          ? `Ejecutá tu código (${shortcutLabel}). Se compila y corre en el servidor, así que tarda unos segundos cada vez.`
                          : `Ejecutá tu código (${shortcutLabel}) para ver el output acá.`}
                  </span>
                )}
              </output>
            ) : outputTab === "diagrama" ? (
              <PanelDiagrama fuente={diagramaFuente} error={diagramaError} />
            ) : (
              <TestResultsView results={testResults} testing={testing} />
            )}
          </div>
        </Panel>
      </Group>

      {/* HU-107: el mismo diagrama, con el alto de la pantalla. */}
      {esPseint && (
        <Modal
          isOpen={diagramaGrande}
          onClose={() => setDiagramaGrande(false)}
          title="Diagrama de flujo"
          size="xl"
          variant="light"
        >
          <PanelDiagrama fuente={diagramaFuente} error={diagramaError} />
        </Modal>
      )}

      {/* ED-5: confirmacion de restauracion de plantilla (destructivo) */}
      <Modal
        isOpen={showResetConfirm}
        onClose={() => setShowResetConfirm(false)}
        title="Restaurar plantilla inicial"
        size="sm"
        variant="light"
      >
        <p className="text-sm text-body leading-relaxed">
          Esto reemplaza tu código actual por la plantilla inicial del ejercicio. Vas a perder lo
          que escribiste en el editor. ¿Seguro?
        </p>
        <div className="mt-5 flex justify-end gap-2">
          <button
            type="button"
            onClick={() => setShowResetConfirm(false)}
            className="rounded-md border border-border px-3 py-2 text-sm font-medium text-body transition-colors hover:bg-surface-alt"
          >
            Cancelar
          </button>
          <button
            type="button"
            onClick={restoreTemplate}
            data-testid="confirm-restore-template"
            className="rounded-md bg-danger px-3 py-2 text-sm font-semibold text-white transition-colors hover:bg-danger/90"
          >
            Restaurar
          </button>
        </div>
      </Modal>
    </div>
  )
}

/**
 * HU-031: pestana Diagrama del editor PSeInt. El diagrama va sobre la
 * superficie clara (igual que en la consigna) aunque el panel sea oscuro.
 */
function PanelDiagrama({
  fuente,
  error,
}: {
  fuente: string | null
  error: ErrorPseint | null
}): ReactNode {
  return (
    <div className="space-y-2 p-3">
      {error && (
        <output
          aria-live="polite"
          className="block rounded border border-danger/30 bg-danger/10 px-3 py-2 text-sm text-danger"
        >
          <span className="font-semibold">Línea {error.linea}:</span> {error.mensaje}
          {fuente !== null && (
            <span className="block text-xs text-muted">
              Se muestra el último diagrama sin errores.
            </span>
          )}
        </output>
      )}
      {fuente !== null ? (
        <DiagramaFlujo fuente={fuente} />
      ) : (
        !error && (
          <div className="text-sm text-muted">Escribí tu algoritmo para ver su diagrama.</div>
        )
      )}
    </div>
  )
}

/**
 * F1: render de los resultados por caso de la corrida de tests. Muestra, por
 * cada caso publico: pasa/falla, entrada (stdin), esperado vs obtenido
 * (stdin_stdout) o el error de la comprobacion (pytest_assert).
 */
function TestResultsView({
  results,
  testing,
}: {
  results: TestCaseResult[] | null
  testing: boolean
}): ReactNode {
  if (testing && !results) {
    return <div className="p-4 text-sm text-muted">Corriendo las pruebas de tu código...</div>
  }
  if (!results) {
    return (
      <div className="p-4 text-sm text-muted">
        Tocá <span className="font-medium text-surface">Probar</span> para correr tu código contra
        los casos de prueba del ejercicio.
      </div>
    )
  }
  const passed = results.filter((r) => r.passed).length
  const total = results.length
  const allPassed = passed === total
  return (
    <div className="p-3">
      <div
        className={`mb-3 rounded-lg border px-3 py-2 text-sm font-medium ${
          allPassed
            ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
            : "border-danger/30 bg-danger/10 text-danger"
        }`}
      >
        {allPassed
          ? `Pasan las ${total} pruebas públicas. Tu docente corrige con casos adicionales.`
          : `Pasan ${passed} de ${total} pruebas públicas.`}
      </div>
      <ul className="space-y-2">
        {results.map((r, i) => (
          <TestResultCard key={r.id ?? `test-${i}`} result={r} index={i} />
        ))}
      </ul>
    </div>
  )
}

function TestResultCard({ result, index }: { result: TestCaseResult; index: number }): ReactNode {
  const r = result
  // HU-009 C11 + HU-084: si falla y hubo salida, se explica en palabras
  // simples qué es distinto («pusiste «h» minúscula y va «H» mayúscula»). Los
  // códigos U+ quedan sólo para lo que se ve igual («º» contra «°»). Sin
  // salida, ya lo dice "tu programa no imprimio nada".
  const comparable = r.type === "stdin_stdout" && !r.passed && r.comparacion !== ""
  // ignorar-tildes-en-tests: con la opcion prendida, la diferencia se busca sin
  // tildes (no se señala una tilde que el corrector perdona).
  const diferencia = comparable
    ? r.ignorar_tildes === true
      ? explicarDiferenciaSinTildes(r.expected ?? "", r.comparacion)
      : explicarDiferencia(r.expected ?? "", r.comparacion)
    : null
  const soloTildes = muestraAvisoSoloTildes(r)
  return (
    <li
      data-testid="test-result-card"
      data-passed={r.passed}
      className={`rounded-lg border p-3 ${
        r.passed ? "border-emerald-500/20 bg-emerald-500/5" : "border-danger/25 bg-danger/5"
      }`}
    >
      <div className="flex items-center gap-2">
        <span
          aria-hidden="true"
          className={`inline-flex h-5 w-5 items-center justify-center rounded-full text-xs font-bold ${
            r.passed ? "bg-emerald-500/25 text-emerald-300" : "bg-danger/25 text-danger"
          }`}
        >
          {r.passed ? "✓" : "✗"}
        </span>
        <span className="text-sm font-medium text-surface">{r.name ?? `Caso ${index + 1}`}</span>
        <span
          className={`ml-auto rounded-full px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider ${
            r.passed ? "bg-emerald-500/20 text-emerald-300" : "bg-danger/20 text-danger"
          }`}
        >
          {r.passed ? "Pasa" : "Falla"}
        </span>
      </div>

      {/* Detalle: solo lo mostramos si falla o si es stdin_stdout (util ver el
          esperado). Los datos son PUBLICOS (el backend nunca manda ocultos). */}
      {!r.passed && r.error && (
        <p className="mt-2 font-mono text-xs leading-relaxed text-danger">{r.error}</p>
      )}
      {r.type === "stdin_stdout" && (!r.passed || r.stdin) && (
        <dl className="mt-2 space-y-1.5 text-xs">
          {r.stdin.trim() !== "" && <TestKV label="Entrada" value={r.stdin} />}
          <TestKV label="Esperado" value={r.expected ?? ""} tone="expected" />
          {/* "Obtenido" muestra lo que SE COMPARO (`comparacion`), no lo que
              se vio en pantalla (`actual`). Antes mostraba `actual`, y cuando
              el ejercicio usa `input()` los dos difieren: el panel exhibia el
              prompt mientras el veredicto se decidia contra otra cosa.

              El caso real que lo destapo (2026-10-02): un alumno con el
              `input()` puesto pero sin el `print()` veia
              `Obtenido: "Ingrese su edad:"` contra
              `Esperado: "Desaprobado"` — y concluyo, razonablemente, que el
              sistema estaba roto. Lo que se comparo era la cadena vacia. */}
          {!r.passed && (
            <TestKV
              label="Obtenido"
              value={r.comparacion}
              tone="actual"
              vacio="tu programa no imprimió nada"
            />
          )}
          {/* La pantalla, SOLO cuando difiere de lo comparado — o sea cuando
              hubo un prompt de `input()`. Mostrarla siempre seria ruido; no
              mostrarla nunca deja al alumno sin entender por que ve una cosa
              al ejecutar y otra acá. */}
          {!r.passed && r.actual !== r.comparacion && (
            <TestKV label="En pantalla" value={r.actual} nota="el texto de input() no se compara" />
          )}
          {diferencia && (
            <div className="grid grid-cols-[88px_1fr] gap-2" data-testid="primer-diferencia">
              <dt className="text-[10px] uppercase tracking-wider text-muted-soft pt-0.5">
                Diferencia
              </dt>
              <dd className="min-w-0 break-words text-amber-300">{diferencia}</dd>
            </div>
          )}
        </dl>
      )}
      {soloTildes && (
        <p
          data-testid="solo-tildes"
          className="mt-2.5 flex gap-2 rounded-md border border-accent-brand/40 bg-accent-brand/10 px-2.5 py-2 text-xs leading-relaxed text-surface"
        >
          <span
            aria-hidden="true"
            className="mt-px inline-flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-accent-brand/30 text-[10px] font-bold"
          >
            i
          </span>
          <span>
            <strong className="font-semibold">Tu salida coincide salvo por las tildes.</strong> Lo
            demás está bien: revisá las tildes (á, é, í, ó, ú, ñ) y volvé a probar.
          </span>
        </p>
      )}
    </li>
  )
}

function TestKV({
  label,
  value,
  tone,
  vacio,
  nota,
}: {
  label: string
  value: string
  tone?: "expected" | "actual"
  /** Que decir cuando `value` es "". El default "(vacío)" no distingue "no
      imprimiste nada" de "el sistema no me trajo el dato", y en el panel de
      pruebas el alumno necesita saber cuál de las dos es. */
  vacio?: string
  /** Aclaración corta al lado del valor, para campos que se muestran pero no
      participan del veredicto. */
  nota?: string
}): ReactNode {
  const valueClass =
    tone === "expected" ? "text-emerald-300" : tone === "actual" ? "text-amber-300" : "text-surface"
  return (
    <div className="grid grid-cols-[88px_1fr] gap-2">
      <dt className="text-[10px] uppercase tracking-wider text-muted-soft pt-0.5">{label}</dt>
      <dd className={`min-w-0 whitespace-pre-wrap break-words font-mono ${valueClass}`}>
        {value === "" ? (
          <span className="text-muted-soft italic">{vacio ?? "(vacío)"}</span>
        ) : (
          value
        )}
        {nota && (
          <span className="ml-2 font-sans text-[10px] not-italic text-muted-soft">({nota})</span>
        )}
      </dd>
    </div>
  )
}

/**
 * HU-032: indicador de la proxima instruccion y controles del paso a paso.
 * La linea va en texto (no solo resaltada en el editor) para que se lea con
 * lector de pantalla y sin depender del color.
 */
function BarraPasoAPaso({
  estado,
  ocupado,
  onPaso,
  onContinuar,
  onDetener,
}: {
  estado: EstadoDepuracion
  ocupado: boolean
  onPaso: () => void
  onContinuar: () => void
  onDetener: () => void
}) {
  const terminado = estado.terminado
  const conError = terminado && estado.resultado?.estado !== "ok"
  const boton =
    "inline-flex items-center gap-1.5 rounded-md border border-border-soft bg-surface px-2.5 py-1 text-xs font-medium text-ink transition-colors hover:bg-surface-alt disabled:opacity-50 disabled:cursor-not-allowed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-brand/40"
  return (
    <div
      role="toolbar"
      aria-label="Paso a paso"
      className="flex flex-wrap items-center gap-2 border-b border-border-soft bg-accent-brand/5 px-3 py-1.5"
    >
      <p aria-live="polite" className="mr-auto text-xs text-body">
        {terminado ? (
          <span className={conError ? "font-medium text-danger" : "font-medium text-success"}>
            {conError ? "El algoritmo se detuvo con un error." : "El algoritmo terminó."}
          </span>
        ) : (
          <>
            <span className="text-muted">Próxima instrucción: </span>
            <span className="font-semibold tabular-nums text-ink">Línea {estado.linea}</span>
            <span className="text-muted"> · en {estado.ambito}</span>
          </>
        )}
      </p>
      <button
        type="button"
        onClick={onPaso}
        disabled={terminado || ocupado}
        title="Ejecutar la próxima instrucción"
        className={boton}
      >
        <StepForward className="h-3.5 w-3.5" aria-hidden="true" />
        Siguiente paso
      </button>
      <button
        type="button"
        onClick={onContinuar}
        disabled={terminado || ocupado}
        title="Ejecutar hasta el final"
        className={boton}
      >
        <FastForward className="h-3.5 w-3.5" aria-hidden="true" />
        Continuar
      </button>
      <button type="button" onClick={onDetener} className={boton}>
        <Square className="h-3.5 w-3.5" aria-hidden="true" />
        {terminado ? "Cerrar paso a paso" : "Detener"}
      </button>
    </div>
  )
}

/** Filas de la prueba de escritorio que se muestran (las ultimas). */
const FILAS_VISIBLES = 500

/**
 * HU-032: la prueba de escritorio como tabla. Una columna por variable (en el
 * orden en que aparecieron) y una fila por paso, con los valores DESPUES del
 * paso y lo que escribio. Todas las celdas son `td` para que los encabezados
 * de columna se lean alineados con sus valores.
 */
function PruebaDeEscritorio({ filas }: { filas: FilaPrueba[] }) {
  const variables: string[] = []
  const vistas = new Set<string>()
  for (const f of filas) {
    for (const nombre of Object.keys(f.valores)) {
      if (!vistas.has(nombre)) {
        vistas.add(nombre)
        variables.push(nombre)
      }
    }
  }
  const ambitos = new Set(filas.map((f) => f.ambito))
  const conAmbito = ambitos.size > 1
  const visibles = filas.length > FILAS_VISIBLES ? filas.slice(-FILAS_VISIBLES) : filas
  const ultimaRef = useRef<HTMLTableRowElement | null>(null)
  const cantidad = filas.length
  useEffect(() => {
    if (cantidad > 0) ultimaRef.current?.scrollIntoView?.({ block: "nearest" })
  }, [cantidad])
  const thBase = "sticky top-0 bg-ink px-2 py-1 text-left font-semibold text-muted-soft"
  const th = `${thBase} text-[10px] uppercase tracking-wider`
  // Los nombres de variable se ven tal cual los escribio el alumno.
  const thVariable = `${thBase} text-[11px] font-mono`
  return (
    <div className="mb-3 max-h-64 overflow-auto rounded border border-white/10">
      <table aria-label="Prueba de escritorio" className="w-full border-collapse font-mono text-xs">
        <thead>
          <tr className="border-b border-white/10">
            <th scope="col" className={th}>
              Paso
            </th>
            <th scope="col" className={th}>
              Línea
            </th>
            {conAmbito && (
              <th scope="col" className={th}>
                Ámbito
              </th>
            )}
            {variables.map((v) => (
              <th key={v} scope="col" className={thVariable}>
                {v}
              </th>
            ))}
            <th scope="col" className={th}>
              Salida
            </th>
          </tr>
        </thead>
        <tbody>
          {filas.length === 0 && (
            <tr>
              <td colSpan={variables.length + (conAmbito ? 4 : 3)} className="px-2 py-2 text-muted">
                Tocá «Siguiente paso»: cada fila muestra cómo quedan las variables después de una
                instrucción.
              </td>
            </tr>
          )}
          {visibles.map((f, i) => (
            <tr
              key={f.paso}
              ref={i === visibles.length - 1 ? ultimaRef : undefined}
              className="border-b border-white/5 text-surface"
            >
              <td className="px-2 py-0.5 tabular-nums text-muted">{f.paso}</td>
              <td className="px-2 py-0.5 tabular-nums text-muted">{f.linea}</td>
              {conAmbito && <td className="px-2 py-0.5 text-muted">{f.ambito}</td>}
              {variables.map((v) => (
                <td key={v} className="px-2 py-0.5 tabular-nums">
                  {f.valores[v] ?? ""}
                </td>
              ))}
              <td className="whitespace-pre-wrap px-2 py-0.5">{f.salida.replace(/\n$/, "")}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {filas.length > FILAS_VISIBLES && (
        <p className="px-2 py-1 text-[11px] text-muted">
          Se muestran los últimos {FILAS_VISIBLES} pasos de {filas.length}.
        </p>
      )}
    </div>
  )
}
