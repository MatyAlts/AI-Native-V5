/**
 * Card por comisión del docente — rediseño v2 (layout 2026).
 *
 * Patrón: card con hover-lift + jerarquía visual fuerte (kicker · headline ·
 * KPIs grid 2x2 con valores en mono · CTAs en footer). Acento vertical Stack
 * Blue en el borde izquierdo para identificar comisiones rápido al escanear.
 *
 * Honestidad técnica: cuando el cohort tiene N=0 episodios o N<3 estudiantes
 * con datos, los KPIs muestran "—" en color muted (PRODUCT.md auditabilidad).
 */
import { Modal } from "@platform/ui"
import { Link } from "@tanstack/react-router"
import { ArrowRight, ClipboardCheck, LifeBuoy, RefreshCw, Users } from "lucide-react"
import { useEffect, useState } from "react"
import type { CohortAlertsSummary, Comision } from "../lib/api"

/** Cuánto queda a la vista el aviso de «Código nuevo» antes de irse solo. */
const AVISO_CODIGO_NUEVO_MS = 8000

export interface ComisionKpis {
  alumnos: number | null
  episodiosSemana: number | null
  alertas: number | null
  /**
   * HU-075: entregas `submitted` (sin corregir) de `GET /entregas/conteos`.
   * Opcional: sin el dato la celda muestra «—».
   */
  sinCorregir?: number | null
  /** Errores de la plataforma sin responder (HU-076; null/0 = no se muestra nada). */
  pedidosAyudaPendientes?: number | null
  // Breakdown opcional para tooltip del KPI alertas (ADR-022). Cuando es
  // `insufficient_data=true` la card muestra "—" + tooltip explicando
  // k-anonymity. Cuando hay data, tooltip lista counts por tipo.
  alertsBreakdown?: CohortAlertsSummary
}

export interface ComisionDelDocenteCardProps {
  comision: Comision
  displayName: string
  kpis: ComisionKpis
  /**
   * Genera un código de invitación nuevo y lo devuelve. Con esta prop, y si la
   * tarjeta muestra un código, aparece el botón «Generar código nuevo».
   */
  onRotarCodigo?: () => Promise<string>
}

type Rotacion =
  | { fase: "reposo" }
  | { fase: "confirmando" }
  | { fase: "generando" }
  | { fase: "listo"; codigo: string }
  | { fase: "error" }

