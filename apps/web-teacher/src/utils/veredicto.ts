/**
 * HU-075: el veredicto de un episodio en palabras para el docente.
 *
 * Una sola regla para las tres pantallas que lo muestran (corregir entrega,
 * cómo trabajó en este ejercicio y cómo va este alumno), así el mismo episodio
 * se llama igual en todas.
 *
 * Los casos (C05b):
 *   - «Delegación pasiva», «Superficial», «Reflexiva»: los tres puntos de la
 *     escala. Salen del juez (`regimen_llm` con estado `ok`) o, si no hay juez,
 *     de la etiqueta que gobierna (`appropriation`, que ya incluye la revisión
 *     humana).
 *   - «Autónomo»: trabajó sin usar el tutor. Es otro eje, fuera de la escala.
 *   - «Sin poder evaluar», con su motivo: «el juez no pudo decidir»
 *     (`sin_veredicto`) o «hubo pocos datos» (`sin_clasificar`, sin actividad,
 *     o el juez dijo que la evidencia no alcanzaba).
 *   - «Uso intensivo del tutor»: la pasiva que vino SOLO de la regla de
 *     sobreuso (HU-007). No es delegación: es una alerta de frecuencia.
 *   - «Todavía sin veredicto del juez»: el episodio no tiene clasificación.
 *
 * Nunca se usa la etiqueta del contador (subgrupo) como veredicto: si el juez
 * no decidió, el subgrupo no lo reemplaza.
 */
import type { RegimenLLM } from "../lib/api"

export type CasoVeredicto =
  | "pasiva"
  | "superficial"
  | "reflexiva"
  | "autonomo"
  | "sin_poder_evaluar"
  | "uso_intensivo"
  | "pendiente"

export type MotivoSinEvaluar = "juez_no_decidio" | "pocos_datos"

export interface Veredicto {
  caso: CasoVeredicto
  /** Nombre corto: «Superficial», «Sin poder evaluar»… */
  nombre: string
  /** Motivo en palabras, solo para «Sin poder evaluar». */
  motivo: string | null
  /** Una frase para el docente. */
  frase: string
  /** Punto de la escala (0 pasiva, 1 superficial, 2 reflexiva) o null. */
  punto: 0 | 1 | 2 | null
  /** Color del caso (custom property del tema). */
  color: string
}

export const ESCALA: ReadonlyArray<{ punto: 0 | 1 | 2; nombre: string; ayuda: string }> = [
  { punto: 0, nombre: "Delegación pasiva", ayuda: "Pidió y copió sin pensar." },
  { punto: 1, nombre: "Superficial", ayuda: "Hizo el trabajo, pero no lo sostuvo." },
  { punto: 2, nombre: "Reflexiva", ayuda: "Pensó, probó y explicó." },
]

export const COLOR_CASO: Record<CasoVeredicto, string> = {
  pasiva: "var(--color-appropriation-delegacion)",
  superficial: "var(--color-appropriation-superficial)",
  reflexiva: "var(--color-appropriation-reflexiva)",
  autonomo: "var(--color-appropriation-autonomo)",
  sin_poder_evaluar: "var(--color-appropriation-sin-clasificar)",
  uso_intensivo: "var(--color-warning)",
  pendiente: "var(--color-appropriation-sin-clasificar)",
}

const MOTIVO: Record<MotivoSinEvaluar, string> = {
  juez_no_decidio: "el juez no pudo decidir",
  pocos_datos: "hubo pocos datos",
}

function escala(caso: "pasiva" | "superficial" | "reflexiva"): Veredicto {
  const datos = {
    pasiva: {
      nombre: "Delegación pasiva",
      punto: 0 as const,
      frase:
        "Le pidió las respuestas al tutor y las usó sin pensarlas. Conviene charlarlo con el alumno antes de poner la nota.",
    },
    superficial: {
      nombre: "Superficial",
      punto: 1 as const,
      frase:
        "Trabajó y avanzó, pero no explicó, no probó o no justificó lo que hizo. Está a mitad de camino.",
    },
    reflexiva: {
      nombre: "Reflexiva",
      punto: 2 as const,
      frase:
        "Pensó lo que hacía, lo probó y lo explicó con sus palabras. Usó al tutor para aprender, no para copiar.",
    },
  }[caso]
  return { caso, motivo: null, color: COLOR_CASO[caso], ...datos }
}

