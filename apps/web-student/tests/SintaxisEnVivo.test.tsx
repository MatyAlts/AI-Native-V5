/**
 * P10 (revisión de la comisión Test del Pre, 07/12/2026; mockup aprobado ese día):
 * el editor de PSeInt marca el error de sintaxis mientras el alumno escribe, con
 * el mismo intérprete y perfil que Ejecutar. No marca nada con el código inicial
 * sin tocar, y el aviso se va solo al arreglarlo.
 */
import { act, render, screen, waitFor } from "@testing-library/react"
import { beforeEach, describe, expect, it } from "vitest"
import { CodeEditor } from "../src/components/CodeEditor"
import { errorDeSintaxisEnVivo } from "../src/lib/sintaxisEnVivo"
import { editoresCreados, resetMonacoMock } from "./_monacoMock"

const SIN_FINSI = `Algoritmo edad
    Definir e Como Entero
    Leer e
    Si e >= 18 Entonces
        Escribir "Mayor"
FinAlgoritmo`

const BIEN = `Algoritmo edad
    Definir e Como Entero
    Leer e
    Si e >= 18 Entonces
        Escribir "Mayor"
    FinSi
FinAlgoritmo`

describe("errorDeSintaxisEnVivo", () => {
  it("da el mismo error que el intérprete, con su línea", () => {
    expect(errorDeSintaxisEnVivo(SIN_FINSI, "")).toEqual({
      linea: 4,
      mensaje: "Falta FinSi para cerrar este Si.",
    })
  })
  it("sin errores, nada", () => {
    expect(errorDeSintaxisEnVivo(BIEN, "")).toBeNull()
  })
  it("con el editor vacío o el código inicial sin tocar, nada", () => {
    expect(errorDeSintaxisEnVivo("   \n", "")).toBeNull()
    expect(errorDeSintaxisEnVivo(SIN_FINSI, SIN_FINSI)).toBeNull()
  })
  it("usa el perfil de la plataforma: `=` asigna", () => {
    const conIgual = "Algoritmo a\n    Definir x Como Entero\n    x = 3\nFinAlgoritmo"
    expect(errorDeSintaxisEnVivo(conIgual, "")).toBeNull()
  })
})

describe("CodeEditor · aviso de sintaxis en vivo", () => {
  beforeEach(() => resetMonacoMock())

  it("aparece al dejar de escribir y se va al arreglarlo", async () => {
    render(<CodeEditor initialCode={BIEN} language={"pseint" as never} ejercicioId="ej-1" />)
    await waitFor(() => expect(editoresCreados.length).toBeGreaterThan(0))
    const ed = editoresCreados[0]
    if (!ed) throw new Error("sin editor")
    expect(screen.queryByTestId("sintaxis-en-vivo")).toBeNull()

    act(() => ed.setValue(SIN_FINSI))
    const aviso = await screen.findByTestId("sintaxis-en-vivo", {}, { timeout: 3000 })
    expect(aviso).toHaveTextContent("Línea 4:")
    expect(aviso).toHaveTextContent("Falta FinSi para cerrar este Si.")

    act(() => ed.setValue(BIEN))
    await waitFor(() => expect(screen.queryByTestId("sintaxis-en-vivo")).toBeNull(), {
      timeout: 3000,
    })
  })

  it("no aparece en Python", async () => {
    render(<CodeEditor initialCode="print(1)" language="python" ejercicioId="ej-1" />)
    await waitFor(() => expect(editoresCreados.length).toBeGreaterThan(0))
    act(() => editoresCreados[0]?.setValue("def ("))
    await new Promise((r) => setTimeout(r, 1000))
    expect(screen.queryByTestId("sintaxis-en-vivo")).toBeNull()
  })
})
