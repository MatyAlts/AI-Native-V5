/**
 * Aceptación HU-107 · Las herramientas del editor se ven y se pueden usar.
 *
 * Piloto 08/12/2026:
 *  - «Paso a paso ayuda mucho cuando se usa, pero dos alumnos lo descubrieron
 *    tarde. Conviene mostrarlo desde el primer ejercicio.» El botón ya estaba en
 *    la barra: el problema es que no se descubre.
 *  - «La pestaña Diagrama es lo más flojo: se ve chica y no se puede bajar ni
 *    agrandar.» El SVG se dibuja a tamaño real, pero adentro del panel de salida
 *    (38 % de la columna): hay que scrollear dentro de una ventanita.
 *  - «El panel de salida es tan bajo que en "Factura de luz" un alumno no llegó a
 *    ver las últimas líneas.» La consola no baja sola al final de la corrida.
 *
 * C01  En la pestaña Diagrama hay un botón «Ver en grande» que abre un diálogo
 *      con el diagrama del código.
 * C02  Después de Ejecutar, la última línea de la salida queda a la vista (la
 *      consola baja sola hasta el final).
 * C03  La primera vez que el alumno ve el editor de PSeInt aparece un aviso que
 *      presenta el Paso a paso y la prueba de escritorio, con «Entendido». Al
 *      cerrarlo no vuelve a aparecer, tampoco en otro ejercicio.
 * N01  El diálogo del diagrama no se abre solo, y se cierra.
 * N02  Mientras el aviso está a la vista, el botón Paso a paso sigue andando.
 */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { CodeEditor } from "../../src/components/CodeEditor"
import { editoresCreados, resetMonacoMock } from "../_monacoMock"

const SUMA = `Algoritmo suma
    Definir a, b, s Como Entero
    a = 2
    b = 3
    s = a + b
    Escribir s
FinAlgoritmo`

const MUCHAS = `Algoritmo factura
    Definir i Como Entero
    Para i = 1 Hasta 30 Hacer
        Escribir "linea ", i
    FinPara
FinAlgoritmo`

async function esperarEditor() {
  await waitFor(() => expect(editoresCreados.length).toBeGreaterThan(0))
}

async function click(nombre: RegExp) {
  const b = await screen.findByRole("button", { name: nombre })
  await act(async () => {
    fireEvent.click(b)
  })
}

beforeEach(() => {
  resetMonacoMock()
  window.localStorage.clear()
  window.sessionStorage.clear()
})
afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe("HU-107 · Diagrama en grande", () => {
  it("C01 y N01: «Ver en grande» abre el diagrama en un diálogo que se cierra", async () => {
    render(<CodeEditor initialCode={SUMA} language={"pseint" as never} />)
    await esperarEditor()
    await act(async () => {
      fireEvent.click(await screen.findByTestId("diagrama-tab"))
    })
    expect(screen.queryByRole("dialog")).toBeNull()
    await click(/ver en grande/i)
    const dialogo = await screen.findByRole("dialog")
    await waitFor(() => expect(dialogo.querySelector("svg")).toBeTruthy())
    expect(dialogo.textContent).toMatch(/s = a \+ b/)
    await act(async () => {
      fireEvent.keyDown(dialogo, { key: "Escape" })
    })
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull())
  })
})

describe("HU-107 · la consola baja hasta el final", () => {
  it("C02: después de Ejecutar se ve la última línea", async () => {
    // jsdom no implementa scrollIntoView ni calcula alturas: se simulan una
    // consola de 100 px con 2000 px de contenido.
    const vistos: Element[] = []
    Element.prototype.scrollIntoView = function (this: Element) {
      vistos.push(this)
    }
    vi.spyOn(Element.prototype, "scrollHeight", "get").mockReturnValue(2000)
    vi.spyOn(Element.prototype, "clientHeight", "get").mockReturnValue(100)

    render(<CodeEditor initialCode={MUCHAS} language={"pseint" as never} />)
    await esperarEditor()
    await click(/^Ejecutar/)
    const consola = await waitFor(() => {
      const o = Array.from(document.querySelectorAll("output")).find((x) =>
        x.textContent?.includes("linea 30"),
      )
      if (!o) throw new Error("sin salida todavía")
      return o
    })
    await waitFor(() => {
      const porScrollIntoView = vistos.some(
        (el) => consola.contains(el) && (el.textContent ?? "").includes("linea 30"),
      )
      let contenedor: HTMLElement | null = consola.parentElement
      let porScrollTop = false
      while (contenedor) {
        if (contenedor.scrollTop >= 1900) porScrollTop = true
        contenedor = contenedor.parentElement
      }
      expect(porScrollIntoView || porScrollTop).toBe(true)
    })
  })
})

describe("HU-107 · el Paso a paso se presenta solo la primera vez", () => {
  it("C03: el aviso aparece, se cierra con «Entendido» y no vuelve", async () => {
    const primera = render(<CodeEditor initialCode={SUMA} language={"pseint" as never} />)
    await esperarEditor()
    const aviso = await screen.findByTestId("aviso-paso-a-paso")
    expect(aviso.textContent).toMatch(/Paso a paso/)
    expect(aviso.textContent).toMatch(/prueba de escritorio/i)
    await act(async () => {
      fireEvent.click(within(aviso).getByRole("button", { name: /entendido/i }))
    })
    expect(screen.queryByTestId("aviso-paso-a-paso")).toBeNull()
    primera.unmount()

    resetMonacoMock()
    render(<CodeEditor initialCode={SUMA} language={"pseint" as never} ejercicioId="otro" />)
    await esperarEditor()
    await screen.findByTestId("paso-a-paso-button")
    expect(screen.queryByTestId("aviso-paso-a-paso")).toBeNull()
  })

  it("N02: con el aviso a la vista, Paso a paso arranca igual", async () => {
    render(<CodeEditor initialCode={SUMA} language={"pseint" as never} />)
    await esperarEditor()
    await screen.findByTestId("aviso-paso-a-paso")
    await click(/^Paso a paso/)
    await screen.findByRole("button", { name: /^Siguiente paso/ })
  })
})
