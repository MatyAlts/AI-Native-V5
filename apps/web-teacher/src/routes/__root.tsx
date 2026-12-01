/**
 * Root layout del web-teacher (ADR-022, shape docente 2026-05-04).
 *
 * Layout vertical del chrome:
 *   header global (Plataforma N4 · UTN) + ComisionSelectorRouted + email
 *   [sidebar | main scrollable]
 *   AuditFooter compartido (mismo patron que web-student)
 *
 * El sidebar mantiene NAV_GROUPS con `selectedComisionId` en search params
 * para que las URLs sean shareable. Las views consumen el comisionId via
 * Route.useSearch().
 */
import { UserButton } from "@clerk/clerk-react"
import {
  AuditFooter,
  type NavGroup,
  type OnboardingFlow,
  OnboardingProvider,
  Sidebar,
  TourProvider,
  useTour,
} from "@platform/ui"
import {
  Outlet,
  createRootRouteWithContext,
  redirect,
  useNavigate,
  useRouterState,
} from "@tanstack/react-router"
import {
  BarChart3,
  BookOpen,
  Bot,
  CheckSquare,
  ClipboardList,
  Compass,
  Cpu,
  Download,
  FlaskConical,
  FolderOpen,
  GraduationCap,
  Group,
  Home,
  Inbox,
  Layers,
  LayoutTemplate,
  LifeBuoy,
  MessagesSquare,
  Microscope,
  PieChart,
  TrendingUp,
  Users,
} from "lucide-react"
import { type ReactNode, useCallback, useEffect } from "react"
import { BotonVerComoAlumno } from "../components/BotonVerComoAlumno"
import { ComisionSelectorRouted } from "../components/ComisionSelectorRouted"
import { type GrupoMenu, MenuDocente } from "../components/MenuDocente"
import { TenantSelector } from "../components/TenantSelector"
import { docenteOnboarding } from "../onboarding/docenteOnboarding"
import { type EstadoDocente, useEstadoDocente } from "../onboarding/estadoDocente"
import { docenteTour } from "../tour/docenteTour"

const HAS_CLERK = !!import.meta.env.VITE_CLERK_PUBLISHABLE_KEY

/**
 * Comision elegida en el selector, persistida por `ComisionSelectorRouted`. Es el
 * fallback cuando el search de la ruta actual no la trae (rutas con path param, o
 * recarga inicial sin search).
 */
function comisionGuardada(): string | null {
  return typeof window !== "undefined" ? window.localStorage.getItem("selectedComisionId") : null
}

export interface RouterContext {
  /** Función de auth, placeholder hasta integración Keycloak (F8). */
  getToken: () => Promise<string | null>
  /**
   * Lo resuelve `main.tsx` con `resolverAcceso` (design D13 del change
   * cibse-codificacion-ciega). `restringido` es un miembro de un estudio de
   * codificacion SIN comisiones: ve solo las dos secciones del estudio.
   * Ausente equivale a `completo` (dev sin Clerk, tests que no lo declaran).
   */
  modoAcceso?: "completo" | "restringido"
}

/** Rutas que existen en modo restringido. Cualquier otra redirige a Codificacion. */
export const RUTAS_MODO_RESTRINGIDO = ["/interrater", "/entrenamiento-recalibracion"] as const

/**
 * Menu del modo restringido. Mismos ids y etiquetas que en `NAV_GROUPS`: es el
 * mismo panel con menos puertas, no otra aplicacion.
 */
export const NAV_RESTRINGIDO: NavGroup[] = [
  {
    label: "Estudio de codificación",
    items: [
      {
        id: "/entrenamiento-recalibracion",
        label: "Entrenamiento-Recalibración",
        icon: GraduationCap,
      },
      { id: "/interrater", label: "Codificación (inter-jueces)", icon: Users },
    ],
  },
]

