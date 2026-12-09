/**
 * Primer carácter distinto entre la salida esperada y la obtenida (HU-009 C11).
 *
 * En la prueba 2 del 20/11 un alumno escribió "º" (ordinal, U+00BA) donde el
 * test esperaba "°" (grado, U+00B0): Probar fallaba y ESPERADO y OBTENIDO se
 * veían idénticos. Esta función dice dónde está la primera diferencia y qué
 * carácter es cada uno, con su código, para que se vea lo que el ojo no ve.
 *
 * Compara las salidas YA NORMALIZADAS con la misma regla que decide el
 * veredicto (`normalizarSalida`): así no marca un espacio al final o una línea
 * vacía que la comparación perdona. Recorre por código Unicode, no por unidad
 * UTF-16, para que un emoji o un carácter fuera del plano básico cuente uno.
 */
import { normalizarSalida, quitarTildes } from "./comparacionSalida"

export interface Diferencia {
  /** Línea de la diferencia (desde 1) cuando lo esperado tiene más de una. */
  linea: number | null
  /** Posición dentro de la línea (o del texto, si es una sola), desde 1. */
  posicion: number
  /** Carácter esperado en esa posición; null si lo esperado ya terminó. */
  esperado: string | null
  /** Carácter obtenido en esa posición; null si la salida ya terminó. */
  obtenido: string | null
}

export function primeraDiferencia(esperado: string, obtenido: string): Diferencia | null {
  const a = Array.from(normalizarSalida(esperado))
  const b = Array.from(normalizarSalida(obtenido))
  const largo = Math.max(a.length, b.length)
  let i = 0
  while (i < largo && a[i] === b[i]) i++
  if (i === largo) return null

  let linea = 1
  let inicioLinea = 0
  for (let k = 0; k < i; k++) {
    if (a[k] === "\n") {
      linea++
      inicioLinea = k + 1
    }
  }
  const variasLineas = a.includes("\n")
  return {
    linea: variasLineas ? linea : null,
    posicion: i - inicioLinea + 1,
    esperado: a[i] ?? null,
    obtenido: b[i] ?? null,
  }
}

export function codigoUnicode(c: string): string {
  const cp = c.codePointAt(0) ?? 0
  return `U+${cp.toString(16).toUpperCase().padStart(4, "0")}`
}

const NOMBRES: Record<string, string> = {
  " ": "un espacio",
  "\n": "un salto de línea",
  "\t": "una tabulación",
}

function caracter(c: string): string {
  return `${NOMBRES[c] ?? c} (${codigoUnicode(c)})`
}

/** Texto para el alumno: dónde está la diferencia y qué carácter es cada uno.
 *  No repite "Esperado" ni "Obtenido": son las etiquetas de las filas de
 *  arriba y la pantalla las tiene que seguir mostrando una sola vez. */
export function describirDiferencia(d: Diferencia): string {
  const donde =
    d.linea !== null ? `línea ${d.linea}, posición ${d.posicion}` : `posición ${d.posicion}`
  if (d.esperado !== null && d.obtenido !== null) {
    return `${donde}: se esperaba ${caracter(d.esperado)} y salió ${caracter(d.obtenido)}`
  }
  if (d.esperado !== null) {
    return `${donde}: tu salida termina antes; se esperaba ${caracter(d.esperado)}`
  }
  // d.obtenido !== null: lo esperado ya terminó y la salida sigue.
  return `${donde}: tu salida sigue después del final, con ${caracter(d.obtenido as string)}`
}

/* ------------------------------------------------------------------------ */
/* HU-084: la diferencia explicada en palabras simples                      */
/* ------------------------------------------------------------------------ */
/*
 * Reunión docente del 03/12/2026: «línea 2, posición 1: se esperaba H (U+0048)
 * y salió h (U+0068)» le sirve a un programador, no a alguien que empieza.
 * `explicarDiferencia` dice QUÉ está mal («pusiste «h» minúscula y va «H»
 * mayúscula, en «Hola»») y nombra la palabra. Los códigos U+ quedan SÓLO para
 * los caracteres que se ven iguales (el «º» contra «°» de HU-009 C11): ahí el
 * ojo no alcanza y el código es la única prueba de que son distintos.
 *
 * Compara con la misma normalización que el veredicto: si `primeraDiferencia`
 * dice que no hay diferencia, devuelve null.
 */

/** Grupos de caracteres que en pantalla se ven iguales o casi. */
const PARECIDOS: readonly string[] = [
  "°ºo˚", // grado, ordinal masculino, letra o, anillo
  '"“”„″«»', // comillas rectas, tipográficas y doble prima
  "'‘’‚´`′", // apóstrofo, comillas simples, acentos sueltos, prima
  "-‐‑‒–—−", // guion, guiones tipográficos, signo menos
  "     ", // espacio común y espacios especiales
  "xX×", // equis y signo por
  ".·", // punto y punto medio
]

