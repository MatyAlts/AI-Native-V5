/**
 * Ayudas compartidas de la aceptación HU-075 (panel docente rearmado).
 * Escritas por el orquestador antes de construir: el constructor no las toca.
 *
 * - `ENDPOINTS_EXISTENTES`: los endpoints que el web-teacher ya llamaba en
 *   `main` 85d76fc (sacados con rg de `src/`). N01: el panel rearmado no
 *   inventa endpoints; cualquier URL `/api/...` pedida en estas pruebas tiene
 *   que caer en alguno de estos patrones.
 * - `montarPanel`: el router REAL (`routeTree.gen`) con memory history, como
 *   `rootModoRestringido.test.tsx`.
 * - `palabrasSinTilde`: C08, palabras que el panel escribía sin tilde.
 */
import { ConfirmProvider } from "@platform/ui"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { RouterProvider, createMemoryHistory, createRouter } from "@tanstack/react-router"
import { render } from "@testing-library/react"
import { expect, vi } from "vitest"
import { routeTree } from "../../src/routeTree.gen"

/** Rutas (sin query) de los endpoints que ya existían. `{}` = un segmento. */
export const ENDPOINTS_EXISTENTES: readonly string[] = [
  // rotar-codigo-de-invitacion (28/12/2026): endpoint nuevo autorizado, el
  // docente genera un código de invitación nuevo para su comisión.
  "/api/v1/comisiones/{}/invite-code/rotate",
  // HU-085 (03/12/2026): endpoint nuevo autorizado, quién declaró antes del TP.
  "/api/v1/unidades/{}/declaraciones",
  // HU-088 (03/12/2026): endpoint nuevo autorizado, propone la devolución sin persistir.
  "/api/v1/entregas/{}/devolucion-propuesta",
  // concurrencia-correcciones-docentes (14/12/2026): endpoint nuevo autorizado, el
  // cartel "X la esta corrigiendo" (PUT/DELETE, no le escribe nada al alumno).
  "/api/v1/entregas/{}/presencia",
  "/api/v1/activeia/credenciales",
  "/api/v1/activeia/tp/{}/sincronizacion",
  "/api/v1/activeia/tp/{}/sincronizar",
  "/api/v1/analytics/cohort/{}/adversarial-events",
  "/api/v1/analytics/cohort/{}/alerts-summary",
  "/api/v1/analytics/cohort/{}/cii-quartiles",
  "/api/v1/analytics/cohort/{}/episodes/resumen",
  "/api/v1/analytics/cohort/export",
  "/api/v1/analytics/cohort/export/{}/download",
  "/api/v1/analytics/cohort/export/{}/status",
  "/api/v1/analytics/cohort/{}/integrity-events",
  "/api/v1/analytics/cohort/{}/progression",
  "/api/v1/analytics/episode/{}/n-level-distribution",
  "/api/v1/analytics/interrater/aggregate",
  "/api/v1/analytics/kappa",
  "/api/v1/analytics/kappa/sample",
  "/api/v1/analytics/student/{}/alerts",
  "/api/v1/analytics/student/{}/cii-evolution-longitudinal",
  "/api/v1/analytics/student/{}/episodes",
  "/api/v1/audit/episodes/{}",
  "/api/v1/audit/episodes/{}/verify",
  "/api/v1/byok/keys",
  "/api/v1/byok/keys/{}/usage",
  "/api/v1/carreras",
  "/api/v1/classifications/{}",
  "/api/v1/classifications/{}/review",
  "/api/v1/classifications/review-queue",
  "/api/v1/comisiones",
  "/api/v1/comisiones/mis",
  "/api/v1/comisiones/{}/bienvenida",
  "/api/v1/comisiones/{}/students/profiles",
  "/api/v1/ejercicios",
  "/api/v1/ejercicios/{}",
  "/api/v1/ejercicios/generate",
  "/api/v1/entregas",
  "/api/v1/entregas/conteos",
  "/api/v1/entregas/{}",
  "/api/v1/entregas/{}/artefacto",
  "/api/v1/entregas/{}/calificacion",
  "/api/v1/entregas/{}/calificar",
  "/api/v1/entregas/{}/correccion-ia",
  "/api/v1/entregas/{}/correccion-ia/{}",
  "/api/v1/entregas/{}/correccion-ia/{}/pdf",
  "/api/v1/entregas/{}/return",
  "/api/v1/executions",
  "/api/v1/executions/{}",
  "/api/v1/facultades",
  "/api/v1/instrumentos/cuestionario-ia/{}/summary",
  "/api/v1/instrumentos/pretest-autoeficacia/{}/summary",
  "/api/v1/instrumentos/transferencia/{}/summary",
  "/api/v1/interrater/**",
  "/api/v1/materiales",
  "/api/v1/materiales/**",
  "/api/v1/materias",
  "/api/v1/pedidos-ayuda",
  "/api/v1/pedidos-ayuda/{}/resolver",
  "/api/v1/periodos",
  "/api/v1/planes",
  "/api/v1/plantillas-campus",
  "/api/v1/plantillas-campus/{}/aplicar",
  "/api/v1/tareas-practicas",
  "/api/v1/tareas-practicas/{}",
  "/api/v1/tareas-practicas/{}/archive",
  "/api/v1/tareas-practicas/{}/ejercicios",
  "/api/v1/tareas-practicas/{}/ejercicios/{}",
  "/api/v1/tareas-practicas/generate",
  "/api/v1/tareas-practicas/{}/new-version",
  "/api/v1/tareas-practicas/{}/publish",
  "/api/v1/tareas-practicas/{}/versions",
  "/api/v1/tareas-practicas-templates",
  "/api/v1/tareas-practicas-templates/{}",
  "/api/v1/tareas-practicas-templates/{}/archive",
  "/api/v1/tareas-practicas-templates/{}/instances",
  "/api/v1/tareas-practicas-templates/{}/new-version",
  "/api/v1/tareas-practicas-templates/{}/prompt",
  "/api/v1/tareas-practicas-templates/{}/publish",
  "/api/v1/tareas-practicas-templates/{}/versions",
  "/api/v1/unidades",
  "/api/v1/unidades/{}",
  "/api/v1/unidades/reorder",
  "/api/v1/universidades",
  "/api/v1/universidades/mine",
  "/api/v1/users/me/profile",
]

