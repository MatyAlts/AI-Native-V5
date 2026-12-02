/**
 * Aceptación HU-065 (orquestador, antes de construir; el constructor no la
 * modifica). Sale de la corrida 02 de testing (30/11/2026): los alumnos
 * simulados vieron «Todavía estamos terminando de cerrar tu episodio» entre 1
 * y 3 veces antes de poder enviar, y cerrar el modal con la X borra lo
 * escrito sin avisar. Juani delegó los criterios en el orquestador.
 *
 * C01  Un cierre que tarda en registrarse (409 durante unos 15 segundos) no
 *      le pide nada al alumno: con UN clic en «Enviar», la reflexión entra
 *      sola y nunca aparece el error.
 * C02  El reintento tiene techo: si el 409 no cede en 60 segundos, aparece el
 *      error en castellano y se deja de insistir.
 * C03  Con algo escrito, cerrar el modal (la X, Escape o «No quiero
 *      reflexionar ahora») no descarta la reflexión de una: un aviso de la
 *      plataforma (no un confirm nativo) dice que se va a perder lo escrito,
 *      con «Seguir escribiendo» y «Salir sin guardar».
 *        - «Seguir escribiendo»: el modal sigue abierto con el texto intacto.
 *        - «Salir sin guardar»: cierra como hoy (onClose(false)).
 * N01  Sin nada escrito, la X y «No quiero reflexionar ahora» cierran directo,
 *      como hoy.
 * N02  Nunca se usa window.confirm.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { ReflectionModal } from "../src/components/ReflectionModal"

vi.mock("../src/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("../src/lib/api")>()
  return { ...real, submitReflection: vi.fn() }
})

const { submitReflection } = await import("../src/lib/api")

function errorHttp(status: number): Error {
  const e = new Error(`submit reflection failed: ${status}`) as Error & { status?: number }
  e.status = status
  return e
}

/** 409 mientras no pasaron `ms` milisegundos (de reloj falso) desde el primer envío. */
function conflictoDurante(ms: number) {
  let inicio: number | null = null
  vi.mocked(submitReflection).mockImplementation(async () => {
    inicio ??= Date.now()
    if (Date.now() - inicio < ms) throw errorHttp(409)
    return { seq: 7 } as never
  })
}

async function avanzar(ms: number): Promise<void> {
  for (let t = 0; t < ms; t += 500) {
    await act(async () => {
      await vi.advanceTimersByTimeAsync(500)
    })
  }
}

function montar() {
  const onClose = vi.fn()
  const confirmar = vi.spyOn(window, "confirm").mockReturnValue(true)
  render(<ReflectionModal isOpen episodeId="ep-1" onClose={onClose} />)
  return { onClose, confirmar }
}

async function escribir(texto: string) {
  const campo = screen.getAllByRole("textbox")[0] as HTMLTextAreaElement
  await act(async () => {
    fireEvent.change(campo, { target: { value: texto } })
  })
  return campo
}

async function clic(nombre: RegExp) {
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: nombre }))
  })
}

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  vi.mocked(submitReflection).mockReset()
})

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe("HU-065 C01 · un cierre lento no le pide nada al alumno", () => {
  it("409 durante 15 s: con un clic la reflexión entra y no hay error", async () => {
    conflictoDurante(15_000)
    const { onClose } = montar()
    await escribir("cuando me dijeron que faltaba el Definir")
    await clic(/^Enviar$/)
    await avanzar(30_000)
    await waitFor(() => expect(onClose).toHaveBeenCalledWith(true))
    expect(screen.queryByTestId("reflexion-error")).toBeNull()
  })
})

describe("HU-065 C02 · el reintento tiene techo", () => {
  it("si el 409 no cede en 60 s, muestra el error y deja de insistir", async () => {
    vi.mocked(submitReflection).mockRejectedValue(errorHttp(409))
    const { onClose } = montar()
    await escribir("algo")
    await clic(/^Enviar$/)
    await avanzar(70_000)
    const error = await waitFor(() => screen.getByTestId("reflexion-error"))
    expect(error.textContent ?? "").toMatch(/no se pierde/i)
    const llamadas = vi.mocked(submitReflection).mock.calls.length
    await avanzar(30_000)
    expect(vi.mocked(submitReflection).mock.calls.length).toBe(llamadas)
    expect(onClose).not.toHaveBeenCalled()
  })
})

describe("HU-065 C03 · con algo escrito, cerrar avisa antes de borrar", () => {
  it("la X avisa; «Seguir escribiendo» deja el modal y el texto como estaban", async () => {
    const { onClose, confirmar } = montar()
    const campo = await escribir("q es Caracter")
    await clic(/^Cerrar$/)
    const aviso = await screen.findByText(/vas a perder lo que escribiste/i)
    expect(aviso).toBeTruthy()
    expect(onClose).not.toHaveBeenCalled()
    await clic(/seguir escribiendo/i)
    expect(onClose).not.toHaveBeenCalled()
    expect(campo.value).toBe("q es Caracter")
    expect(screen.queryByText(/vas a perder lo que escribiste/i)).toBeNull()
    expect(confirmar).not.toHaveBeenCalled()
  })

  it("Escape también avisa", async () => {
    const { onClose } = montar()
    await escribir("algo")
    await act(async () => {
      fireEvent.keyDown(document, { key: "Escape" })
    })
    await screen.findByText(/vas a perder lo que escribiste/i)
    expect(onClose).not.toHaveBeenCalled()
  })

  it("«No quiero reflexionar ahora» también avisa; «Salir sin guardar» cierra", async () => {
    const { onClose, confirmar } = montar()
    await escribir("algo")
    await clic(/no quiero reflexionar/i)
    await screen.findByText(/vas a perder lo que escribiste/i)
    expect(onClose).not.toHaveBeenCalled()
    await clic(/salir sin guardar/i)
    await waitFor(() => expect(onClose).toHaveBeenCalledWith(false))
    expect(confirmar).not.toHaveBeenCalled()
  })
})

describe("HU-065 N01 · sin nada escrito, cierra directo", () => {
  it("la X cierra sin aviso", async () => {
    const { onClose } = montar()
    await clic(/^Cerrar$/)
    await waitFor(() => expect(onClose).toHaveBeenCalledWith(false))
    expect(screen.queryByText(/vas a perder lo que escribiste/i)).toBeNull()
  })

  it("«No quiero reflexionar ahora» cierra sin aviso", async () => {
    const { onClose } = montar()
    await clic(/no quiero reflexionar/i)
    await waitFor(() => expect(onClose).toHaveBeenCalledWith(false))
  })

  it("solo espacios cuenta como vacío", async () => {
    const { onClose } = montar()
    await escribir("   ")
    await clic(/^Cerrar$/)
    await waitFor(() => expect(onClose).toHaveBeenCalledWith(false))
    const dialogos = screen.queryAllByRole("dialog")
    for (const d of dialogos) {
      expect(within(d).queryByText(/vas a perder lo que escribiste/i)).toBeNull()
    }
  })
})
