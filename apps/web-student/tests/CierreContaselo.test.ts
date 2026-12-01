/**
 * Bug de las corridas 03 y 04: la sugerencia del cierre decía «contátelo al
 * tutor». Lo correcto en voseo es «contáselo» (contá + se + lo).
 */
import { describe, expect, it } from "vitest"
import type { Classification } from "../src/lib/api"
import { buildPedagogicalFeedback } from "../src/pages/EpisodePage"

function superficial(): Classification {
  return {
    episode_id: "e",
    comision_id: "c",
    classifier_config_hash: "h",
    appropriation: "apropiacion_superficial",
    appropriation_reason: "",
    ct_summary: null,
    ccd_mean: null,
    ccd_orphan_ratio: null,
    cii_stability: null,
    cii_evolution: null,
    is_current: true,
    subgrupo: null,
    pasiva_por_sobreuso: false,
  } as unknown as Classification
}

describe("cierre · sugerencia de repasar con el tutor", () => {
  it("dice «contáselo», no «contátelo»", () => {
    const texto = buildPedagogicalFeedback(superficial()).sugerencias.join(" ")
    expect(texto).toContain("contáselo al tutor")
    expect(texto).not.toMatch(/contátelo/)
  })
})