function sinPoderEvaluar(motivo: MotivoSinEvaluar): Veredicto {
  return {
    caso: "sin_poder_evaluar",
    nombre: "Sin poder evaluar",
    motivo: MOTIVO[motivo],
    frase:
      motivo === "juez_no_decidio"
        ? "El juez leyó la charla pero no pudo decidir. Queda sin veredicto, pendiente de revisión: miralo vos en «Para revisar»."
        : "Hubo pocos datos para saber cómo trabajó: una sesión muy corta o casi sin charla con el tutor.",
    punto: null,
    color: COLOR_CASO.sin_poder_evaluar,
  }
}

export const VEREDICTO_PENDIENTE: Veredicto = {
  caso: "pendiente",
  nombre: "Todavía sin veredicto del juez",
  motivo: null,
  frase:
    "El juez todavía no leyó este ejercicio. Aparece acá unos minutos después de que el alumno lo cierra.",
  punto: null,
  color: COLOR_CASO.pendiente,
}

const AUTONOMO: Veredicto = {
  caso: "autonomo",
  nombre: "Autónomo",
  motivo: null,
  frase:
    "Lo resolvió por su cuenta, sin usar el tutor. No es un punto de la escala: es otra forma de trabajar.",
  punto: null,
  color: COLOR_CASO.autonomo,
}

const USO_INTENSIVO: Veredicto = {
  caso: "uso_intensivo",
  nombre: "Uso intensivo del tutor",
  motivo: null,
  frase:
    "Le hizo muchas preguntas al tutor en poco tiempo. Es un aviso de frecuencia, no dice si pensó o copió: para saberlo, leé la charla.",
  punto: null,
  color: COLOR_CASO.uso_intensivo,
}

export interface DatosVeredicto {
  appropriation: string | null | undefined
  sin_veredicto?: boolean | null | undefined
  pasiva_por_sobreuso?: boolean | null | undefined
  regimen_llm?: Pick<RegimenLLM, "estado" | "regimen"> | null | undefined
}

const DE_REGIMEN: Record<string, "pasiva" | "superficial" | "reflexiva"> = {
  PASIVA: "pasiva",
  SUPERFICIAL: "superficial",
  REFLEXIVA: "reflexiva",
}

const DE_APROPIACION: Record<string, "pasiva" | "superficial" | "reflexiva"> = {
  delegacion_pasiva: "pasiva",
  apropiacion_superficial: "superficial",
  apropiacion_reflexiva: "reflexiva",
}

/**
 * El veredicto de un episodio. `null` = todavía no hay clasificación.
 * `sinActividad` = el episodio no tuvo eventos de trabajo (abrir y cerrar).
 */
export function veredictoDe(datos: DatosVeredicto | null, sinActividad = false): Veredicto {
  if (datos === null) return VEREDICTO_PENDIENTE
  if (datos.sin_veredicto === true) return sinPoderEvaluar("juez_no_decidio")
  if (sinActividad) return sinPoderEvaluar("pocos_datos")
  if (datos.pasiva_por_sobreuso === true) return USO_INTENSIVO
  if (datos.appropriation === "autonomo") return AUTONOMO
  if (datos.appropriation === "sin_clasificar") return sinPoderEvaluar("pocos_datos")
  const juez = datos.regimen_llm
  if (juez && juez.estado === "ok" && juez.regimen) {
    const caso = DE_REGIMEN[juez.regimen]
    if (caso) return escala(caso)
    if (juez.regimen === "EVIDENCIA_INSUFICIENTE") return sinPoderEvaluar("pocos_datos")
  }
  const caso = datos.appropriation ? DE_APROPIACION[datos.appropriation] : undefined
  if (caso) return escala(caso)
  // Un valor que esta pantalla no conoce: se dice que no se pudo evaluar en
  // vez de inventarle un punto de la escala.
  return datos.appropriation ? sinPoderEvaluar("pocos_datos") : VEREDICTO_PENDIENTE
}

/** «Sin poder evaluar · el juez no pudo decidir», o el nombre solo. */
export function nombreConMotivo(v: Veredicto): string {
  return v.motivo ? `${v.nombre} · ${v.motivo}` : v.nombre
}

/**
 * HU-075: el resumen del juez sin sus códigos internos del codebook. Saca las
 * referencias entre paréntesis que llevan un código `P<n>` («(P7)»,
 * «(mensaje 12, P2)») junto con el espacio que las precede. Lo demás queda
 * igual; el texto crudo se sigue viendo en el detalle técnico.
 */
export function sinCodigosInternos(texto: string): string {
  return texto.replace(/\s*\([^()]*\bP\d+\b[^()]*\)/g, "")
}