const INVISIBLES = new Set(["​", "‌", "‍", "⁠", "﻿", "­"])

const NOMBRE_PARECIDO: Record<string, string> = {
  " ": "un espacio común",
  " ": "un espacio duro",
  " ": "un espacio especial",
  " ": "un espacio fino",
  " ": "un espacio fino",
}

const LARGO_MAXIMO = 40

function esBlanco(c: string | undefined): boolean {
  return c !== undefined && /\s/u.test(c)
}

function recortar(t: string): string {
  const cs = Array.from(t)
  return cs.length > LARGO_MAXIMO ? `${cs.slice(0, LARGO_MAXIMO).join("")}…` : t
}

function comillas(t: string): string {
  return `«${recortar(t)}»`
}

/** Palabra (tira sin blancos) que contiene la posición `i`, o la anterior si
 *  en `i` hay un blanco o el texto ya terminó. "" si no hay ninguna. */
function palabraEn(cs: string[], i: number): string {
  let k = i
  if (k >= cs.length || esBlanco(cs[k])) k = i - 1
  if (k < 0 || esBlanco(cs[k])) return ""
  let ini = k
  while (ini > 0 && !esBlanco(cs[ini - 1])) ini--
  let fin = k + 1
  while (fin < cs.length && !esBlanco(cs[fin])) fin++
  return cs.slice(ini, fin).join("")
}

/** Última palabra ANTES de la posición `i`, saltando los blancos. */
function palabraAntes(cs: string[], i: number): string {
  let k = i - 1
  while (k >= 0 && esBlanco(cs[k])) k--
  return k < 0 ? "" : palabraEn(cs, k)
}

/** Primera palabra DESDE la posición `i`, saltando los blancos. */
function palabraDespues(cs: string[], i: number): string {
  let k = i
  while (k < cs.length && esBlanco(cs[k])) k++
  return k >= cs.length ? "" : palabraEn(cs, k)
}

/** «después de «X»» o, al principio, «antes de «Y»». */
function dondeEsta(cs: string[], i: number, finDelHueco: number): string {
  const antes = palabraAntes(cs, i)
  if (antes !== "") return ` después de ${comillas(antes)}`
  const despues = palabraDespues(cs, finDelHueco)
  return despues !== "" ? ` antes de ${comillas(despues)}` : ""
}

function sinTilde(c: string): string {
  return c.normalize("NFD").replace(/́/g, "").normalize("NFC")
}

function tieneTilde(c: string): boolean {
  return c.normalize("NFD").includes("́")
}

function esLetra(c: string): boolean {
  return /\p{L}/u.test(c)
}

function nombreBlanco(c: string): string {
  if (c === "\n") return "un salto de línea"
  if (c === "\t") return "una tabulación"
  if (c === " ") return "un espacio"
  return NOMBRE_PARECIDO[c] ?? "un espacio"
}

/** Un tramo de sólo blancos, dicho en palabras: «un espacio», «3 espacios»… */
function blancosEnPalabras(t: string): string {
  const cs = Array.from(t)
  if (cs.every((c) => c === " ")) return cs.length === 1 ? "un espacio" : `${cs.length} espacios`
  if (cs.every((c) => c === "\n"))
    return cs.length === 1 ? "un salto de línea" : `${cs.length} saltos de línea`
  if (cs.length === 1) return nombreBlanco(cs[0] ?? " ")
  return "espacios o saltos de línea"
}

function parecidos(a: string, b: string): boolean {
  return PARECIDOS.some((g) => g.includes(a) && g.includes(b))
}

function mostrarParecido(c: string): string {
  const nombre = NOMBRE_PARECIDO[c]
  return `${nombre ?? `«${c}»`} (${codigoUnicode(c)})`
}

/**
 * `true` si las dos salidas son distintas y la UNICA diferencia son las tildes
 * (incluida la ñ como n). Change `ignorar-tildes-en-tests`.
 *
 * Es solo para el aviso al alumno: no decide el veredicto ni toca los conteos
 * que viajan al CTR. Usa la misma normalizacion y el mismo `quitarTildes` que el
 * corrector, asi que dice "solo tildes" exactamente cuando prender la opcion
 * del caso lo haria pasar.
 */
export function difiereSoloEnTildes(esperado: string, obtenido: string): boolean {
  const a = normalizarSalida(esperado)
  const b = normalizarSalida(obtenido)
  return a !== b && quitarTildes(a) === quitarTildes(b)
}

