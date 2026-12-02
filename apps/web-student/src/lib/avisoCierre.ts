/**
 * Aviso antes de cerrar un episodio con pruebas en rojo (HU-053 C02, hallazgo
 * P1 del testing con alumnos simulados).
 *
 * Si el ejercicio tiene pruebas publicas y el ULTIMO «Probar» del episodio no
 * paso todas, o el alumno nunca lo toco, cerrar pide confirmacion: volver al
 * ejercicio o cerrar igual. Desde HU-063 (decision C, 30/11/2026) cerrar
 * igual completa el ejercicio y guarda cuantas pruebas pasaron; lo que cambia
 * es la pantalla de cierre, que no felicita.
 *
 * Solo para los lenguajes cuyo «Probar» corre en el navegador (Python en
 * Pyodide y PSeInt): son los que le avisan el resultado a la pagina por
 * `onTestsRun`. El de Java lo corre el servidor y la pagina no se entera, asi
 * que ahi avisar «no probaste» seria falso.
 */
import type { Language } from "./api"

export type AvisoCierre = "sin-probar" | "en-rojo"

export interface ResultadoProbar {
  total: number
  failed: number
}

const LENGUAJES_PROBAR_EN_NAVEGADOR: readonly Language[] = ["python", "pseint"]

export function avisoAntesDeCerrar(
  pruebasPublicas: number,
  language: Language,
  ultimoProbar: ResultadoProbar | null,
): AvisoCierre | null {
  if (pruebasPublicas === 0) return null
  if (!LENGUAJES_PROBAR_EN_NAVEGADOR.includes(language)) return null
  if (ultimoProbar === null) return "sin-probar"
  if (ultimoProbar.total === 0 || ultimoProbar.failed > 0) return "en-rojo"
  return null
}