export function ComisionDelDocenteCard({
  comision,
  displayName,
  kpis,
  onRotarCodigo,
}: ComisionDelDocenteCardProps) {
  const [rotacion, setRotacion] = useState<Rotacion>({ fase: "reposo" })
  // El código que se muestra: el recién generado, si lo hay, hasta que la lista
  // de comisiones traiga el nuevo.
  const codigo = rotacion.fase === "listo" ? rotacion.codigo : (comision.invite_code ?? null)
  const recien = rotacion.fase === "listo"
  const modalAbierto = rotacion.fase === "confirmando" || rotacion.fase === "generando"

  useEffect(() => {
    if (rotacion.fase !== "listo") return
    const t = setTimeout(() => setRotacion({ fase: "reposo" }), AVISO_CODIGO_NUEVO_MS)
    return () => clearTimeout(t)
  }, [rotacion])

  const generar = async () => {
    if (!onRotarCodigo) return
    setRotacion({ fase: "generando" })
    try {
      setRotacion({ fase: "listo", codigo: await onRotarCodigo() })
    } catch {
      setRotacion({ fase: "error" })
    }
  }

  const horarioStr = (() => {
    const horario = comision.horario as Record<string, unknown>
    if (typeof horario?.resumen === "string") return horario.resumen
    return null
  })()

  const hasActividad = kpis.episodiosSemana !== null && kpis.episodiosSemana > 0

  return (
    <article
      data-testid="comision-card"
      data-comision-id={comision.id}
      className="hover-lift group relative overflow-hidden rounded-2xl border border-border bg-surface shadow-[0_1px_3px_0_rgba(15,23,42,0.04)] flex flex-col h-full"
    >
      {/* Acento vertical brand a la izquierda */}
      <div
        aria-hidden="true"
        className="absolute left-0 top-0 bottom-0 w-1 bg-accent-brand/0 group-hover:bg-accent-brand transition-colors duration-200"
      />

      <div className="p-6 flex-1">
        {/* ═══ Kicker ═══ */}
        <div className="flex items-start justify-between gap-3 mb-4">
          <div className="flex items-center gap-2 min-w-0">
            <span
              className="font-mono text-[11px] uppercase tracking-wider text-muted px-2 py-0.5 rounded bg-surface-alt border border-border-soft"
              data-testid="comision-card-kicker"
            >
              {comision.codigo}
            </span>
            {horarioStr && <span className="text-[11px] text-muted truncate">{horarioStr}</span>}
          </div>
          {codigo && (
            <span
              data-testid="comision-card-invitacion"
              className={`inline-flex items-stretch rounded-md border ${
                recien
                  ? "border-success/35 bg-success-soft text-success"
                  : "border-accent-brand/20 bg-accent-brand/10 text-accent-brand"
              }`}
            >
              <span
                className="font-mono text-xs font-semibold px-2 py-1"
                title="Código de invitación para alumnos"
                data-testid="comision-card-codigo"
              >
                {codigo}
              </span>
              {onRotarCodigo && (
                <button
                  type="button"
                  onClick={() => setRotacion({ fase: "confirmando" })}
                  aria-label="Generar código nuevo"
                  title="Generar código nuevo"
                  data-testid="comision-card-rotar-codigo"
                  className={`press-shrink grid w-7 place-items-center rounded-r-[5px] border-l transition-colors duration-150 ease-out focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-brand focus-visible:ring-offset-2 focus-visible:ring-offset-surface ${
                    recien
                      ? "border-success/35 hover:bg-success/10"
                      : "border-accent-brand/20 hover:bg-accent-brand/15"
                  }`}
                >
                  <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              )}
            </span>
          )}
          {/* Indicador de estado (puntito) */}
          <span
            className={`inline-flex items-center gap-1 text-[10px] font-medium uppercase tracking-wide ${hasActividad ? "text-success" : "text-muted-soft"}`}
            title={hasActividad ? "Actividad esta semana" : "Sin actividad reciente"}
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${hasActividad ? "bg-success animate-pulse-soft" : "bg-muted-soft"}`}
            />
            {hasActividad ? "activa" : "sin actividad"}
          </span>
        </div>

        {rotacion.fase === "listo" && (
          <output
            data-testid="comision-card-codigo-nuevo"
            className="mb-4 block rounded-md border border-success/30 bg-success-soft px-2.5 py-2 text-[12.5px] leading-normal text-success"
          >
            Código nuevo: <b>{rotacion.codigo}</b>. El anterior ya no sirve.
          </output>
        )}
        {rotacion.fase === "error" && (
          <p
            role="alert"
            data-testid="comision-card-codigo-error"
            className="mb-4 rounded-md border border-danger/30 bg-danger-soft px-2.5 py-2 text-[12.5px] leading-normal text-danger"
          >
            No se pudo generar el código nuevo. El código sigue siendo {codigo}. Probá de nuevo.
          </p>
        )}

        {/* ═══ Headline ═══ */}
        <h3 className="text-lg font-semibold text-ink leading-snug tracking-tight mb-6">
          {displayName}
        </h3>

        {/* ═══ KPIs grid 2x2 ═══ */}
        <dl
          className="grid grid-cols-2 gap-x-4 gap-y-5 sm:grid-cols-4 mb-1"
          data-testid="comision-card-kpis"
        >
          <KpiCell value={kpis.alumnos} label="alumnos" tone="default" />
          <KpiCell
            value={kpis.sinCorregir ?? null}
            label="sin corregir"
            tone={(kpis.sinCorregir ?? 0) > 0 ? "brand" : "default"}
          />
          <KpiCell value={kpis.episodiosSemana} label="episodios" sublabel="sem." tone="default" />
          <KpiCell
            value={kpis.alertas}
            label="alertas"
            tone={kpis.alertas !== null && kpis.alertas > 0 ? "warning" : "default"}
            {...(() => {
              const t = buildAlertsTooltip(kpis.alertsBreakdown)
              return t ? { title: t } : {}
            })()}
            testId="comision-card-kpi-alertas"
          />
        </dl>
      </div>

      {/* ═══ Errores de la plataforma sin responder (solo si hay) ═══ */}
      {kpis.pedidosAyudaPendientes != null && kpis.pedidosAyudaPendientes > 0 && (
        <Link
          to="/pedidos-ayuda"
          search={{ comisionId: comision.id }}
          data-testid="comision-card-pedidos-ayuda"
          className="press-shrink inline-flex items-center gap-2 border-t border-border-soft bg-warning-soft px-6 py-3 text-sm font-medium text-warning hover:underline"
        >
          <LifeBuoy className="h-4 w-4" aria-hidden="true" />
          {kpis.pedidosAyudaPendientes}{" "}
          {kpis.pedidosAyudaPendientes === 1
            ? "error de la plataforma sin responder"
            : "errores de la plataforma sin responder"}
          <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
        </Link>
      )}

      {/* ═══ Footer con CTAs ═══ */}
      <footer className="flex items-stretch border-t border-border-soft">
        <Link
          to="/progression"
          search={{ comisionId: comision.id }}
          data-testid="comision-card-cohort-link"
          className="press-shrink flex-1 inline-flex items-center justify-center gap-2 px-4 py-3.5 text-sm font-medium text-ink hover:bg-accent-brand-soft hover:text-accent-brand-deep transition-colors"
        >
          <Users className="h-4 w-4" />
          Ver cohorte
          <ArrowRight className="h-3.5 w-3.5 opacity-0 group-hover:opacity-100 transition-opacity" />
        </Link>
        <Link
          to="/correcciones"
          search={{ comisionId: comision.id }}
          data-testid="comision-card-corregir-link"
          className="press-shrink flex-1 inline-flex items-center justify-center gap-2 px-4 py-3.5 text-sm font-medium border-l border-border-soft text-ink hover:bg-accent-brand-soft hover:text-accent-brand-deep transition-colors"
        >
          <ClipboardCheck className="h-4 w-4" />
          Corregir
        </Link>
      </footer>

      <Modal
        isOpen={modalAbierto}
        onClose={() => {
          // Mientras se genera no se puede cerrar: el pedido ya salió.
          if (rotacion.fase === "confirmando") setRotacion({ fase: "reposo" })
        }}
        title="¿Generar un código nuevo?"
        size="sm"
      >
        <div className="space-y-2.5 text-sm leading-relaxed text-body">
          <p>
            El código{" "}
            <code className="rounded bg-accent-brand/10 px-1.5 py-px font-mono text-[13px] font-semibold text-accent-brand">
              {codigo}
            </code>{" "}
            deja de servir: nadie más va a poder inscribirse con él.
          </p>
          <p>
            Los alumnos que ya están en la comisión no se ven afectados. A quienes todavía no
            entraron les vas a tener que pasar el código nuevo.
          </p>
        </div>
        <div className="mt-5 flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
          <button
            type="button"
            onClick={() => setRotacion({ fase: "reposo" })}
            disabled={rotacion.fase === "generando"}
            data-testid="rotar-codigo-cancelar"
            className="press-shrink rounded-lg border border-border bg-surface px-3.5 py-2 text-sm font-medium text-ink hover:bg-surface-alt disabled:cursor-progress disabled:opacity-55"
          >
            Cancelar
          </button>
          <button
            type="button"
            onClick={generar}
            disabled={rotacion.fase === "generando"}
            data-testid="rotar-codigo-confirmar"
            className="press-shrink rounded-lg bg-accent-brand px-3.5 py-2 text-sm font-medium text-white hover:bg-accent-brand-deep disabled:cursor-progress disabled:opacity-55"
          >
            {rotacion.fase === "generando" ? "Generando…" : "Generar código nuevo"}
          </button>
        </div>
      </Modal>
    </article>
  )
}

/* ═══ KpiCell — celda compacta con jerarquía visual ═══════════════════ */
function KpiCell({
  value,
  label,
  sublabel,
  tone = "default",
  title,
  testId,
}: {
  value: number | null
  label: string
  sublabel?: string
  tone?: "default" | "warning" | "danger" | "brand"
  title?: string
  testId?: string
}) {
  const valueColor =
    value === null
      ? "text-muted-soft"
      : tone === "danger" && value > 0
        ? "text-danger"
        : tone === "warning" && value > 0
          ? "text-warning"
          : tone === "brand" && value > 0
            ? "text-accent-brand-deep"
            : "text-ink"

  return (
    <div
      className="flex flex-col gap-1.5 min-w-0"
      {...(title ? { title } : {})}
      {...(testId ? { "data-testid": testId } : {})}
    >
      {/* D02: números grandes, en la tipografía del panel, con cifras de ancho fijo. */}
      <span
        className={`text-4xl font-semibold leading-none tracking-tight tabular-nums ${valueColor}`}
      >
        {value !== null ? value : "—"}
      </span>
      <span className="text-xs text-muted truncate">
        {label}
        {sublabel && <span className="text-muted-soft"> {sublabel}</span>}
      </span>
    </div>
  )
}

/**
 * Construye el tooltip del KPI alertas (ADR-022, k-anonymity RN-131).
 *
 * - sin breakdown disponible → undefined (no se renderiza title).
 * - insufficient_data → mensaje k-anonymity.
 * - con data → breakdown por tipo de alerta para diagnostico rapido.
 */
function buildAlertsTooltip(breakdown?: CohortAlertsSummary): string | undefined {
  if (!breakdown) return undefined
  if (breakdown.insufficient_data) {
    return `Cohorte con N<${breakdown.min_students_threshold} estudiantes con datos longitudinales (k-anonymity).`
  }
  const s = breakdown.alerts_summary
  if (!s) return undefined
  return (
    `${s.students_with_any_alert} estudiantes con alguna alerta · ` +
    `regresion vs cohorte: ${s.regresion_vs_cohorte} · ` +
    `cuartil inferior: ${s.bottom_quartile} · ` +
    `slope negativo: ${s.slope_negativo_significativo}`
  )
}