/** Lo minimo de un resultado de caso que decide el aviso. */
export interface CasoParaAviso {
  type: string
  passed: boolean
  expected: string | null
  comparacion: string
  error: string | null
  ignorar_tildes?: boolean
}

/**
 * `true` si la tarjeta del caso tiene que decir "tu salida coincide salvo por
 * las tildes". Solo un `stdin_stdout` fallado, sin error (si el programa murio
 * la salida esta truncada y la frase seria falsa), con salida, y con la opcion
 * APAGADA: prendida, un caso que difiere solo en tildes habria pasado.
 */
export function muestraAvisoSoloTildes(r: CasoParaAviso): boolean {
  return (
    r.type === "stdin_stdout" &&
    !r.passed &&
    r.error === null &&
    r.comparacion !== "" &&
    r.ignorar_tildes !== true &&
    difiereSoloEnTildes(r.expected ?? "", r.comparacion)
  )
}

/**
 * `explicarDiferencia` para un caso con `ignorar_tildes`: busca la diferencia
 * con las dos salidas sin tildes, para no señalar una tilde que el corrector
 * perdona. Las citas salen sin tildes, que es justamente lo que se compara.
 */
export function explicarDiferenciaSinTildes(esperado: string, obtenido: string): string | null {
  return explicarDiferencia(quitarTildes(esperado), quitarTildes(obtenido))
}