// Exportado SOLO para que un test pueda verificarlo. Ver
// `navegacionAlcanzable.test.ts`: hasta el 2026-08-28 la ruta /activeia
// existia completa y no estaba en ninguno de los 16 items, asi que solo se
// llegaba escribiendo la URL a mano. Un menu es de las pocas cosas que se
// verifican mirando, y por eso nadie lo miro.
//
// HU-075 (C01): un solo menú, sin interruptor Docente/Investigador. Lo del día
// a día arriba; lo de investigación en un grupo plegado al final, con las
// mismas rutas de siempre (N03: ninguna vista desaparece).
export const NAV_GROUPS: GrupoMenu[] = [
  {
    label: "Inicio",
    items: [{ id: "/", label: "Mis comisiones", icon: Home }],
  },
  {
    label: "Trabajo del docente",
    items: [
      { id: "/unidades", label: "Unidades", icon: Group },
      // HU-033: bienvenida e introduccion de cada unidad del campus del alumno.
      { id: "/campus", label: "Campus del curso", icon: LayoutTemplate },
      { id: "/ejercicios", label: "Banco de ejercicios", icon: BookOpen },
      { id: "/tareas-practicas", label: "Trabajos Prácticos", icon: ClipboardList },
      { id: "/materiales", label: "Materiales", icon: FolderOpen },
      { id: "/correcciones", label: "Correcciones", icon: CheckSquare },
      // Ayuda HUMANA: lo que los alumnos le piden al docente desde el ejercicio.
      { id: "/pedidos-ayuda", label: "Pedidos de ayuda", icon: LifeBuoy },
      // Va DEBAJO de Correcciones porque es su continuacion: acá el docente
      // conecta su cuenta de Active-IA y sincroniza las rubricas, que es lo
      // que habilita el boton "Corregir con IA". La ruta existio meses sin
      // puerta en el menu (ver `navegacionAlcanzable.test.ts`). El `comisionId`
      // lo arrastra el menu entre rutas (ver `carry` mas abajo).
      { id: "/activeia", label: "Active-IA", icon: Bot },
      { id: "/uso-ia", label: "Uso de IA", icon: Cpu },
    ],
  },
  {
    label: "Mis alumnos",
    items: [
      { id: "/progression", label: "Cómo avanza la clase", icon: BarChart3 },
      { id: "/student-longitudinal", label: "Cómo va cada alumno", icon: TrendingUp },
      { id: "/cohort-adversarial", label: "Uso del tutor", icon: MessagesSquare },
      { id: "/revision-cola", label: "Para revisar", icon: Inbox },
    ],
  },
  {
    label: "Investigación",
    plegable: true,
    icon: Microscope,
    items: [
      { id: "/cohort-quartiles", label: "Cuartiles", icon: PieChart },
      { id: "/episode-n-level", label: "Niveles N1-N4", icon: Layers },
      {
        id: "/entrenamiento-recalibracion",
        label: "Entrenamiento-Recalibración",
        icon: GraduationCap,
      },
      { id: "/interrater", label: "Codificación (inter-jueces)", icon: Users },
      { id: "/instrumentos-cohorte", label: "Instrumentos de investigación", icon: FlaskConical },
      { id: "/export", label: "Exportar datos", icon: Download },
    ],
  },
]

/**
 * Pantallas que no tienen item propio en el menu y se leen como parte de otro.
 * El episodio («Como trabajo en este ejercicio» y su paso a paso) es trabajo
 * docente: se llega desde el alumno, asi que resalta «Como va cada alumno» y no
 * abre «Investigacion» aunque `/episode-n-level` tambien figure ahi (HU-075).
 */
const RUTA_DEL_ITEM: Record<string, string> = {
  "/episode-n-level": "/student-longitudinal",
  "/episode-timeline": "/student-longitudinal",
}

/** Dispara el tour en el primer ingreso. Vive adentro del provider para poder usar el hook. */
function TourAutoStart() {
  const { maybeStart } = useTour()
  useEffect(() => {
    maybeStart(docenteTour)
  }, [maybeStart])
  return null
}

/**
 * Mismo flow, sin carteles. Es como apagamos el onboarding por estado mientras corre un
 * tour: los dos mecanismos son ciegos entre si, y el arbitraje corresponde a esta capa,
 * que es la unica que conoce a los dos.
 *
 * Conserva el `id` del flow real a proposito: es el prefijo de los descartes en
 * localStorage. Con otro id, alternar de uno al otro leeria un catalogo vacio y le
 * resucitaria al docente carteles que ya habia cerrado.
 */
const DOCENTE_SIN_CARTELES: OnboardingFlow<EstadoDocente> = {
  id: docenteOnboarding.id,
  hints: [],
}

