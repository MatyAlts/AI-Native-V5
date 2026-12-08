import { existsSync, readFileSync } from "node:fs"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"
/**
 * Aceptacion HU-101 · Textos y datos tecnicos que ve el alumno (orquestador,
 * antes de construir; el constructor NO la modifica). Origen: piloto de la
 * cohorte simulada del 08/12/2026 (HU-100, informe en la corrida 2026-12-08).
 * Juani (08/12): «armate todas las hu, manejalas vos».
 *
 * C01  El encabezado del episodio no muestra el id del episodio ni el nivel
 *      de actividad («N1 · lectura activa», «N2 · edición activa»...).
 * N01  El encabezado sigue mostrando el tiempo transcurrido, la Ayuda y
 *      «Seguir después» (no se borra el encabezado entero).
 * C02  El layout del alumno no muestra el pie «Datos de auditoría».
 * C03  Mi progreso dice «Ya llevás» (con tilde).
 * C04  Clerk habla en español: `src/lib/clerkEnEspanol.ts` exporta
 *      `localizacionClerk` (cerrar sesion = «Cerrar sesión») y `main.tsx` se lo
 *      pasa al `ClerkProvider` como `localization`. El boton del menu del
 *      usuario («Open user menu») se mira en navegador real en la demo.
 * C05  La Ayuda del ejercicio describe el flujo de hoy: no habla de elegir
 *      comision ni TP, del «selector», del CTR ni de «Haz clic»; sí de Probar,
 *      Ejecutar, el tutor y cerrar el ejercicio. Su titulo dice
 *      «Tutor socrático» con tilde, en todos los lugares donde se usa.
 * C06  En la unidad, el boton a la unidad que sigue dice «Siguiente unidad →»
 *      (no un «Siguiente →» que se confunde con el de los pasos de la intro).
 *
 * Fuera de alcance: el destello de «Unirte a una comisión» al entrar (alumno 5
 * del piloto) no se reprodujo leyendo `__root.tsx` ni con `/materias/mias`
 * fallando una vez; queda anotado en HISTORIAS.md para mirarlo en navegador.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import {
  Outlet,
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
} from "@tanstack/react-router"
import { cleanup, render, screen, within } from "@testing-library/react"
import type { ReactNode } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { EpisodeView } from "../../src/pages/EpisodePage"
import { helpContent } from "../../src/utils/helpContent"
import { UnidadView } from "../../src/views/UnidadView"
import { setupFetchMock } from "../_mocks"
import { resetMonacoMock } from "../_monacoMock"

const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "src")
const leer = (rel: string) => readFileSync(join(SRC, rel), "utf8")

const clerk = vi.hoisted(() => ({ signedIn: true, loaded: true }))
vi.mock("@clerk/clerk-react", () => ({
  useAuth: () => ({
    isLoaded: clerk.loaded,
    isSignedIn: clerk.loaded ? clerk.signedIn : undefined,
  }),
  useUser: () => ({
    isLoaded: true,
    user: clerk.signedIn
      ? {
          id: "user_hu101",
          fullName: "Alumno Prueba",
          firstName: "Alumno",
          lastName: "Prueba",
          primaryEmailAddress: { emailAddress: "alumno@utn.edu" },
        }
      : null,
  }),
  SignedOut: ({ children }: { children: ReactNode }) => (clerk.signedIn ? null : <>{children}</>),
  SignInButton: ({ children }: { children: ReactNode }) => <>{children}</>,
  SignUpButton: ({ children }: { children: ReactNode }) => <>{children}</>,
  UserButton: () => null,
}))

// ── Episodio ───────────────────────────────────────────────────────────

const TAREA_ID = "tp-hu101"
const EPISODIO_ID = "e1d2c3b4-aaaa-bbbb-cccc-0123456789ab"

function montarEpisodio() {
  setupFetchMock({
    "/resume": () => ({ ok: true }),
    [`/api/v1/tareas-practicas/${TAREA_ID}`]: () => ({
      id: TAREA_ID,
      codigo: "TP",
      titulo: "TP",
      enunciado: "x",
      fecha_inicio: null,
      fecha_fin: null,
      peso: "1.00",
      estado: "published",
      version: 1,
      inicial_codigo: null,
      language: "pseint",
      permite_pausa: true,
    }),
    [`/api/v1/episodes/${EPISODIO_ID}`]: () => ({
      episode_id: EPISODIO_ID,
      tarea_practica_id: TAREA_ID,
      comision_id: "com-1",
      estado: "open",
      opened_at: "2026-12-08T10:00:00Z",
      closed_at: null,
      last_code_snapshot: null,
      messages: [],
      notes: [],
    }),
  })
  return render(<EpisodeView episodeId={EPISODIO_ID} onExit={() => {}} />)
}

describe("HU-101 · encabezado del episodio", () => {
  beforeEach(() => {
    resetMonacoMock()
    window.sessionStorage.clear()
    window.localStorage.clear()
  })
  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
  })

  it("C01: sin id del episodio ni nivel de actividad", async () => {
    const vista = montarEpisodio()
    const header = await vista.findByTestId("episode-context-header")
    const texto = header.textContent ?? ""
    expect(texto).not.toContain(EPISODIO_ID.slice(0, 6))
    expect(texto).not.toContain(EPISODIO_ID.slice(-4))
    expect(texto).not.toMatch(/N[1-4]\s*·/)
    expect(texto).not.toMatch(/lectura activa|edición activa|ejecución activa|diálogo con el tutor/)
  })

  it("N01: el encabezado conserva tiempo, Ayuda y «Seguir después»", async () => {
    const vista = montarEpisodio()
    const header = await vista.findByTestId("episode-context-header")
    expect(header.textContent ?? "").toMatch(/\b\d+\s*s\b|\d{1,2}:\d{2}/)
    expect(within(header).getByTestId("pause-episode-button")).toBeTruthy()
    expect(within(header).getByRole("button", { name: /ayuda/i })).toBeTruthy()
  })
})

// ── Textos fijos ───────────────────────────────────────────────────────

describe("HU-101 · textos", () => {
  it("C03: Mi progreso dice «Ya llevás»", () => {
    const src = leer("pages/MiProgresoPage.tsx")
    expect(src).toContain("Ya llevás")
    expect(src).not.toContain("Ya llevas")
  })

  it("C04: Clerk en español y cableado en main.tsx", async () => {
    expect(existsSync(join(SRC, "lib", "clerkEnEspanol.ts"))).toBe(true)
    const ruta = "../../src/lib/clerkEnEspanol"
    const mod = await import(/* @vite-ignore */ ruta)
    const loc = mod.localizacionClerk as { userButton?: Record<string, string> }
    expect(loc.userButton?.action__signOut).toBe("Cerrar sesión")
    expect(leer("main.tsx")).toMatch(/<ClerkProvider[^>]*localization=\{localizacionClerk\}/s)
  })

  it("C05: la Ayuda del ejercicio describe el flujo de hoy", () => {
    const html = renderToStaticMarkup(helpContent.episode)
    const texto = html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ")
    for (const viejo of [
      /Seleccionar comisi/i,
      /Elegir TP/i,
      /Cambiar TP/i,
      /selector/i,
      /\bCTR\b/,
      /Haz clic/i,
    ]) {
      expect(texto).not.toMatch(viejo)
    }
    for (const hoy of [/Probar/, /Ejecutar/, /tutor/i, /Cerrar/]) {
      expect(texto).toMatch(hoy)
    }
    for (const archivo of ["routes/__root.tsx", "pages/EpisodePage.tsx"]) {
      expect(leer(archivo)).not.toContain('title="Tutor Socratico"')
    }
  })
})