/** Explica la primera diferencia en palabras simples, o null si no la hay. */
export function explicarDiferencia(esperado: string, obtenido: string): string | null {
  if (primeraDiferencia(esperado, obtenido) === null) return null
  const a = Array.from(normalizarSalida(esperado))
  const b = Array.from(normalizarSalida(obtenido))

  // Prefijo común.
  let i = 0
  while (i < a.length && i < b.length && a[i] === b[i]) i++

  // La salida se queda corta o sigue de más.
  if (i === b.length || i === a.length) {
    const corta = i === b.length
    const largo = corta ? a : b
    const corto = corta ? b : a
    const cortaAMitad = i > 0 && !esBlanco(largo[i - 1]) && !esBlanco(largo[i])
    const resto = largo.slice(i).join("").trim()
    const primera = resto.split("\n")[0] ?? ""
    const texto = primera === resto ? resto : `${primera}…`
    if (cortaAMitad) {
      const queda = palabraEn(corto, i - 1)
      const entera = palabraEn(largo, i - 1)
      // HU-105: lo que falta va pegado a la última palabra («nombre» y falta
      // «: Ana»). Mostrar las dos palabras hacía comparar a ojo; se nombra
      // exactamente lo que falta.
      return corta
        ? `Tu programa muestra menos de lo esperado: falta ${comillas(texto)} al final, pegado a ${comillas(queda)}.`
        : `Tu programa muestra de más: se esperaba ${comillas(queda)} y salió ${comillas(entera)}.`
    }
    return corta
      ? `Tu programa muestra menos de lo esperado: falta ${comillas(texto)}.`
      : `Tu programa muestra de más: sobra ${comillas(texto)}.`
  }

  // Sufijo común, sin pisar el prefijo.
  let s = 0
  while (s < a.length - i && s < b.length - i && a[a.length - 1 - s] === b[b.length - 1 - s]) s++
  const va = a.slice(i, a.length - s).join("")
  const salio = b.slice(i, b.length - s).join("")
  const palabraVa = palabraEn(a, i)
  const palabraSalio = palabraEn(b, i)
  const enPalabra = palabraVa !== "" ? `, en ${comillas(palabraVa)}` : ""

  // Símbolos que se ven iguales: el único caso con códigos. Se mira tramo
  // contra tramo para agarrar también las dos comillas de «"hola"» y «“hola”».
  const parVa = Array.from(va)
  const parSalio = Array.from(salio)
  if (parVa.length === parSalio.length) {
    const distintos = parVa
      .map((c, k) => [c, parSalio[k] ?? ""] as const)
      .filter(([x, y]) => x !== y)
    const todosParecidos = distintos.every(
      ([x, y]) => parecidos(x, y) && !(esLetra(x) && esLetra(y)),
    )
    const primero = distintos[0]
    if (primero !== undefined && todosParecidos) {
      const donde = esBlanco(primero[0]) ? dondeEsta(a, i, i + 1).replace(/^ /, ", ") : enPalabra
      return `Se ven parecidos pero no son el mismo símbolo: va ${mostrarParecido(primero[0])} y pusiste ${mostrarParecido(primero[1])}${donde}.`
    }
  }

  // Un carácter cambiado por otro.
  if (parVa.length === 1 && parSalio.length === 1) {
    if (INVISIBLES.has(salio) || INVISIBLES.has(va)) {
      return `Hay un carácter invisible: va ${mostrarParecido(va)} y pusiste ${mostrarParecido(salio)}${enPalabra}.`
    }
    if (esLetra(va) && va !== salio && va.toLowerCase() === salio.toLowerCase()) {
      const queVa = va === va.toUpperCase() ? "mayúscula" : "minúscula"
      const quePusiste = queVa === "mayúscula" ? "minúscula" : "mayúscula"
      return `Pusiste «${salio}» ${quePusiste} y va «${va}» ${queVa}${enPalabra}.`
    }
    if (esLetra(va) && sinTilde(va) === sinTilde(salio)) {
      if (tieneTilde(va) && !tieneTilde(salio)) return `Te falta la tilde: va «${va}»${enPalabra}.`
      if (tieneTilde(salio) && !tieneTilde(va)) {
        return `Sobra la tilde: pusiste «${salio}» y va «${va}»${enPalabra}.`
      }
    }
    if (esBlanco(va) || esBlanco(salio)) {
      const queVa = esBlanco(va) ? nombreBlanco(va) : `«${va}»`
      const quePusiste = esBlanco(salio) ? nombreBlanco(salio) : `«${salio}»`
      const donde = dondeEsta(a, i, i + 1).trim()
      const inicio = donde === "" ? "Va" : `${donde[0]?.toUpperCase()}${donde.slice(1)} va`
      return `${inicio} ${queVa} y pusiste ${quePusiste}.`
    }
  }

  // Falta o sobra un tramo en el medio.
  if (salio === "") {
    const falta = va.trim() === "" ? blancosEnPalabras(va) : comillas(va.trim())
    return `Te falta ${falta}${dondeEsta(a, i, a.length - s)}.`
  }
  if (va === "") {
    const sobra = salio.trim() === "" ? blancosEnPalabras(salio) : comillas(salio.trim())
    return `Te sobra ${sobra}${dondeEsta(b, i, b.length - s)}.`
  }

  // Solo cambian los espacios: el mismo texto con un blanco de menos, de más o
  // corrido de lugar. Caso real (revisión del Pre, 07/12/2026): el alumno
  // escribió `"kWh "` en vez de `" kWh"` y salía «250kWh » contra «250 kWh».
  // Sin esta rama caía en «Se esperaba «250» y salió «250kWh»», que no dice
  // que el problema es un espacio.
  const sinBlancos = (t: string) => t.replace(/\s/gu, "")
  if (sinBlancos(va) === sinBlancos(salio)) {
    const primeroVa = a[i]
    const primeroSalio = b[i]
    let msg: string
    if (esBlanco(primeroVa) && !esBlanco(primeroSalio)) {
      msg = `Te falta ${nombreBlanco(primeroVa ?? " ")}${dondeEsta(a, i, i + 1)}`
    } else if (esBlanco(primeroSalio) && !esBlanco(primeroVa)) {
      msg = `Te sobra ${nombreBlanco(primeroSalio ?? " ")}${dondeEsta(b, i, i + 1)}`
    } else {
      msg = `Cambian los espacios${dondeEsta(a, i, i + 1)}`
    }
    // El blanco corrido: falta en un lugar y sobra en otro del mismo tramo.
    const corrido =
      esBlanco(primeroVa) &&
      !esBlanco(primeroSalio) &&
      esBlanco(parSalio[parSalio.length - 1]) &&
      parVa.slice(1).join("") === parSalio.slice(0, -1).join("")
    if (corrido) {
      const j = i + parSalio.length - 1
      msg += `, y te sobra ${nombreBlanco(b[j] ?? " ")}${dondeEsta(b, j, j + 1)}`
    }
    return `${msg}. Las pruebas comparan los espacios tal cual.`
  }

  // Mayúsculas y minúsculas en más de una letra («HOLA» contra «hola»).
  if (va.toLowerCase() === salio.toLowerCase() && palabraVa !== "" && palabraSalio !== "") {
    return `Cambian mayúsculas y minúsculas: se esperaba ${comillas(palabraVa)} y salió ${comillas(palabraSalio)}.`
  }

  // Cualquier otra cosa: la palabra que se esperaba y la que salió.
  if (palabraVa !== "" && palabraSalio !== "" && palabraVa !== palabraSalio) {
    return `Se esperaba ${comillas(palabraVa)} y salió ${comillas(palabraSalio)}.`
  }
  const enTexto = (t: string) => (t.trim() === "" ? blancosEnPalabras(t) : comillas(t.trim()))
  return `Se esperaba ${enTexto(va)} y salió ${enTexto(salio)}${dondeEsta(a, i, a.length - s)}.`
}
