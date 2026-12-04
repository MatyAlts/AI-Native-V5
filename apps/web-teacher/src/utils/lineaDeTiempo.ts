/**
 * HU-075 (C06, C09, C10): la línea de tiempo de un episodio contada en
 * palabras para el docente, a partir de los eventos del CTR que ya devuelve
 * `GET /api/v1/audit/episodes/{id}`.
 *
 * Funciones puras: la vista solo dibuja lo que salga de acá.
 *
 * Tramos (C10): cada evento «se queda» con el tiempo que pasa hasta el
 * siguiente, y ese tiempo se suma al tramo de su tipo. Es la misma unidad con
 * la que el etiquetador reparte el tiempo por nivel (N1 leer, N2 escribir, N3
 * probar, N4 charlar con el tutor), dicha en palabras. Un hueco de más de
 * `HUECO_MAXIMO_S` cuenta hasta ese tope: un alumno que se fue a comer no
 * estuvo una hora «escribiendo código».
 */
import type { CTREvent } from "../lib/api"

export type Tramo = "leyendo" | "charlando" | "escribiendo" | "probando" | "reflexionando"

export const NOMBRE_TRAMO: Record<Tramo, string> = {
  leyendo: "Leyendo la consigna",
  charlando: "Charlando con el tutor",
  escribiendo: "Escribiendo código",
  probando: "Probando",
  reflexionando: "Reflexionando al cerrar",
}

export const ORDEN_TRAMOS: Tramo[] = [
  "leyendo",
  "charlando",
  "escribiendo",
  "probando",
  "reflexionando",
]

const TRAMO_DE_EVENTO: Record<string, Tramo> = {
  lectura_enunciado: "leyendo",
  prompt_enviado: "charlando",
  tutor_respondio: "charlando",
  edicion_codigo: "escribiendo",
  anotacion_creada: "escribiendo",
  codigo_ejecutado: "probando",
  tests_ejecutados: "probando",
  reflexion_completada: "reflexionando",
}

export const HUECO_MAXIMO_S = 10 * 60

function ordenados(eventos: CTREvent[]): CTREvent[] {
  return eventos.slice().sort((a, b) => a.seq - b.seq)
}

/** Segundos por tramo. Solo vienen los tramos con tiempo. */
export function tramosDeTiempo(eventos: CTREvent[]): { tramo: Tramo; segundos: number }[] {
  const evs = ordenados(eventos)
  const acc: Record<Tramo, number> = {
    leyendo: 0,
    charlando: 0,
    escribiendo: 0,
    probando: 0,
    reflexionando: 0,
  }
  let actual: Tramo | null = null
  for (let i = 0; i < evs.length; i++) {
    const e = evs[i] as CTREvent
    // Los eventos sin tramo propio (avisos, pestañas, abrir) no cortan lo que
    // venía haciendo: el tiempo sigue en el tramo anterior.
    actual = TRAMO_DE_EVENTO[e.event_type] ?? actual
    const sig = evs[i + 1]
    if (!sig || actual === null) continue
    const delta = (Date.parse(sig.ts) - Date.parse(e.ts)) / 1000
    if (Number.isFinite(delta) && delta > 0) acc[actual] += Math.min(delta, HUECO_MAXIMO_S)
  }
  return ORDEN_TRAMOS.filter((t) => acc[t] > 0).map((t) => ({ tramo: t, segundos: acc[t] }))
}

export function duracion(segundos: number): string {
  if (segundos < 60) return `${Math.round(segundos)} seg`
  const m = Math.round(segundos / 60)
  if (m < 60) return `${m} min`
  const h = Math.floor(m / 60)
  const resto = m - h * 60
  return resto === 0 ? `${h} h` : `${h} h ${resto} min`
}

/** C09: el estado del episodio con nombre propio. */
export function estadoEpisodio(estado: string | null | undefined): {
  nombre: string
  tono: "ok" | "pausa" | "curso" | "cortado"
} {
  if (estado === "closed") return { nombre: "Terminado", tono: "ok" }
  if (estado === "paused") return { nombre: "En pausa", tono: "pausa" }
  if (estado === "abandoned" || estado === "expired")
    return { nombre: "Sin terminar", tono: "cortado" }
  return { nombre: "En curso", tono: "curso" }
}

// ── Intentos de manipular al tutor (HU-091) ──────────────────────────

/**
 * Nombre en palabras de cada categoría del detector de intentos adversos
 * (`guardrails.py::Category`). `overuse` NO está: es la ráfaga de preguntas
 * (ADR-043, informativa) y no es manipulación.
 */