// ── Unidad ─────────────────────────────────────────────────────────────

const COM = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
const U1 = "11111111-1111-1111-1111-111111111111"
const U2 = "22222222-2222-2222-2222-222222222222"
const unidad = (id: string, nombre: string, orden: number) => ({
  id,
  comision_id: COM,
  nombre,
  descripcion: null,
  orden,
  introduccion_html: "<p>intro</p>",
  fecha_apertura: null,
  declaraciones: [],
})

const MATERIA = {
  materia_id: "m1",
  codigo: "PRE",
  nombre: "Preuniversitario",
  comision_id: COM,
  comision_codigo: "C1",
  comision_nombre: "Comisión 1",
  horario_resumen: null,
  periodo_id: "p1",
  periodo_codigo: "2027-1",
  inscripcion_id: "i1",
  fecha_inscripcion: "2027-03-01",
}

describe("HU-101 · navegación entre unidades", () => {
  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
  })

  it("C06: el botón a la unidad que sigue dice «Siguiente unidad →»", async () => {
    setupFetchMock({
      [`/api/v1/comisiones/${COM}/bienvenida`]: () => ({ html: "" }),
      "/api/v1/materias/mias": () => ({ data: [MATERIA] }),
      "/api/v1/unidades": () => ({
        data: [unidad(U1, "Secuenciales", 0), unidad(U2, "Condicionales", 1)],
        meta: { cursor_next: null },
      }),
    })
    const root = createRootRoute({ component: () => <Outlet /> })
    const index = createRoute({
      getParentRoute: () => root,
      path: "/",
      component: () => (
        <UnidadView
          comisionId={COM}
          unidadId={U1}
          pestana="introduccion"
          getToken={async () => "t"}
          hoy="2027-03-10"
        />
      ),
    })
    const router = createRouter({
      routeTree: root.addChildren([index]),
      history: createMemoryHistory({ initialEntries: ["/"] }),
    })
    render(
      <QueryClientProvider
        client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
      >
        <RouterProvider router={router as never} />
      </QueryClientProvider>,
    )
    // Control: la unidad se dibujo y tiene vecina siguiente.
    expect(await screen.findByRole("heading", { name: /Secuenciales/ })).toBeTruthy()
    expect(screen.getByText(/Siguiente unidad\s*→/)).toBeTruthy()
    expect(screen.queryByText(/^Siguiente →$/)).toBeNull()
  })
})

// ── Layout del alumno ──────────────────────────────────────────────────

async function montarLayout() {
  vi.resetModules()
  vi.stubEnv("VITE_CLERK_PUBLISHABLE_KEY", "pk_test_hu101")
  const { routeTree } = await import("../../src/routeTree.gen")
  const router = createRouter({
    routeTree,
    history: createMemoryHistory({ initialEntries: ["/"] }),
    context: { getToken: async () => null },
  })
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={qc}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
}

describe("HU-101 · layout del alumno", () => {
  beforeEach(() => {
    Element.prototype.scrollIntoView = vi.fn()
    clerk.signedIn = true
    clerk.loaded = true
    window.localStorage.clear()
    vi.stubGlobal("location", {
      ...window.location,
      href: "http://localhost/",
      assign: vi.fn(),
      replace: vi.fn(),
      reload: vi.fn(),
    })
  })
  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
    vi.unstubAllEnvs()
    window.localStorage.clear()
  })

  it("C02: no se muestra el pie «Datos de auditoría»", async () => {
    setupFetchMock({
      "/api/v1/comisiones/mis": () => ({ data: [] }),
      "/api/v1/materias/mias": () => ({ data: [] }),
    })
    await montarLayout()
    // Control positivo: el layout esta montado.
    expect(await screen.findByText("Unirte a una comisión")).toBeTruthy()
    expect(screen.queryByText(/Datos de auditor/)).toBeNull()
  })
})