/**
 * Onboarding por estado. Vive ADENTRO del TourProvider a proposito: necesita saber si
 * hay un tour corriendo para no abrir un cartel encima del recorrido guiado. Los dos
 * iluminan el mismo sidebar, asi que superpuestos no son el doble de ayuda: son ruido.
 */
function OnboardingDocente({
  comisionActivaId,
  route,
  children,
}: {
  comisionActivaId: string | null
  route: string
  children: ReactNode
}) {
  const { activo } = useTour()
  const estado = useEstadoDocente(comisionActivaId)
  return (
    <OnboardingProvider
      flow={activo ? DOCENTE_SIN_CARTELES : docenteOnboarding}
      estado={estado}
      route={route}
    >
      {children}
    </OnboardingProvider>
  )
}

/** Relanzar el tour a mano. El primer ingreso pasa una vez; las dudas vuelven. */
function TourRelanzar() {
  const { start, activo } = useTour()
  if (activo) return null
  return (
    <button
      type="button"
      onClick={() => start(docenteTour)}
      title="Ver el tour de nuevo"
      className="text-muted hover:text-ink focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-border-strong"
    >
      <Compass className="h-4 w-4" aria-hidden="true" />
      <span className="sr-only">Ver el tour de nuevo</span>
    </button>
  )
}

/**
 * Layout del modo restringido (design D13). NO monta `TourProvider`,
 * `OnboardingDocente`, `TourAutoStart`, `ComisionSelectorRouted`,
 * `TenantSelector` ni el menu docente: todos piden comisiones o empujan al
 * codificador hacia pantallas docentes que no le corresponden.
 */
function LayoutRestringido() {
  const navigate = useNavigate()
  const handleNavigate = useCallback((id: string) => navigate({ to: id as never }), [navigate])
  return (
    <div className="min-h-screen flex flex-col bg-canvas text-ink">
      <header
        data-testid="teacher-global-header"
        className="border-b border-border bg-white px-6 h-12 flex items-center justify-between gap-4 shrink-0"
      >
        <div className="flex items-center gap-3 min-w-0">
          <span
            aria-hidden="true"
            className="inline-block w-1.5 h-4 rounded-sm"
            style={{ backgroundColor: "var(--color-accent-brand)" }}
          />
          <h1 className="text-sm font-semibold tracking-tight text-ink">
            Plataforma N4 <span className="text-muted mx-1">·</span> Estudio de codificación
          </h1>
        </div>
        {HAS_CLERK && (
          <div className="flex items-center gap-3 shrink-0">
            <UserButton afterSignOutUrl="/teacher/" />
          </div>
        )}
      </header>
      <div className="flex-1 flex min-h-0">
        <Sidebar
          navGroups={NAV_RESTRINGIDO}
          headerLabel="Estudio"
          collapsedHeaderLabel="E"
          storageKey="web-teacher-sidebar-collapsed"
          activeItemId={window.location.pathname}
          onNavigate={handleNavigate}
        />
        <main className="flex-1 overflow-x-hidden overflow-y-auto bg-canvas">
          <Outlet />
        </main>
      </div>
    </div>
  )
}

function RootLayout() {
  const { modoAcceso } = Route.useRouteContext()
  if (modoAcceso === "restringido") return <LayoutRestringido />
  return <LayoutCompleto />
}

