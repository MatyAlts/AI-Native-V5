/**
 * Aceptación HU-075 · C01 y N03 (orquestador, antes de construir; el
 * constructor no la modifica).
 *
 * C01  Sin interruptor Docente/Investigador. Un solo menú: «Inicio»,
 *      «Trabajo del docente», «Mis alumnos» («Cómo avanza la clase» =
 *      Progresión, «Uso del tutor» = Intentos adversos, «Para revisar» = Cola
 *      de revisión) y una sección plegada «Investigación» con Cuartiles,
 *      Niveles N1-N4, Entrenamiento, Codificación e Instrumentos.
 * N03  Ninguna vista de investigación desaparece: todas siguen alcanzables
 *      desde «Investigación».
 *
 * Contrato observable que fija esta prueba (el resto es libre):
 *   - «Investigación» es un botón con `aria-expanded`; arranca en "false" y
 *     sus vistas no están visibles hasta desplegarlo.
 *   - Cada vista se abre con un botón o enlace del menú cuyo nombre contiene
 *     la etiqueta del contrato, y navegar cambia la ruta a la de siempre.
 *
 * Se monta el router REAL (`routeTree.gen`), como `rootModoRestringido.test.tsx`.
 */
import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { setupFetchMock } from "../_mocks"
import { esperarSoloEndpointsExistentes, montarPanel } from "./_hu075"

const COMISION = "11111111-1111-4111-8111-111111111111"

beforeEach(() => {
  window.localStorage.clear()
  window.localStorage.setItem("selectedComisionId", COMISION)
  setupFetchMock({
    "/api/v1/interrater/estudios/mis-membresias": () => [],
    "/api/v1/comisiones/mis": () => ({
      data: [
        {
          id: COMISION,
          tenant_id: "t1",
          materia_id: "m1",
          periodo_id: "p1",
          codigo: "C1",
          nombre: "Prog 1 · Pruebas",
          cupo_maximo: 30,
          horario: {},
          ai_budget_monthly_usd: "10.00",
          curso_config_hash: null,
          created_at: "2026-03-01T00:00:00Z",
          deleted_at: null,
        },
      ],
      meta: { cursor_next: null },
    }),
  })
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

async function nav() {
  return screen.findByRole("navigation")
}

/** Un control del menú (botón o enlace) por nombre. */
function itemDelMenu(menu: HTMLElement, nombre: RegExp): HTMLElement | null {
  return (
    within(menu).queryByRole("button", { name: nombre }) ??
    within(menu).queryByRole("link", { name: nombre })
  )
}

function botonInvestigacion(menu: HTMLElement): HTMLElement {
  const b = within(menu).getByRole("button", { name: /Investigaci[oó]n/ })
  return b
}

function desplegarInvestigacion(menu: HTMLElement) {
  const b = botonInvestigacion(menu)
  if (b.getAttribute("aria-expanded") !== "true") fireEvent.click(b)
}

const VISTAS_INVESTIGACION: ReadonlyArray<[RegExp, string]> = [
  [/Cuartiles/, "/cohort-quartiles"],
  [/Niveles N1-N4/, "/episode-n-level"],
  [/Entrenamiento/, "/entrenamiento-recalibracion"],
  [/Codificaci[oó]n/, "/interrater"],
  [/Instrumentos/, "/instrumentos-cohorte"],
]

describe("HU-075 C01 · un solo modo", () => {
  it("C01 no hay interruptor Docente/Investigador en ninguna parte del panel", async () => {
    montarPanel("/interrater-admin")
    await nav()
    await new Promise((r) => setTimeout(r, 50))
    expect(screen.queryByRole("radiogroup", { hidden: true })).toBeNull()
    expect(screen.queryByText(/Investigador/)).toBeNull()
    esperarSoloEndpointsExistentes()
  })
})

describe("HU-075 C01 · el menú nuevo", () => {
  it("C01 tiene las secciones Inicio, Trabajo del docente, Mis alumnos e Investigación", async () => {
    montarPanel("/interrater-admin")
    const menu = await nav()
    for (const seccion of [/Inicio/, /Trabajo del docente/, /Mis alumnos/, /Investigaci[oó]n/]) {
      expect(within(menu).getAllByText(seccion).length).toBeGreaterThan(0)
    }
    // La sección vieja «Análisis» mezclaba docencia e investigación.
    expect(within(menu).queryByText(/^An[aá]lisis$/)).toBeNull()
  })

  it("C01 «Mis alumnos» tiene Cómo avanza la clase, Uso del tutor y Para revisar, y llevan a las rutas de siempre", async () => {
    const casos: ReadonlyArray<[RegExp, string]> = [
      [/C[oó]mo avanza la clase/, "/progression"],
      [/Uso del tutor/, "/cohort-adversarial"],
      [/Para revisar/, "/revision-cola"],
    ]
    for (const [nombre, ruta] of casos) {
      const router = montarPanel("/interrater-admin")
      const menu = await nav()
      const item = itemDelMenu(menu, nombre)
      expect(item, `falta «${nombre.source}» en el menú`).not.toBeNull()
      fireEvent.click(item as HTMLElement)
      await waitFor(() => expect(router.state.location.pathname).toBe(ruta))
      cleanup()
    }
  })

  it("C01 los nombres viejos ya no están en el menú", async () => {
    montarPanel("/interrater-admin")
    const menu = await nav()
    expect(menu.textContent).not.toMatch(/Intentos adversos/)
    expect(menu.textContent).not.toMatch(/Cola de revisi[oó]n/)
  })

  it("C01 «Investigación» arranca plegada y al desplegarla muestra sus cinco vistas", async () => {
    montarPanel("/interrater-admin")
    const menu = await nav()
    const boton = botonInvestigacion(menu)
    expect(boton).toHaveAttribute("aria-expanded", "false")
    for (const [nombre] of VISTAS_INVESTIGACION) {
      const item = itemDelMenu(menu, nombre)
      // Plegada = no está en el DOM, o está pero oculta.
      if (item !== null) expect(item).not.toBeVisible()
    }
    fireEvent.click(boton)
    expect(botonInvestigacion(menu)).toHaveAttribute("aria-expanded", "true")
    for (const [nombre] of VISTAS_INVESTIGACION) {
      const item = itemDelMenu(menu, nombre)
      expect(item, `falta «${nombre.source}» en Investigación`).not.toBeNull()
      expect(item).toBeVisible()
    }
  })
})

describe("HU-075 N03 · ninguna vista de investigación desaparece", () => {
  for (const [nombre, ruta] of VISTAS_INVESTIGACION) {
    it(`N03 ${ruta} se alcanza desde Investigación`, async () => {
      const router = montarPanel("/interrater-admin")
      const menu = await nav()
      desplegarInvestigacion(menu)
      const item = itemDelMenu(menu, nombre)
      expect(item, `falta «${nombre.source}» en Investigación`).not.toBeNull()
      fireEvent.click(item as HTMLElement)
      await waitFor(() => expect(router.state.location.pathname).toBe(ruta))
    })
  }

  it("N03 las rutas de investigación siguen registradas (no caen en «Vista no encontrada»)", async () => {
    for (const [, ruta] of VISTAS_INVESTIGACION) {
      const router = montarPanel(`${ruta}?comisionId=${COMISION}`)
      await waitFor(() => expect(router.state.status).toBe("idle"))
      expect(router.state.matches.some((m) => m.fullPath === ruta)).toBe(true)
      expect(screen.queryByText("Vista no encontrada")).toBeNull()
      cleanup()
    }
  })
})
