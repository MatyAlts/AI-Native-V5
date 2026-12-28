/**
 * El canje del código de invitación dice por qué no salió.
 *
 * Antes solo se distinguía el código inválido; una comisión llena, una
 * inscripción cerrada o una baja hecha por el docente mostraban «No se pudo
 * inscribir. Intenta de nuevo», y reintentar no servía de nada.
 */
import { describe, expect, it } from "vitest"
import {
  CANJE_FALLO,
  CODIGO_INVALIDO,
  mensajeDeCanjeFallido,
  mensajeDeRespuestaDeCanje,
} from "../src/lib/errorDeCanje"

const cuerpo = (code: string) => ({ detail: { code, message: "texto del servidor" } })

describe("mensajeDeCanjeFallido", () => {
  it("código inválido", () => {
    expect(mensajeDeCanjeFallido(404, { detail: "Código de invitación inválido" })).toBe(
      CODIGO_INVALIDO,
    )
  })

  it("comisión llena", () => {
    expect(mensajeDeCanjeFallido(409, cuerpo("comision_completa"))).toMatch(/no tiene lugar/)
  })

  it("inscripción cerrada", () => {
    expect(mensajeDeCanjeFallido(409, cuerpo("periodo_cerrado"))).toMatch(/ya cerró/)
  })

  it("baja hecha por el docente", () => {
    expect(mensajeDeCanjeFallido(403, cuerpo("baja_por_docente"))).toMatch(/dieron de baja/)
  })

  it("ninguno de los tres motivos pide reintentar", () => {
    for (const code of ["comision_completa", "periodo_cerrado", "baja_por_docente"]) {
      expect(mensajeDeCanjeFallido(409, cuerpo(code))).not.toMatch(/intenta de nuevo/i)
    }
  })

  it("un error sin motivo conocido cae al mensaje general", () => {
    expect(mensajeDeCanjeFallido(500, null)).toBe(CANJE_FALLO)
    expect(mensajeDeCanjeFallido(429, { detail: "Demasiados intentos" })).toBe(CANJE_FALLO)
    expect(mensajeDeCanjeFallido(409, cuerpo("otro_motivo"))).toBe(CANJE_FALLO)
    expect(mensajeDeCanjeFallido(409, { detail: { code: 7 } })).toBe(CANJE_FALLO)
  })
})

describe("mensajeDeRespuestaDeCanje", () => {
  it("lee el motivo del cuerpo de la respuesta", async () => {
    const r = new Response(JSON.stringify(cuerpo("comision_completa")), { status: 409 })
    expect(await mensajeDeRespuestaDeCanje(r)).toMatch(/no tiene lugar/)
  })

  it("una respuesta sin JSON no rompe", async () => {
    const r = new Response("<html>502</html>", { status: 502 })
    expect(await mensajeDeRespuestaDeCanje(r)).toBe(CANJE_FALLO)
  })
})