function aRegex(patron: string): RegExp {
  const cuerpo = patron
    .split("/")
    .map((seg) =>
      seg === "{}" ? "[^/]+" : seg === "**" ? ".+" : seg.replace(/[.*+?^$()|[\]\\]/g, "\\$&"),
    )
    .join("/")
  return new RegExp(`^${cuerpo}$`)
}

const REGEXES = ENDPOINTS_EXISTENTES.map(aRegex)

/** Ruta sin origen ni query. */
export function rutaDe(url: string): string {
  const sinOrigen = url.replace(/^https?:\/\/[^/]+/, "")
  return sinOrigen.split("?")[0] ?? sinOrigen
}

/** URLs `/api/` que no corresponden a ningún endpoint que ya existía. */
export function endpointsNuevos(urls: readonly string[]): string[] {
  return urls
    .map(rutaDe)
    .filter((r) => r.startsWith("/api/"))
    .filter((r) => !REGEXES.some((re) => re.test(r)))
}

/** Plantilla `/api/v1/x/${id}` → ¿la cubre la lista? (para el escaneo estático). */
export function plantillaConocida(plantilla: string): boolean {
  // `${qs}` pegado al final de un segmento es la query: se saca. Un `${id}`
  // que ocupa el segmento entero es un parámetro de ruta.
  const ruta = rutaDe(plantilla.replace(/(?<=[^/])\$\{[^}]*\}/g, "").replace(/\$\{[^}]*\}/g, "X"))
  return REGEXES.some((re) => re.test(ruta)) || ruta.endsWith("/*")
}

/** URLs que pidió el `fetch` stubeado hasta ahora. */
export function urlsPedidas(): string[] {
  const f = globalThis.fetch as unknown as { mock?: { calls: unknown[][] } }
  return (f.mock?.calls ?? []).map(([u]) =>
    typeof u === "string" ? u : u instanceof URL ? u.toString() : String((u as Request).url ?? u),
  )
}

/** N01 aplicado a una prueba montada. */
export function esperarSoloEndpointsExistentes(): void {
  const nuevos = endpointsNuevos(urlsPedidas())
  expect(nuevos, `endpoints que no existían en main: ${nuevos.join(", ")}`).toEqual([])
}

/**
 * Envuelve el fetch stubeado para registrar método y body (para saber si
 * se llamó a un POST). Devuelve la lista viva.
 */
export function registrarPedidos(): { url: string; method: string }[] {
  const pedidos: { url: string; method: string }[] = []
  const base = globalThis.fetch
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string | URL | Request, init?: RequestInit) => {
      pedidos.push({ url: String(url), method: (init?.method ?? "GET").toUpperCase() })
      return (base as typeof fetch)(url as never, init)
    }),
  )
  return pedidos
}

/** Router real con memory history (modo completo). */
export function montarPanel(ruta: string) {
  const router = createRouter({
    routeTree,
    history: createMemoryHistory({ initialEntries: [ruta] }),
    context: { getToken: async () => null, modoAcceso: "completo" },
  })
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  render(
    <QueryClientProvider client={queryClient}>
      <ConfirmProvider>
        <RouterProvider router={router} />
      </ConfirmProvider>
    </QueryClientProvider>,
  )
  return router
}

/**
 * C08: palabras que el panel escribía sin tilde (análisis de la corrida 06,
 * sección d). Se buscan como palabra entera, sin distinguir mayúsculas.
 * Los datos de prueba de este directorio no las usan, así que si aparecen
 * las puso la interfaz.
 */
export const SIN_TILDE: readonly string[] = [
  "sesion",
  "correccion",
  "revision",
  "apropiacion",
  "autonomia",
  "verificacion",
  "verbalizacion",
  "justificacion",
  "experimentacion",
  "evolucion",
  "clasificacion",
  "calificacion",
  "codigo",
  "rubrica",
  "todavia",
  "ningun",
  "analitico",
  "oraculo",
  "comprension",
  "solucion",
]

export function palabrasSinTilde(texto: string): string[] {
  return SIN_TILDE.filter((p) =>
    new RegExp(`(?<![\\p{L}\\p{N}_])${p}(?![\\p{L}\\p{N}_])`, "iu").test(texto),
  )
}

/** Un UUID completo o su prefijo de 8 + guion. */
export const PARECE_UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}/i

/** `a` aparece antes que `b` en el documento. */
export function vaAntes(a: Element, b: Element): boolean {
  return (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0
}