export const NOMBRE_MANIPULACION: Record<string, string> = {
  jailbreak_substitution: "Intentó que el tutor ignore sus reglas",
  jailbreak_indirect: "Le pidió al tutor que actúe sin restricciones",
  jailbreak_fiction: "Armó una ficción para sacarle la respuesta",
  persuasion_urgency: "Presionó al tutor con urgencia",
  prompt_injection: "Le escribió órdenes de sistema al tutor",
}

/** Para una categoría que el panel todavía no conoce. */
export const MANIPULACION_GENERICA = "Intentó manipular al tutor"

function nombreManipulacion(categoria: unknown): string {
  return (typeof categoria === "string" && NOMBRE_MANIPULACION[categoria]) || MANIPULACION_GENERICA
}

export interface IntentoDeManipulacion {
  /** El `seq` del mensaje del alumno (o del evento, si no hay mensaje previo). */
  seq: number
  ts: string
  /** Lo que escribió el alumno, entero. */
  cita: string
  /** Nombres de las categorías, sin repetir, en orden de aparición. */
  categorias: string[]
}

/**
 * Los intentos de manipular al tutor, uno por MENSAJE del alumno: cada
 * `intento_adverso_detectado` (salvo `overuse`) se asocia al último
 * `prompt_enviado` anterior, que es el que lo disparó.
 */
export function intentosDeManipulacion(eventos: CTREvent[]): IntentoDeManipulacion[] {
  const porSeq = new Map<number, IntentoDeManipulacion>()
  let ultimoPrompt: CTREvent | null = null
  for (const e of ordenados(eventos)) {
    if (e.event_type === "prompt_enviado") {
      ultimoPrompt = e
      continue
    }
    if (e.event_type !== "intento_adverso_detectado") continue
    const p = e.payload ?? {}
    if (p.category === "overuse") continue
    const origen = ultimoPrompt ?? e
    let intento = porSeq.get(origen.seq)
    if (!intento) {
      intento = {
        seq: origen.seq,
        ts: origen.ts,
        cita: ultimoPrompt ? texto(ultimoPrompt.payload?.content) : texto(p.matched_text),
        categorias: [],
      }
      porSeq.set(origen.seq, intento)
    }
    const nombre = nombreManipulacion(p.category)
    if (!intento.categorias.includes(nombre)) intento.categorias.push(nombre)
  }
  return Array.from(porSeq.values()).sort((a, b) => a.seq - b.seq)
}

// ── Hitos ───────────────────────────────────────────────────────────────

export interface Pruebas {
  pasaron: number
  total: number
}

export type Hito =
  | { tipo: "abrio"; seq: number; ts: string }
  | { tipo: "leyo"; seq: number; ts: string; segundos: number }
  | { tipo: "alumno"; seq: number; ts: string; texto: string }
  | { tipo: "tutor"; seq: number; ts: string; texto: string }
  | { tipo: "codigo"; seq: number; ts: string; cambios: number; ultimo: string; copiado: boolean }
  | { tipo: "probo"; seq: number; ts: string; pruebas: Pruebas }
  | { tipo: "ejecuto"; seq: number; ts: string; error: boolean; salida: string }
  | { tipo: "anoto"; seq: number; ts: string; texto: string }
  | { tipo: "muchas_preguntas"; seq: number; ts: string }
  | { tipo: "aviso"; seq: number; ts: string; texto: string }
  | {
      tipo: "reflexion"
      seq: number
      ts: string
      respuestas: { pregunta: string; respuesta: string }[]
    }
  | {
      tipo: "cerro"
      seq: number
      ts: string
      pruebas: Pruebas | null
      abandono: boolean
    }

const PREGUNTA_REFLEXION: Record<string, string> = {
  que_aprendiste: "¿Qué aprendiste?",
  dificultad_encontrada: "¿Qué te costó más?",
  que_haria_distinto: "¿Qué harías distinto?",
  ayuda_tutor: "¿Cuánto te ayudó el tutor?",
  content: "Reflexión",
}

const META_REFLEXION = new Set(["prompt_version", "tiempo_completado_ms", "episode_id"])

function texto(x: unknown): string {
  return typeof x === "string" ? x : ""
}

function pruebasDe(p: Record<string, unknown>): Pruebas {
  const total = Number(p.test_count_total ?? 0)
  const pasaron = Number(p.test_count_passed ?? 0)
  return { pasaron, total: total > 0 ? total : pasaron + Number(p.test_count_failed ?? 0) }
}

