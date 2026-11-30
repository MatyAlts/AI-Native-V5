/**
 * Aceptación HU-060 (orquestador, antes de construir; el constructor no la modifica).
 * Criterios acordados con Juani el 29/11/2026.
 *
 * C04 (privacidad, decisión del orquestador): el alumno sabe que el tutor lee
 * sus notas. Desde HU-060 lo que escribe en «Mis notas» del episodio le llega
 * al tutor como contexto (lado tutor:
 * `apps/tutor-service/tests/unit/test_hu060_tutor_lee_mis_notas.py`).
 *
 * Texto actual (30/11/2026): el panel (`src/components/NotesPanel.tsx`) solo
 * dice «Mis notas» y el placeholder «Anotá tu razonamiento, dudas,
 * decisiones...»; la ayuda del episodio (`helpContent.episode`) no menciona
 * las notas. Ojo: `helpContent.misNotas` es la página de CALIFICACIONES, no
 * este panel.
 *
 * C04a  Con el panel abierto se ve, junto al campo de escritura, la frase
 *       «El tutor puede leer estas notas para ayudarte.» (exacta).
 * C04b  Sigue visible cuando ya hay notas guardadas.
 * C04c  La ayuda del episodio cuenta que el tutor puede leer «Mis notas».
 */
import { cleanup, render, screen, within } from "@testing-library/react"
import { afterEach, describe, expect, it } from "vitest"
import { NotesPanel } from "../src/components/NotesPanel"
import { helpContent } from "../src/utils/helpContent"

const AVISO = "El tutor puede leer estas notas para ayudarte."

afterEach(() => cleanup())

describe("HU-060 C04: aviso de que el tutor lee Mis notas", () => {
  it("C04a con el panel abierto se ve el aviso junto al campo de la nota", () => {
    render(<NotesPanel episodeId="ep-hu060" defaultOpen />)
    const aviso = screen.getByText(AVISO)
    const seccion = aviso.closest("section")
    expect(seccion).not.toBeNull()
    expect(within(seccion as HTMLElement).getByRole("textbox")).toBeTruthy()
  })

  it("C04b el aviso sigue con notas ya guardadas", () => {
    render(
      <NotesPanel
        episodeId="ep-hu060"
        defaultOpen
        initialNotes={[{ contenido: "probé con while", ts: Date.now() }]}
      />,
    )
    expect(screen.getByText("probé con while")).toBeTruthy()
    expect(screen.getByText(AVISO)).toBeTruthy()
  })

  it("C04c la ayuda del episodio dice que el tutor puede leer Mis notas", () => {
    const { container } = render(helpContent.episode)
    const items = Array.from(container.querySelectorAll("li, p")).map((el) =>
      (el.textContent ?? "").replace(/\s+/g, " "),
    )
    const menciona = items.some(
      (t) => /mis notas/i.test(t) && /tutor/i.test(t) && /\b(lee|leer|puede leer)\b/i.test(t),
    )
    expect(menciona, items.join("\n")).toBe(true)
  })
})
