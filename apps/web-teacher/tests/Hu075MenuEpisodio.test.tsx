/**
 * HU-075 (ajuste de la verificación en navegador, 01/12): la pantalla de un
 * episodio («Cómo trabajó en este ejercicio» y su paso a paso) es trabajo
 * docente. El menú no tiene que abrir «Investigación» ni resaltar «Niveles
 * N1-N4» ahí: resalta «Cómo va cada alumno», que es de donde se llega.
 */
import { cleanup, screen, within } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import { montarPanel } from "./hu075/_hu075"
import { setupFetchMock } from "./_mocks"

const EP = "80000000-0000-0000-0000-0000000f6ae0"

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe("HU-075 · el menú en la pantalla del episodio", () => {
  for (const ruta of ["/episode-n-level", "/episode-timeline"]) {
    it(`${ruta} resalta «Cómo va cada alumno» y deja Investigación plegada`, async () => {
      window.localStorage.setItem("selectedComisionId", "11111111-1111-4111-8111-111111111111")
      setupFetchMock({
        "/api/v1/audit/episodes/": () => ({ id: EP, estado: "closed", events: [] }),
        "/n-level-distribution": () => ({
          episode_id: EP,
          labeler_version: "1.3.0",
          distribution_seconds: { N1: 1, N2: 1, N3: 1, N4: 1, meta: 1 },
          distribution_ratio: { N1: 0.2, N2: 0.2, N3: 0.2, N4: 0.2, meta: 0.2 },
          total_events_per_level: { N1: 1, N2: 1, N3: 1, N4: 1, meta: 1 },
          desanimo: [],
        }),
        "/api/v1/classifications/": { ok: false, status: 404, body: () => ({ detail: "no" }) },
      })
      montarPanel(`${ruta}?episodeId=${EP}`)
      const menu = await screen.findByRole("navigation")
      const activo = await within(menu).findByRole("button", { current: "page" })
      expect(activo).toHaveTextContent("Cómo va cada alumno")
      expect(within(menu).getByRole("button", { name: /Investigaci[oó]n/ })).toHaveAttribute(
        "aria-expanded",
        "false",
      )
    })
  }
})