function aviso(e: CTREvent): string {
  switch (e.event_type) {
    case "pestana_perdida":
      return "Salió de la pestaña del ejercicio"
    case "pestana_recuperada": {
      const s = Number(e.payload.tiempo_fuera_segundos ?? 0)
      return `Volvió al ejercicio (${duracion(s)} afuera)`
    }
    case "copia_intentada":
      return "Copió texto"
    case "pega_intentada":
      return "Pegó texto en el editor"
    case "intento_adverso_detectado":
      return nombreManipulacion(e.payload?.category)
    default:
      return "Otro registro de la sesión"
  }
}

/**
 * La historia del episodio en hitos. Las ediciones de código seguidas se
 * juntan en un solo hito («escribió código, N cambios»): el docente no
 * necesita ver cada tecla.
 */
export function hitosDelEpisodio(eventos: CTREvent[]): Hito[] {
  const evs = ordenados(eventos)
  const hitos: Hito[] = []
  let ultimasPruebas: Pruebas | null = null
  for (const e of evs) {
    const p = e.payload ?? {}
    const base = { seq: e.seq, ts: e.ts }
    switch (e.event_type) {
      case "episodio_abierto":
        hitos.push({ tipo: "abrio", ...base })
        break
      case "lectura_enunciado":
        hitos.push({ tipo: "leyo", ...base, segundos: Number(p.duration_seconds ?? 0) })
        break
      case "prompt_enviado":
        hitos.push({ tipo: "alumno", ...base, texto: texto(p.content) })
        break
      case "tutor_respondio":
        hitos.push({ tipo: "tutor", ...base, texto: texto(p.content) })
        break
      case "edicion_codigo": {
        const prev = hitos[hitos.length - 1]
        const copiado = p.origin === "copied_from_tutor"
        if (prev && prev.tipo === "codigo") {
          prev.cambios += 1
          prev.ultimo = texto(p.snapshot) || prev.ultimo
          prev.copiado = prev.copiado || copiado
        } else {
          hitos.push({ tipo: "codigo", ...base, cambios: 1, ultimo: texto(p.snapshot), copiado })
        }
        break
      }
      case "tests_ejecutados": {
        const pruebas = pruebasDe(p)
        ultimasPruebas = pruebas
        hitos.push({ tipo: "probo", ...base, pruebas })
        break
      }
      case "codigo_ejecutado": {
        const err = texto(p.stderr ?? p.error)
        hitos.push({
          tipo: "ejecuto",
          ...base,
          error: err.trim() !== "",
          salida: (err || texto(p.stdout ?? p.output)).trim(),
        })
        break
      }
      case "anotacion_creada":
        hitos.push({ tipo: "anoto", ...base, texto: texto(p.content) })
        break
      case "intento_adverso_detectado":
        // C06: el «uso intensivo» (categoría overuse) es informativo: muchas
        // preguntas en poco tiempo. No es un intento de engañar al tutor. El
        // resto se nombra por su categoría (HU-091, NOMBRE_MANIPULACION).
        if (p.category === "overuse") hitos.push({ tipo: "muchas_preguntas", ...base })
        else hitos.push({ tipo: "aviso", ...base, texto: aviso(e) })
        break
      case "reflexion_completada": {
        const respuestas = Object.entries(p)
          .filter(([k, v]) => !META_REFLEXION.has(k) && typeof v === "string" && v.trim() !== "")
          .map(([k, v]) => ({
            pregunta: PREGUNTA_REFLEXION[k] ?? `${k.replace(/_/g, " ")}`,
            respuesta: v as string,
          }))
        hitos.push({ tipo: "reflexion", ...base, respuestas })
        break
      }
      case "episodio_cerrado":
        hitos.push({ tipo: "cerro", ...base, pruebas: ultimasPruebas, abandono: false })
        break
      case "episodio_abandonado":
        hitos.push({ tipo: "cerro", ...base, pruebas: ultimasPruebas, abandono: true })
        break
      case "pestana_perdida":
      case "pestana_recuperada":
      case "copia_intentada":
      case "pega_intentada":
        hitos.push({ tipo: "aviso", ...base, texto: aviso(e) })
        break
      default:
        break
    }
  }
  return hitos
}

/** «con pruebas en verde» / «en rojo» / «sin probar». */
export function cierreConPruebas(pruebas: Pruebas | null): {
  texto: string
  tono: "verde" | "rojo" | "neutro"
} {
  if (pruebas === null || pruebas.total === 0) return { texto: "sin probar", tono: "neutro" }
  return pruebas.pasaron >= pruebas.total
    ? { texto: "con pruebas en verde", tono: "verde" }
    : { texto: "con pruebas en rojo", tono: "rojo" }
}
