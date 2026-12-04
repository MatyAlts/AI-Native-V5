/**
 * Aceptación HU-095 · con veredicto Reflexiva del juez, el panel no pide
 * intervenir por sobreuso (orquestador, antes de construir; el constructor no
 * la modifica).
 *
 * Corrida 08 (03/12/2026): el alumno reflexivo recibió del juez Reflexiva 1,0 y
 * la pantalla del episodio le mostró igual, en «Señales del comportamiento», el
 * subgrupo «Dependiente (sobreuso)» con la sugerencia «Intervenir - se apoya de
 * mas en el tutor (overuse)». El backend lo corrige en `_salida`
 * (`apps/classifier-service/tests/aceptacion_hu095/`), pero el panel tampoco
 * puede mostrarlo si una respuesta lo trae: el veredicto del juez manda.
 *
 * DISEÑO PEDIDO (el constructor lo cumple; no modifica este archivo):
 * - `SenalesComportamiento` (`src/views/EpisodeNLevelView.tsx`) no muestra el
 *   subgrupo `dependiente_sobreuso` (ni su label ni su sugerencia) cuando
 *   `regimen_llm.estado === "ok"` y `regimen_llm.regimen === "REFLEXIVA"`. La
 *   sección «Señales del comportamiento» sigue estando (HU-068 C08).
 * - Con cualquier otro veredicto el subgrupo se ve como hoy.
 *
 * C04  Con veredicto Reflexiva, la pantalla del episodio no dice «Dependiente
 *      (sobreuso)» ni «Intervenir», aunque la respuesta traiga ese subgrupo.
 * N01  Con veredicto Superficial o Delegación pasiva (PASIVA), la señal de
 *      sobreuso sigue apareciendo con su sugerencia.
 */
import { screen, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest"
import { EpisodeNLevelView } from "../src/views/EpisodeNLevelView"
import { renderWithRouter, setupFetchMock } from "./_mocks"

const fakeGetToken = async () => "test-token"
const COMISION = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
const EP = "99999999-8888-7777-6666-555555555555"

beforeEach(() => {
  localStorage.setItem("analytics-view-mode", "docente")
})
afterEach(() => {
  vi.unstubAllGlobals()
})

const nLevel = {
  episode_id: EP,
  labeler_version: "1.3.0",
  distribution_seconds: { N1: 30, N2: 60, N3: 15, N4: 45, meta: 5 },
  distribution_ratio: { N1: 0.19, N2: 0.39, N3: 0.1, N4: 0.29, meta: 0.03 },
  total_events_per_level: { N1: 2, N2: 3, N3: 1, N4: 4, meta: 2 },
}

// El subgrupo tal como lo persiste el classifier (services/subgrupo.py).
const subgrupoSobreuso = {
  key: "dependiente_sobreuso",
  label: "Dependiente (sobreuso)",
  accion_docente: "Intervenir - se apoya de mas en el tutor (overuse)",
  eje: "delegacion_pasiva",
  dimensiones: { autonomia: 0.3, experimentacion: 0.6, persistencia: 1, foco: 1 },
}

function clasificacion(appropriation: string, regimen: string) {
  return {
    episode_id: EP,
    comision_id: COMISION,
    classifier_config_hash: "h",
    appropriation,
    appropriation_reason: "Juez v3 (MTAC) gobierna",
    ct_summary: null,
    ccd_mean: null,
    ccd_orphan_ratio: null,
    cii_stability: null,
    cii_evolution: null,
    is_current: true,
    subgrupo: subgrupoSobreuso,
    regimen_llm: { estado: "ok", regimen },
    pasiva_por_sobreuso: false,
    sin_veredicto: false,
    needs_review_reason: null,
  }
}

async function montar(appropriation: string, regimen: string) {
  setupFetchMock({
    "/n-level-distribution": () => nLevel,
    "/api/v1/classifications/": () => clasificacion(appropriation, regimen),
  })
  renderWithRouter(<EpisodeNLevelView getToken={fakeGetToken} initialEpisodeId={EP} />)
  const bloque = await screen.findByTestId("veredicto-principal")
  const senales = await screen.findByRole("region", { name: "Señales del comportamiento" })
  return { bloque, senales }
}

describe("HU-095 C04 · Reflexiva no pide intervenir por sobreuso", () => {
  test("ni el subgrupo ni la sugerencia aparecen en la pantalla", async () => {
    const { bloque, senales } = await montar("apropiacion_reflexiva", "REFLEXIVA")
    expect(bloque).toHaveTextContent(/reflexiv/i)
    expect(within(senales).queryByText(/Dependiente \(sobreuso\)/)).toBeNull()
    expect(senales).not.toHaveTextContent(/Intervenir/i)
    expect(document.body).not.toHaveTextContent(/Dependiente \(sobreuso\)/)
    expect(document.body).not.toHaveTextContent(/Intervenir/i)
  })
})

describe("HU-095 N01 · con otro veredicto la señal de sobreuso sigue", () => {
  test.each([
    ["apropiacion_superficial", "SUPERFICIAL"],
    ["delegacion_pasiva", "PASIVA"],
  ])("%s (%s): muestra el subgrupo y la sugerencia", async (appropriation, regimen) => {
    const { senales } = await montar(appropriation, regimen)
    expect(within(senales).getByText("Dependiente (sobreuso)")).toBeInTheDocument()
    expect(senales).toHaveTextContent(/Intervenir - se apoya de mas en el tutor/)
  })
})
