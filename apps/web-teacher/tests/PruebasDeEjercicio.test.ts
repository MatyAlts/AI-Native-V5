/**
 * La corrección dice de dónde sale el conteo de pruebas (change
 * correccion-muestra-pruebas-verificadas, ADR-066).
 */
import { describe, expect, test } from "vitest"
import type { EjercicioEstado } from "../src/lib/api"
import { pruebasDeEjercicio } from "../src/utils/estadoEjercicio"

const BASE: EjercicioEstado = {
  orden: 1,
  completado: true,
  episode_id: null,
  ejercicio_id: null,
  completed_at: null,
}

const ok = (pasadas: number, total: number, compila = true) => ({
  verificacion_servidor: { estado: "ok" as const, pasadas, total, compila, motivo: null },
  pruebas_vigentes: { pasadas, total, origen: "verificado_por_servidor" as const },
})

const sinVerificar = (motivo: string) => ({
  verificacion_servidor: {
    estado: "sin_verificar" as const,
    pasadas: null,
    total: null,
    compila: null,
    motivo,
  },
})

describe("pruebasDeEjercicio", () => {
  test("verificado y pasan todas: verde, con el conteo del servidor", () => {
    const r = pruebasDeEjercicio({ ...BASE, pruebas_pasadas: 2, pruebas_total: 2, ...ok(5, 5) })
    expect(r?.pastilla).toMatchObject({ origen: "verificado", tono: "ok", texto: "5 de 5 pruebas" })
    expect(r?.detalle).toMatchObject({
      servidor: { texto: "5 de 5", tono: "ok" },
      alumno: "2 de 2",
      nota: null,
    })
  })

  test("verificado con fallas: rojo y gana el conteo del servidor sobre el declarado", () => {
    const r = pruebasDeEjercicio({ ...BASE, pruebas_pasadas: 2, pruebas_total: 2, ...ok(2, 5) })
    expect(r?.pastilla).toMatchObject({
      origen: "verificado",
      tono: "mal",
      texto: "2 de 5 pruebas",
    })
    expect(r?.detalle.alumno).toBe("2 de 2")
  })

  test("verificado sin conteo declarado: hay pastilla y no hay fila del alumno", () => {
    const r = pruebasDeEjercicio({ ...BASE, ...ok(3, 3) })
    expect(r?.pastilla.texto).toBe("3 de 3 pruebas")
    expect(r?.detalle.alumno).toBeNull()
  })

  test("el código no compila", () => {
    const r = pruebasDeEjercicio({
      ...BASE,
      pruebas_pasadas: 1,
      pruebas_total: 1,
      ...ok(0, 4, false),
    })
    expect(r?.pastilla).toMatchObject({ origen: "verificado", tono: "mal", texto: "No compila" })
  })

  test("sin verificación: neutra, «sin verificar», nunca verde ni rojo", () => {
    for (const estado of [
      { ...BASE, pruebas_pasadas: 3, pruebas_total: 3 },
      { ...BASE, pruebas_pasadas: 1, pruebas_total: 3, ...sinVerificar("cupo_agotado") },
    ]) {
      const r = pruebasDeEjercicio(estado)
      expect(r?.pastilla.origen).toBe("declarado")
      expect(r?.pastilla.tono).toBe("neutro")
      expect(r?.pastilla.texto).toMatch(/pruebas · sin verificar$/)
      expect(r?.detalle.servidor).toEqual({ texto: "Sin verificar", tono: "neutro" })
    }
  })

  test("verificación en curso: dice «verificando»", () => {
    const r = pruebasDeEjercicio({
      ...BASE,
      pruebas_pasadas: 4,
      pruebas_total: 4,
      ...sinVerificar("pendiente"),
    })
    expect(r?.pastilla.texto).toBe("4 de 4 pruebas · verificando")
    expect(r?.detalle.servidor.texto).toBe("Verificando")
  })

  test("un problema del servidor no se cuenta contra el alumno", () => {
    for (const motivo of ["cupo_agotado", "ejecucion_no_disponible", "falla_de_infraestructura"]) {
      const r = pruebasDeEjercicio({
        ...BASE,
        pruebas_pasadas: 3,
        pruebas_total: 3,
        ...sinVerificar(motivo),
      })
      expect(r?.detalle.nota).toMatch(/no pudo correr las pruebas/)
      expect(r?.detalle.nota).toMatch(/No dice nada sobre el código del alumno/)
    }
  })

  test("cada motivo conocido tiene su texto", () => {
    const nota = (motivo: string) =>
      pruebasDeEjercicio({ ...BASE, pruebas_pasadas: 1, pruebas_total: 1, ...sinVerificar(motivo) })
        ?.detalle.nota
    expect(nota("casos_no_ejecutados")).toMatch(/no tiene pruebas que pueda correr/)
    expect(nota("sin_casos")).toBe(nota("casos_no_ejecutados"))
    expect(nota("codigo_no_entregado")).toMatch(/se verifican al entregar/)
    expect(nota("motivo_que_no_existe")).toMatch(/no corrió las pruebas/)
  })

  test("sin ningún conteo no hay pastilla ni recuadro", () => {
    expect(pruebasDeEjercicio(BASE)).toBeNull()
    expect(pruebasDeEjercicio({ ...BASE, ...sinVerificar("sin_casos") })).toBeNull()
    expect(pruebasDeEjercicio({ ...BASE, pruebas_pasadas: 0, pruebas_total: 0 })).toBeNull()
  })
})