function LayoutCompleto() {
  const navigate = useNavigate()
  const search = useRouterState({
    select: (s) => s.location.search as Record<string, unknown>,
  })
  // Ruta actual sin el basepath del router (`/teacher`): es lo que los carteles del
  // onboarding comparan contra su `route`. El motor no conoce el router.
  const rutaActual = useRouterState({
    select: (s) => s.matches[s.matches.length - 1]?.fullPath ?? "/",
  })
  // Ruta actual sin basepath: decide el item activo del menu y despliega su grupo.
  const pathname = useRouterState({ select: (s) => s.location.pathname })
  const itemActivo = RUTA_DEL_ITEM[pathname] ?? pathname
  const searchComisionId = typeof search.comisionId === "string" ? search.comisionId : null
  // HU-075 (C01): ya no hay interruptor Docente/Investigador. Un valor viejo
  // guardado dejaba al docente atrapado en un modo que no puede cambiar.
  useEffect(() => {
    try {
      window.localStorage.removeItem("analytics-view-mode")
    } catch {
      /* sin localStorage no hay nada guardado */
    }
  }, [])
  const comisionActivaId = searchComisionId ?? comisionGuardada()
  const handleNavigate = useCallback(
    (id: string) => {
      // El sidebar navega entre rutas que requieren `comisionId` (search) y rutas
      // que no. Preservar el comisionId actual entre clicks evita el loop al home.
      // Fallback a localStorage cuando venimos de /comision/$id (path param) o de
      // recarga inicial sin search.
      const carry = searchComisionId ?? comisionGuardada()
      if (carry) {
        navigate({
          to: id as never,
          search: ((prev: Record<string, unknown>) => ({
            ...prev,
            comisionId: carry,
            // biome-ignore lint/suspicious/noExplicitAny: search update dinamico
          })) as any,
        })
        return
      }
      navigate({ to: id as never })
    },
    [navigate, searchComisionId],
  )

  // El tour usa EL MISMO navegador que el sidebar, y no uno propio: `navigate({ to })`
  // sin `search` DESCARTA los query params, y ahi vive el `comisionId` — el estado
  // global que consume `ComisionSelectorRouted` y del que dependen /ejercicios,
  // /tareas-practicas y /correcciones (sin el redirigen al home). Un tour con su
  // propio navegador le borraba al docente la comision elegida y se rebotaba solo.

  return (
    <TourProvider navigate={handleNavigate}>
      <OnboardingDocente comisionActivaId={comisionActivaId} route={rutaActual}>
        <TourAutoStart />
        <div className="min-h-screen flex flex-col bg-canvas text-ink">
          <header
            data-testid="teacher-global-header"
            className="border-b border-border bg-white px-6 h-12 flex items-center justify-between gap-4 shrink-0"
          >
            <div className="flex items-center gap-3 min-w-0">
              <span
                aria-hidden="true"
                className="inline-block w-1.5 h-4 rounded-sm"
                style={{ backgroundColor: "var(--color-accent-brand)" }}
              />
              <h1 className="text-sm font-semibold tracking-tight text-ink">
                Plataforma N4 <span className="text-muted mx-1">·</span> UTN
              </h1>
            </div>
            <div className="flex items-center gap-3 shrink-0">
              <BotonVerComoAlumno />
              <span className="w-px h-5 bg-border" aria-hidden="true" />
              <TourRelanzar />
              <span className="w-px h-5 bg-border" aria-hidden="true" />
              <TenantSelector />
              <span className="w-px h-5 bg-border" aria-hidden="true" />
              <ComisionSelectorRouted />
              {HAS_CLERK && (
                <>
                  <span className="w-px h-5 bg-border" aria-hidden="true" />
                  <UserButton afterSignOutUrl="/teacher/" />
                </>
              )}
            </div>
          </header>

          <div className="flex-1 flex min-h-0">
            <MenuDocente
              grupos={NAV_GROUPS}
              headerLabel="Panel docente"
              collapsedHeaderLabel="N4"
              storageKey="web-teacher-sidebar-collapsed"
              activeItemId={itemActivo}
              onNavigate={handleNavigate}
            />
            <main className="flex-1 overflow-x-hidden overflow-y-auto bg-canvas">
              <Outlet />
            </main>
          </div>

          <AuditFooter episodeId={null} classifierHash={null} />
        </div>
      </OnboardingDocente>
    </TourProvider>
  )
}

export const Route = createRootRouteWithContext<RouterContext>()({
  // El root corre su `beforeLoad` antes que el de cualquier hija: un codificador
  // que abre /progression vuelve a Codificacion antes de que esa ruta pida nada.
  beforeLoad: ({ context, location }) => {
    if (context.modoAcceso !== "restringido") return
    const permitida = (RUTAS_MODO_RESTRINGIDO as readonly string[]).includes(location.pathname)
    if (!permitida) throw redirect({ to: "/interrater" })
  },
  component: RootLayout,
  notFoundComponent: () => (
    <div className="flex-1 flex items-center justify-center p-8 min-h-screen">
      <div className="max-w-md text-center">
        <h1 className="text-2xl font-semibold text-ink">Vista no encontrada</h1>
        <p className="mt-2 text-sm text-muted">
          La URL que intentaste abrir no corresponde a ninguna vista del web-teacher.
        </p>
      </div>
    </div>
  ),
})
