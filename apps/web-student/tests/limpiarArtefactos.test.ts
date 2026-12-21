import { beforeEach, describe, expect, it } from "vitest"
import { clearClerkUserId } from "../src/auth"
import { saveArtefactoDraft } from "../src/lib/artefactos"

describe("cerrar sesion", () => {
  beforeEach(() => localStorage.clear())

  it("borra los borradores locales del ejercicio", () => {
    saveArtefactoDraft("entrega-1", {
      orden: 1,
      ejercicio_id: null,
      episode_id: null,
      codigo: "print(1)",
      language: "python",
    })
    localStorage.setItem("otra_clave", "x")
    clearClerkUserId()
    const claves = Object.keys(localStorage)
    expect(claves.some((k) => k.startsWith("entrega_artefacto"))).toBe(false)
    expect(claves).toContain("otra_clave")
  })
})
