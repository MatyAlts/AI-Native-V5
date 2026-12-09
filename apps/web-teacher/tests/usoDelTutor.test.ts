/**
 * HU-113: la cuenta de «usó el tutor en X de M» es una función pura que usan
 * «Cómo avanza la clase» y «Cómo va cada alumno».
 */
import { describe, expect, it } from "vitest"
import { resumenEjerciciosYTutor, usoDelTutor } from "../src/utils/usoDelTutor"

const p = (appropriation: string) => ({ appropriation }) as { appropriation: never }

describe("usoDelTutor", () => {
  it("cuenta pasiva, superficial y reflexiva; no autónomo ni sin clasificar", () => {
    expect(
      usoDelTutor([
        p("delegacion_pasiva"),
        p("apropiacion_superficial"),
        p("apropiacion_reflexiva"),
        p("autonomo"),
        p("sin_clasificar"),
      ]),
    ).toEqual({ usados: 3, total: 5 })
  })

  it("sin ejercicios da 0 de 0", () => {
    expect(usoDelTutor([])).toEqual({ usados: 0, total: 0 })
  })
})

describe("resumenEjerciciosYTutor", () => {
  it("resume ejercicios cerrados y uso del tutor", () => {
    expect(resumenEjerciciosYTutor([p("apropiacion_reflexiva"), p("autonomo")])).toBe(
      "2 ejercicios cerrados · usó el tutor en 1 de 2",
    )
  })

  it("en singular con un solo ejercicio", () => {
    expect(resumenEjerciciosYTutor([p("autonomo")])).toBe(
      "1 ejercicio cerrado · usó el tutor en 0 de 1",
    )
  })

  it("sin ejercicios no dice «0 de 0»", () => {
    expect(resumenEjerciciosYTutor([])).toBe("Sin ejercicios cerrados todavía")
  })
})
