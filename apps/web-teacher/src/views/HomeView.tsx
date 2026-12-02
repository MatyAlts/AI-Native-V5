/**
 * Vista home del docente — rediseño v2 (layout dashboard 2026).
 *
 * Patrón:
 * - HERO con stats agregados (cifras grandes en mono + labels uppercase).
 * - GRID de cohortes con cards hover-lift, sparkline-mini y CTAs claros.
 * - SECCIÓN tools transversales como cards secundarias, no link list.
 *
 * Honestidad técnica:
 * - el endpoint /comisiones/mis devuelve solo IDs y código; los KPIs de
 *   progression, alertas, entregas sin corregir y pedidos de ayuda se enriquecen
 *   en paralelo (best-effort). Desde HU-075 la portada no muestra adversos.
 * - KPI "alertas" usa GET /api/v1/analytics/cohort/{id}/alerts-summary
 *   (ADR-022). Cohortes con N<5 estudiantes con slope computable → null
 *   (insufficient_data por k-anonymity, RN-131); UI muestra "—".
 */
import { HelpButton } from "@platform/ui"
import { useQueries, useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import {
  ArrowRight,
  CheckCircle2,
  ClipboardCheck,
  Download,
  FileText,
  LifeBuoy,
  TrendingDown,
  Users,
} from "lucide-react"
import { ComisionDelDocenteCard, type ComisionKpis } from "../components/ComisionDelDocenteCard"
import { comisionLabel } from "../components/ComisionSelector"
import {
  type CohortAlertsSummary,
  type Comision,
  comisionesApi,
  entregasDocenteApi,
  getCohortAlertsSummary,
  getCohortProgression,
  listarPedidosAyuda,
} from "../lib/api"
import { helpContent } from "../utils/helpContent"

interface Props {
  getToken: () => Promise<string | null>
}

interface ComisionWithKpis {
  comision: Comision
  displayName: string
  kpis: ComisionKpis
}

export function HomeView({ getToken }: Props) {
  // Lista de comisiones del docente. Query key estable → se cachea y comparte
  // con cualquier otra vista que liste "mis comisiones".
  const comisionesQuery = useQuery({
    queryKey: ["comisiones-mias"],
    queryFn: () => comisionesApi.listMine(getToken),
  })
  const comisiones = comisionesQuery.data?.items ?? []

  // Las 3 métricas por cohorte, cada una como query independiente con key
  // estable `["cohort-<métrica>", comisionId]`. Es la convención para el resto
  // de las vistas de cohorte (progression/adversarial/alerts): mismo dato →
  // misma key → mismo cache. useQueries dispara UN fetch por (comisión, métrica)
  // y lo dedupe/cachea dentro del staleTime del QueryClient, reemplazando el
  // patrón useState+useEffect que hacía 1+3×N requests EN CADA render (y
  // arriesgaba el loop 429). Ya no hay refetch por render — sólo al invalidar
  // la key o vencer el staleTime.
  const progressionQueries = useQueries({
    queries: comisiones.map((c) => ({
      queryKey: ["cohort-progression", c.id],
      queryFn: () => getCohortProgression(c.id, getToken),
    })),
  })
  // HU-075 (C02): entregas sin corregir por comisión, del mismo conteo que usa
  // Correcciones (`GET /entregas/conteos`). Es un aviso: si falla, la tarjeta
  // muestra «—» y la portada no se traba.
  const conteosQueries = useQueries({
    queries: comisiones.map((c) => ({
      queryKey: ["entregas-conteos", c.id, ""],
      queryFn: () => entregasDocenteApi.conteos({ comision_id: c.id }, getToken),
    })),
  })
  const alertsQueries = useQueries({
    queries: comisiones.map((c) => ({
      queryKey: ["cohort-alerts", c.id],
      queryFn: () => getCohortAlertsSummary(c.id, undefined, getToken),
    })),
  })

  // Pedidos de ayuda pendientes por comisión (change alumno-pide-ayuda-al-docente).
  // Query aparte y FUERA de `metricsPending`: es un aviso, no un KPI; si falla o
  // tarda, la card se pinta igual sin el contador.
  const pedidosAyudaQueries = useQueries({
    queries: comisiones.map((c) => ({
      queryKey: ["pedidos-ayuda-pendientes", c.id],
      queryFn: () => listarPedidosAyuda({ comision_id: c.id, estado: "pendiente" }, getToken),
    })),
  })

  // UX idéntica al patrón previo: skeleton único hasta que la lista y TODAS las
  // métricas de primera carga resuelven. Una métrica que falla degrada a null
  // por card (equivalente al Promise.allSettled anterior) sin bloquear el
  // render ni contar como "loading".
  const metricsPending =
    progressionQueries.some((q) => q.isLoading) || alertsQueries.some((q) => q.isLoading)
  const loading = comisionesQuery.isLoading || (comisiones.length > 0 && metricsPending)
  const error = comisionesQuery.error ? String(comisionesQuery.error) : null

  const enriched: ComisionWithKpis[] = comisiones.map((c, i) => {
    const prog = progressionQueries[i]?.data
    const alertsSummary = alertsQueries[i]?.data
    const alumnos = prog ? prog.n_students : null
    const episodiosSemana = prog ? prog.trajectories.reduce((a, t) => a + t.n_episodes, 0) : null
    const conteos = conteosQueries[i]?.data
    const sinCorregir = conteos ? conteos.submitted : null
    // ADR-022: KPI alertas = n estudiantes con al menos una alerta.
    // Si insufficient_data (N<5 k-anonymity) → null → UI muestra "—".
    const alertas: number | null =
      alertsSummary && !alertsSummary.insufficient_data && alertsSummary.alerts_summary
        ? alertsSummary.alerts_summary.students_with_any_alert
        : null
    const alertsBreakdown: CohortAlertsSummary | null = alertsSummary ?? null
    const pedidosAyudaPendientes = pedidosAyudaQueries[i]?.data?.meta.pendientes ?? null
    return {
      comision: c,
      displayName: comisionLabel(c),
      kpis: {
        alumnos,
        episodiosSemana,
        alertas,
        sinCorregir,
        pedidosAyudaPendientes,
        ...(alertsBreakdown ? { alertsBreakdown } : {}),
      },
    }
  })

  // `items` conserva la semántica del original: null mientras carga, array
  // cuando terminó — así todo el JSX de abajo queda intacto.
  const items = loading ? null : enriched

  return (
    <div className="page-enter space-y-10 max-w-7xl mx-auto">
      {/* ═══ HERO ═════════════════════════════════════════════════════ */}
      <header className="flex items-start justify-between gap-6 animate-fade-in-down">
        <div className="flex flex-col gap-1.5 min-w-0">
          <span className="text-[11px] uppercase tracking-[0.12em] font-semibold text-muted">
            Panel docente · Período en curso
          </span>
          <h1 className="text-3xl font-semibold tracking-tight text-ink leading-none">
            Tus comisiones
          </h1>
          <p className="text-sm text-muted leading-relaxed mt-1.5 max-w-xl">
            Lo que te espera hoy y cómo viene cada comisión: alumnos, entregas por corregir y
            pedidos de ayuda.
          </p>
        </div>
        <HelpButton title="Tus comisiones" content={helpContent.home} />
      </header>

      {/* ═══ PARA ATENDER HOY (C02) ═══════════════════════════════════ */}
      {items && items.length > 0 && <ParaAtenderHoy items={items} />}

      {/* ═══ LOADING SKELETON ═════════════════════════════════════════ */}
      {loading && (
        <div className="space-y-6 animate-fade-in">
          <div className="skeleton h-32 rounded-2xl" />
          <div className="space-y-4">
            <div className="skeleton h-28 rounded-xl" />
            <div className="skeleton h-28 rounded-xl" />
            <div className="skeleton h-28 rounded-xl" />
          </div>
        </div>
      )}

      {/* ═══ ERROR STATE ══════════════════════════════════════════════ */}
      {error && (
        <div className="rounded-xl border border-danger/30 bg-danger-soft p-5 animate-fade-in-up">
          <div className="text-sm font-semibold text-danger">No pudimos cargar tus comisiones</div>
          <div className="mt-2 font-mono text-xs text-danger/80 break-all">{error}</div>
        </div>
      )}

      {/* ═══ EMPTY STATE ══════════════════════════════════════════════ */}
      {items && items.length === 0 && !loading && (
        <div className="rounded-2xl border border-dashed border-border bg-surface p-10 max-w-2xl mx-auto text-center animate-fade-in-up">
          <div className="inline-flex items-center justify-center rounded-full bg-surface-alt p-4 mb-4">
            <Users className="h-7 w-7 text-muted" />
          </div>
          <h2 className="text-lg font-semibold text-ink mb-2">
            Todavía no tenés comisiones asignadas
          </h2>
          <p className="text-sm text-muted leading-relaxed max-w-sm mx-auto">
            El admin de tu facultad debe agregarte vía bulk-import (ADR-029) o crear una comisión
            desde web-admin asignándote el rol docente.
          </p>
        </div>
      )}

      {/* ═══ GRID DE COHORTES ════════════════════════════════════════ */}
      {items && items.length > 0 && (
        <section aria-label="Lista de comisiones">
          <div className="flex items-baseline justify-between mb-4">
            <h2 className="text-lg font-semibold tracking-tight text-ink">
              Tus comisiones{" "}
              <span className="ml-1 text-sm font-normal text-muted tabular-nums">
                {items.length}
              </span>
            </h2>
          </div>
          <ul className="grid grid-cols-1 lg:grid-cols-2 gap-5" data-testid="comisiones-list">
            {items.map((entry, idx) => (
              <li
                key={entry.comision.id}
                className="animate-fade-in-up"
                style={{ animationDelay: `${150 + idx * 50}ms` }}
              >
                <ComisionDelDocenteCard
                  comision={entry.comision}
                  displayName={entry.displayName}
                  kpis={entry.kpis}
                />
              </li>
            ))}
          </ul>
        </section>
      )}

      {/* ═══ SEÑALES DE ACOMPAÑAMIENTO ═══════════════════════════════ */}
      {items && items.length > 0 && <PedagogicalSignalsSection items={items} />}

      {/* ═══ TOOLS TRANSVERSALES ═════════════════════════════════════ */}
      {items && items.length > 0 && (
        <section
          className="pt-2 animate-fade-in-up animate-delay-300"
          aria-label="Herramientas transversales"
        >
          <h2 className="mb-4 text-lg font-semibold tracking-tight text-ink">
            Herramientas transversales
          </h2>
          <ul className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <ToolCard
              to="/templates"
              icon={<FileText className="h-4 w-4" />}
              title="Plantillas"
              description="Catálogo de TPs canónicos por materia"
            />
            <ToolCard
              to="/export"
              icon={<Download className="h-4 w-4" />}
              title="Exportar dataset"
              description="Datos académicos anonimizados (SHA-256+salt)"
            />
          </ul>
        </section>
      )}
    </div>
  )
}

/* ═══ Componentes locales ═══════════════════════════════════════════ */

/**
 * HU-075 (C02): lo que conviene mirar hoy, sumando todas las comisiones.
 * Pedidos de ayuda abiertos y entregas sin corregir, cada uno con su puerta.
 * El desánimo por comisión no tiene endpoint todavía: no se inventa.
 */
function ParaAtenderHoy({ items }: { items: ComisionWithKpis[] }) {
  const conPedidos = items.filter((e) => (e.kpis.pedidosAyudaPendientes ?? 0) > 0)
  const conEntregas = items.filter((e) => (e.kpis.sinCorregir ?? 0) > 0)
  const totalPedidos = conPedidos.reduce((s, e) => s + (e.kpis.pedidosAyudaPendientes ?? 0), 0)
  const totalEntregas = conEntregas.reduce((s, e) => s + (e.kpis.sinCorregir ?? 0), 0)
  const nada = totalPedidos === 0 && totalEntregas === 0
  return (
    <section
      aria-labelledby="para-atender-hoy"
      className="relative overflow-hidden rounded-2xl border border-border bg-surface p-7 shadow-[0_1px_3px_0_rgba(15,23,42,0.04)] animate-fade-in-up animate-delay-100"
    >
      <div
        aria-hidden="true"
        className="absolute left-0 top-0 bottom-0 w-1 bg-gradient-to-b from-accent-brand via-accent-brand to-accent-brand/40"
      />
      <h2 id="para-atender-hoy" className="text-lg font-semibold tracking-tight text-ink">
        Para atender hoy
      </h2>
      <p className="mt-0.5 text-xs text-muted">Lo más urgente, sumando todas tus comisiones.</p>
      {nada ? (
        <p className="mt-3 flex items-center gap-2 text-sm text-muted">
          <CheckCircle2 className="h-4 w-4 text-success" aria-hidden="true" />
          No hay pedidos de ayuda abiertos ni entregas esperando corrección.
        </p>
      ) : (
        <ul className="mt-5 grid gap-4 sm:grid-cols-2">
          {totalPedidos > 0 && (
            <li className="flex items-start gap-4 rounded-2xl border border-warning/30 bg-warning-soft/60 p-5">
              <span className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-surface text-warning shadow-sm">
                <LifeBuoy className="h-5 w-5" aria-hidden="true" />
              </span>
              <div className="min-w-0">
                <p className="text-ink">
                  <span className="block text-4xl font-semibold leading-none tracking-tight tabular-nums">
                    {totalPedidos}
                  </span>{" "}
                  <span className="mt-1.5 block text-sm font-medium">
                    {totalPedidos === 1 ? "pedido de ayuda" : "pedidos de ayuda"} sin responder
                  </span>
                </p>
                <ul className="mt-2 space-y-0.5">
                  {conPedidos.map((e) => (
                    <li key={e.comision.id}>
                      <Link
                        to="/pedidos-ayuda"
                        search={{ comisionId: e.comision.id }}
                        className="text-xs text-muted hover:text-ink hover:underline"
                      >
                        en {e.displayName} →
                      </Link>
                    </li>
                  ))}
                </ul>
              </div>
            </li>
          )}
          {totalEntregas > 0 && (
            <li className="flex items-start gap-4 rounded-2xl border border-accent-brand/20 bg-accent-brand-soft/60 p-5">
              <span className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-surface text-accent-brand-deep shadow-sm">
                <ClipboardCheck className="h-5 w-5" aria-hidden="true" />
              </span>
              <div className="min-w-0">
                <p className="text-ink">
                  <span className="block text-4xl font-semibold leading-none tracking-tight tabular-nums">
                    {totalEntregas}
                  </span>{" "}
                  <span className="mt-1.5 block text-sm font-medium">
                    {totalEntregas === 1 ? "entrega" : "entregas"} sin corregir
                  </span>
                </p>
                <ul className="mt-2 space-y-0.5">
                  {conEntregas.map((e) => (
                    <li key={e.comision.id}>
                      <Link
                        to="/correcciones"
                        search={{ comisionId: e.comision.id }}
                        className="text-xs text-muted hover:text-ink hover:underline"
                      >
                        en {e.displayName} →
                      </Link>
                    </li>
                  ))}
                </ul>
              </div>
            </li>
          )}
        </ul>
      )}
    </section>
  )
}

function ToolCard({
  to,
  icon,
  title,
  description,
}: {
  to: string
  icon: React.ReactNode
  title: string
  description: string
}) {
  return (
    <li>
      <Link
        to={to}
        className="hover-lift press-shrink group flex items-start gap-3 rounded-xl border border-border bg-surface p-4 transition-colors hover:border-accent-brand/40"
      >
        <span className="inline-flex h-8 w-8 items-center justify-center rounded-md bg-accent-brand-soft text-accent-brand-deep transition-colors group-hover:bg-accent-brand group-hover:text-white">
          {icon}
        </span>
        <div className="flex flex-col gap-0.5 min-w-0">
          <span className="text-sm font-medium text-ink leading-tight">{title}</span>
          <span className="text-xs text-muted leading-relaxed">{description}</span>
        </div>
      </Link>
    </li>
  )
}

/* ═══ Señales de acompañamiento (F7 · ADR-022 · ADR-053) ═════════════════
 *
 * Hace ACCIONABLES las alertas pedagógicas que el analytics ya calcula y que
 * hasta ahora sólo vivían en el KPI "alertas" del card + tooltip. Reusa el
 * `alertsBreakdown` que HomeView ya trae por comisión (getCohortAlertsSummary,
 * useQueries) — CERO fetch nuevo, no toca el 1+3×N resuelto en P-5.
 *
 * El resumen agregado NO trae pseudónimos (sólo conteos por tipo de señal),
 * así que el drill-down accionable es la progresión de la cohorte
 * (`/progression`), cuya tabla ya lleva a `StudentLongitudinalView` por alumno.
 * Traer el detalle por alumno acá exigiría 1 fetch extra por cohorte
 * (getStudentAlerts × N) — se evita a propósito (ver follow-up del reporte).
 *
 * Framing NO-reificante (ADR-053 §7.3 principios 4 y 5): son señales de
 * acompañamiento sobre la trayectoria RECIENTE en la cohorte (z-score, no ML,
 * no clínico). NO son un ranking ni una etiqueta del alumno. k-anonymity
 * (RN-131): `insufficient_data` → mensaje amable, nunca error.
 */
const SIGNAL_DEFS: {
  key: "regresion_vs_cohorte" | "bottom_quartile" | "slope_negativo_significativo"
  label: string
}[] = [
  { key: "regresion_vs_cohorte", label: "perdieron ritmo frente a la cohorte" },
  { key: "bottom_quartile", label: "en el cuartil que más cuesta sostener" },
  { key: "slope_negativo_significativo", label: "con una tendencia a la baja sostenida" },
]

function PedagogicalSignalsSection({ items }: { items: ComisionWithKpis[] }) {
  // Best-effort: si NINGUNA comisión resolvió su resumen de alertas (métrica
  // caída), no renderizamos la sección — el card ya degrada a "—". Evita un
  // "sin señales" engañoso cuando en realidad no hubo dato.
  const anyLoaded = items.some((e) => e.kpis.alertsBreakdown)
  if (!anyLoaded) return null

  const withSignals = items.filter((e) => {
    const s = e.kpis.alertsBreakdown?.alerts_summary
    return !!s && s.students_with_any_alert > 0
  })
  const insufficientCount = items.filter((e) => e.kpis.alertsBreakdown?.insufficient_data).length

  return (
    <section
      className="animate-fade-in-up animate-delay-200"
      aria-label="Señales de acompañamiento por comisión"
    >
      <div className="flex items-baseline justify-between mb-1.5">
        <h2 className="text-lg font-semibold tracking-tight text-ink">Señales de acompañamiento</h2>
        {withSignals.length > 0 && (
          <span className="text-[11px] text-muted">
            {withSignals.length} {withSignals.length === 1 ? "cohorte" : "cohortes"} a mirar
          </span>
        )}
      </div>
      <p className="text-xs text-muted leading-relaxed max-w-2xl mb-4">
        Trayectorias recientes que conviene acompañar. Son señales estadísticas frente a la propia
        cohorte (z-score, no un modelo predictivo):{" "}
        <strong className="font-medium text-ink/80">
          no son un ranking ni una etiqueta del alumno
        </strong>
        . Miralas junto a tu criterio docente.
      </p>

      {withSignals.length === 0 ? (
        <div className="rounded-xl border border-border bg-surface p-5 flex items-start gap-3">
          <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-success-soft text-success">
            <Users className="h-4 w-4" />
          </span>
          <div className="min-w-0">
            <p className="text-sm font-medium text-ink">
              Sin señales de acompañamiento esta semana
            </p>
            <p className="text-xs text-muted leading-relaxed mt-0.5">
              Ninguna de tus cohortes con datos suficientes muestra regresión, cuartil inferior ni
              tendencia a la baja.
              {insufficientCount > 0 && (
                <>
                  {" "}
                  {insufficientCount}{" "}
                  {insufficientCount === 1
                    ? "cohorte todavía no tiene"
                    : "cohortes todavía no tienen"}{" "}
                  suficientes datos longitudinales para calcular señales (privacidad, k-anonymity).
                </>
              )}
            </p>
          </div>
        </div>
      ) : (
        <>
          <ul className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {withSignals.map((entry) => (
              <SignalCohortCard key={entry.comision.id} entry={entry} />
            ))}
          </ul>
          {insufficientCount > 0 && (
            <p className="text-[11px] text-muted mt-3">
              {insufficientCount}{" "}
              {insufficientCount === 1 ? "cohorte más no tiene" : "cohortes más no tienen"}{" "}
              suficientes datos longitudinales para señales todavía (privacidad, k-anonymity).
            </p>
          )}
        </>
      )}
    </section>
  )
}

function SignalCohortCard({ entry }: { entry: ComisionWithKpis }) {
  const summary = entry.kpis.alertsBreakdown?.alerts_summary
  if (!summary) return null
  const active = SIGNAL_DEFS.filter((d) => summary[d.key] > 0)

  return (
    <li className="rounded-xl border border-border bg-surface overflow-hidden flex flex-col">
      <div className="p-4 flex-1">
        <div className="flex items-start justify-between gap-3 mb-3">
          <div className="min-w-0">
            <span className="font-mono text-[11px] uppercase tracking-wider text-muted px-2 py-0.5 rounded bg-surface-alt border border-border-soft">
              {entry.comision.codigo}
            </span>
            <h3 className="text-[15px] font-semibold text-ink leading-tight tracking-tight mt-2">
              {entry.displayName}
            </h3>
          </div>
          <span
            className="inline-flex items-center gap-1.5 text-warning shrink-0"
            title={`${summary.students_with_any_alert} alumnos con alguna señal en esta ventana`}
          >
            <TrendingDown className="h-4 w-4" aria-hidden="true" />
            <span className="font-mono text-lg font-semibold leading-none">
              {summary.students_with_any_alert}
            </span>
          </span>
        </div>
        <ul className="flex flex-col gap-2">
          {active.map((d) => (
            <li key={d.key} className="flex items-baseline gap-2.5 text-sm">
              <span className="font-mono text-xs font-semibold text-warning bg-warning-soft rounded px-1.5 py-0.5 min-w-[1.75rem] text-center shrink-0">
                {summary[d.key]}
              </span>
              <span className="text-ink/80 leading-snug">{d.label}</span>
            </li>
          ))}
        </ul>
      </div>
      <Link
        to="/progression"
        search={{ comisionId: entry.comision.id }}
        className="press-shrink inline-flex items-center justify-center gap-2 px-4 py-3 text-sm font-medium text-ink border-t border-border-soft hover:bg-accent-brand-soft hover:text-accent-brand-deep transition-colors"
      >
        Ver progresión y acompañar
        <ArrowRight className="h-3.5 w-3.5" />
      </Link>
    </li>
  )
}
