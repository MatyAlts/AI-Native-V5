/**
 * Selector de Trabajo Practico para el estudiante (shape alumno, brief 3.3).
 *
 * Reorganiza el render en 3 zonas tipograficas (Continuar / Proximas /
 * Vencidas) en lugar del card grid uniforme original. Cumple el ban
 * "identical card grids" con densidad y forma diferentes:
 *   - "CONTINUAR": card prominente con border + padding generoso. TODO:
 *     conectar al endpoint de "episodios abiertos" cuando exista. Por
 *     ahora detecta TPs en las que el alumno tiene episodios cerrados
 *     recientes (mismo template_id o id) y muestra trayectoria N4.
 *   - "PROXIMAS": list items densos sin box, divider tipografico.
 *   - "VENCIDAS": items compactos, color muted, sin CTA.
 *
 * "Trayectoria N4 historica" en CONTINUAR: 3 dots ordinales con color de
 * apropiacion (reflexiva=verde, superficial=ambar, delegacion=rojo) sobre
 * los ultimos 3 cierres del alumno en TPs con el mismo `template_id`.
 * Si <3 episodios analogos: "Tu primera vez con esta TP" (muted).
 *
 * Privacy: la trayectoria es per-student (el endpoint
 * /api/v1/analytics/student/{id}/episodes filtra por student_pseudonym
 * desde headers — el backend NO expone otros estudiantes).
 */
import { Badge, StateMessage } from "@platform/ui"
import { useEffect, useMemo, useState } from "react"
import {
  type AvailableTarea,
  DEFAULT_LANGUAGE,
  type Entrega,
  type EntregaEstado,
  LANGUAGE_LABELS,
  type StudentEpisode,
  entregasApi,
  listStudentEpisodes,
  tareasPracticasApi,
} from "../lib/api"

/**
 * Badge de lenguaje de una TP.
 *
 * Variante neutra a proposito: el sistema reserva el color para lo que tiene
 * carga semantica (niveles N1-N4, apropiacion, severidad). Un lenguaje de
 * programacion es metadata, no una escala — darle hue le robaria contraste al
 * vocabulario que si significa algo (DESIGN.md, The One-Accent Rule).
 *
 * Se muestra SIEMPRE, no solo cuando difiere del default: si la ausencia de
 * badge significara Python, un lector de pantalla no anunciaria nada y el
 * alumno tendria que inferir el lenguaje de un silencio.
 */
function LanguageBadge({ tarea }: { tarea: AvailableTarea }) {
  return <Badge>{LANGUAGE_LABELS[tarea.language ?? DEFAULT_LANGUAGE]}</Badge>
}

export interface TareaSelectorProps {
  comisionId: string
  onSelect: (tarea: AvailableTarea) => void
  /**
   * Filtro opcional por unidad temática.
   * - `undefined`: sin filtro, muestra todas las TPs (comportamiento legacy).
   * - `null`: muestra solo las TPs sin unidad asignada ("huérfanas").
   * - `string`: muestra solo las TPs de esa unidad.
   */
  unidadId?: string | null | undefined
  /** Callback opcional para volver al selector de unidades. */
  onBack?: (() => void) | undefined
  /**
   * NB-7: ver la calificacion de una TP directamente desde el selector. Se usa
   * para TPs VENCIDAS con entrega ya calificada/devuelta — el alumno debe poder
   * ver su nota aunque la TP este cerrada (sin poder re-entregar).
   */
  onViewGrade?: ((tarea: AvailableTarea, entrega: Entrega) => void) | undefined
}

interface Zones {
  pendiente: AvailableTarea[]
  porCorregir: AvailableTarea[]
  listo: AvailableTarea[]
  vencidas: AvailableTarea[]
}

/**
 * NB-19: la API de TPs pagina por cursor (`meta.cursor_next`). El selector
 * filtra por unidad del lado del cliente, asi que una TP que caiga en una
 * pagina posterior queda invisible si no se recorren todas. Sigue el cursor
 * hasta agotarlo, acumulando, para que el listado sea completo. El tope
 * defensivo evita un loop infinito si el backend devolviera un cursor que
 * no avanza.
 */
async function fetchAllAvailableTareas(comisionId: string): Promise<AvailableTarea[]> {
  const all: AvailableTarea[] = []
  const seenCursors = new Set<string>()
  let cursor: string | undefined
  for (let page = 0; page < 100; page++) {
    const res = await tareasPracticasApi.listAvailable(comisionId, cursor)
    all.push(...res.data)
    const next = res.meta.cursor_next
    if (!next || seenCursors.has(next)) break
    seenCursors.add(next)
    cursor = next
  }
  return all
}

function partitionTareas(
  tareas: AvailableTarea[],
  _episodes: StudentEpisode[],
  entregasByTareaId: Record<string, Entrega>,
): Zones {
  const now = Date.now()

  const pendiente: AvailableTarea[] = []
  const porCorregir: AvailableTarea[] = []
  const listo: AvailableTarea[] = []
  const vencidas: AvailableTarea[] = []

  for (const t of tareas) {
    const fechaFin = t.fecha_fin ? new Date(t.fecha_fin).getTime() : null
    const isVencida = fechaFin !== null && fechaFin <= now
    if (isVencida) {
      vencidas.push(t)
      continue
    }

    const entrega = entregasByTareaId[t.id]
    // HU-022 (F30): una entrega devuelta (`returned`) NO esta lista: el docente
    // pidio que se rehaga. Va a Pendiente, la zona de trabajo activo, con su
    // marca y el boton para abrirla y re-entregar. La nota se sigue viendo
    // desde adentro del TP.
    if (entrega?.estado === "graded") {
      listo.push(t)
    } else if (entrega?.estado === "submitted") {
      porCorregir.push(t)
    } else {
      pendiente.push(t)
    }
  }

  pendiente.sort(byDeadlineAsc)
  porCorregir.sort(byDeadlineAsc)
  listo.sort(byDeadlineAsc)
  vencidas.sort(byDeadlineDesc)

  return { pendiente, porCorregir, listo, vencidas }
}

function byDeadlineAsc(a: AvailableTarea, b: AvailableTarea): number {
  const da = a.fecha_fin ? new Date(a.fecha_fin).getTime() : Number.POSITIVE_INFINITY
  const db = b.fecha_fin ? new Date(b.fecha_fin).getTime() : Number.POSITIVE_INFINITY
  return da - db
}

function byDeadlineDesc(a: AvailableTarea, b: AvailableTarea): number {
  return -byDeadlineAsc(a, b)
}

export function TareaSelector({
  comisionId,
  onSelect,
  unidadId,
  onBack,
  onViewGrade,
}: TareaSelectorProps) {
  const [tareas, setTareas] = useState<AvailableTarea[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [episodes, setEpisodes] = useState<StudentEpisode[]>([])
  // Map de tarea_practica_id → entrega (best-effort, no bloquea el selector)
  const [entregasByTareaId, setEntregasByTareaId] = useState<Record<string, Entrega>>({})

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    setTareas([])
    setEpisodes([])
    // NB-19: traer TODAS las paginas (no solo la primera) para que el
    // filtrado por unidad y las zonas vean el listado completo.
    fetchAllAvailableTareas(comisionId)
      .then((all) => {
        if (cancelled) return
        setTareas(all)
      })
      .catch((e) => {
        if (!cancelled) setError(String(e))
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [comisionId])

  // Entregas del estudiante: best-effort, para clasificar en zonas.
  useEffect(() => {
    if (tareas.length === 0) return
    let cancelled = false

    void Promise.allSettled(
      tareas.map((t) =>
        entregasApi.getForTp(t.id, comisionId).then((entrega) => ({ tareaId: t.id, entrega })),
      ),
    ).then((results) => {
      if (cancelled) return
      const map: Record<string, Entrega> = {}
      for (const r of results) {
        if (r.status === "fulfilled" && r.value.entrega) {
          map[r.value.tareaId] = r.value.entrega
        }
      }
      setEntregasByTareaId(map)
    })

    return () => {
      cancelled = true
    }
  }, [tareas, comisionId])

  // Trayectoria N4 historica: best-effort. Si el endpoint no esta disponible
  // (analytics down, dev mode sin classifier), seguimos sin la zona Continuar.
  useEffect(() => {
    let cancelled = false
    // `/student/me/episodes`: el backend deriva el alumno del X-User-Id (dev) o
    // del sub del JWT (prod). No pasamos pseudonym por la URL.
    listStudentEpisodes(comisionId)
      .then((res) => {
        if (cancelled) return
        setEpisodes(res.episodes)
      })
      .catch(() => {
        // Best-effort: si analytics no responde, seguimos sin trayectoria.
      })
    return () => {
      cancelled = true
    }
  }, [comisionId])

  const filteredTareas = useMemo(() => {
    if (unidadId === undefined) return tareas
    if (unidadId === null) return tareas.filter((t) => t.unidad_id === null)
    return tareas.filter((t) => t.unidad_id === unidadId)
  }, [tareas, unidadId])

  const zones = useMemo(
    () => partitionTareas(filteredTareas, episodes, entregasByTareaId),
    [filteredTareas, episodes, entregasByTareaId],
  )

  if (loading) {
    return (
      <div className="flex-1 flex items-center justify-center">
        <StateMessage variant="loading" title="Cargando trabajos prácticos..." />
      </div>
    )
  }

  if (error) {
    return (
      <div className="flex-1 flex items-center justify-center px-4">
        <StateMessage
          variant="error"
          title="No pudimos cargar los trabajos prácticos."
          description={error}
          className="max-w-md"
        />
      </div>
    )
  }

  if (filteredTareas.length === 0) {
    return (
      <div className="flex-1 flex items-center justify-center">
        <div className="max-w-md text-center px-6">
          {onBack && (
            <button
              type="button"
              onClick={onBack}
              className="mb-4 text-sm text-blue-600 hover:underline"
            >
              ← Volver a unidades
            </button>
          )}
          <p className="text-base font-medium text-body mb-2">
            {unidadId !== undefined
              ? "Esta unidad todavía no tiene trabajos prácticos."
              : "Tu comisión todavía no tiene TPs publicadas."}
          </p>
          <p className="text-sm text-muted">Tu docente las publica desde el panel de gestion.</p>
        </div>
      </div>
    )
  }

  return (
    <div className="flex-1 overflow-y-auto px-6 py-8">
      <div className="max-w-3xl mx-auto">
        {onBack && (
          <button
            type="button"
            onClick={onBack}
            className="mb-3 text-sm text-blue-600 hover:underline"
          >
            ← Volver a unidades
          </button>
        )}
        <p className="text-xs font-mono uppercase tracking-wider text-muted mb-2">
          Trabajos prácticos
        </p>
        <h2 className="text-2xl font-semibold text-ink mb-8">Tu materia, esta semana.</h2>

        {zones.pendiente.length > 0 && (
          <ZonePendiente
            tareas={zones.pendiente}
            episodes={episodes}
            entregasByTareaId={entregasByTareaId}
            onSelect={onSelect}
          />
        )}

        {zones.porCorregir.length > 0 && (
          <ZonePorCorregir tareas={zones.porCorregir} entregasByTareaId={entregasByTareaId} />
        )}

        {zones.listo.length > 0 && (
          <ZoneListo
            tareas={zones.listo}
            entregasByTareaId={entregasByTareaId}
            onSelect={onSelect}
          />
        )}

        {zones.vencidas.length > 0 && (
          <ZoneVencidas
            tareas={zones.vencidas}
            episodes={episodes}
            entregasByTareaId={entregasByTareaId}
            onViewGrade={onViewGrade}
          />
        )}
      </div>
    </div>
  )
}

// ─── Badge de entrega ─────────────────────────────────────────────────

function EntregaBadge({ estado }: { estado: EntregaEstado }) {
  const labels: Record<EntregaEstado, string> = {
    draft: "En progreso",
    submitted: "Entregada",
    graded: "Calificada",
    returned: "Devuelta",
  }
  const classes: Record<EntregaEstado, string> = {
    draft: "bg-surface-alt text-muted",
    submitted: "bg-accent-brand-soft text-accent-brand-deep",
    graded: "bg-success-soft text-success",
    returned: "bg-warning-soft text-warning/85",
  }
  return (
    <span
      data-testid={`entrega-badge-${estado}`}
      className={`text-xs font-mono px-2 py-0.5 rounded ${classes[estado]}`}
    >
      {labels[estado]}
    </span>
  )
}

// ─── Zona PENDIENTE: TPs no empezadas o en draft ────────────────────

function ZonePendiente({
  tareas,
  episodes,
  entregasByTareaId,
  onSelect,
}: {
  tareas: AvailableTarea[]
  episodes: StudentEpisode[]
  entregasByTareaId: Record<string, Entrega>
  onSelect: (t: AvailableTarea) => void
}) {
  return (
    <section className="mb-10" data-testid="zone-pendiente">
      <div className="flex items-baseline justify-between mb-4">
        <p className="text-xs font-mono uppercase tracking-wider text-body">Pendiente</p>
        <span className="text-xs text-muted font-mono">
          {tareas.length} {tareas.length === 1 ? "TP" : "TPs"}
        </span>
      </div>
      <ul className="space-y-3">
        {tareas.map((t) => {
          const entrega = entregasByTareaId[t.id]
          const hasDraft = entrega?.estado === "draft"
          const devuelta = entrega?.estado === "returned"
          return (
            <li key={t.id}>
              <PendienteCard
                tarea={t}
                episodes={episodes}
                hasDraft={hasDraft}
                devuelta={devuelta}
                onSelect={() => onSelect(t)}
              />
            </li>
          )
        })}
      </ul>
    </section>
  )
}

function PendienteCard({
  tarea,
  episodes,
  hasDraft,
  devuelta = false,
  onSelect,
}: {
  tarea: AvailableTarea
  episodes: StudentEpisode[]
  hasDraft: boolean
  devuelta?: boolean
  onSelect: () => void
}) {
  const trajectory = useMemo(() => {
    const matching = episodes
      .filter((ep) => ep.problema_id === tarea.id && ep.appropriation !== null)
      .sort((a, b) => {
        const da = a.classified_at ? new Date(a.classified_at).getTime() : 0
        const db = b.classified_at ? new Date(b.classified_at).getTime() : 0
        return db - da
      })
      .slice(0, 3)
      .reverse()
    return matching
  }, [episodes, tarea.id])

  const deadline = formatDeadline(tarea.fecha_fin)

  return (
    <article
      data-testid="tp-card"
      data-tp-codigo={tarea.codigo}
      className="rounded-lg border border-border bg-surface p-5"
    >
      <header className="flex items-start gap-3 mb-3">
        <div className="flex-1 min-w-0">
          <div className="mb-1 flex items-center gap-2">
            <p className="text-xs font-mono text-muted">
              {tarea.codigo} (v{tarea.version})
            </p>
            <LanguageBadge tarea={tarea} />
            {devuelta && <EntregaBadge estado="returned" />}
          </div>
          <h3 className="text-lg font-semibold text-ink">{tarea.titulo}</h3>
        </div>
      </header>

      <div className="mb-4 text-xs text-muted">
        {trajectory.length === 0 ? (
          <p data-testid="trajectory-empty" className="italic">
            Tu primera vez con esta TP.
          </p>
        ) : (
          <div className="flex items-center gap-2 flex-wrap" data-testid="trajectory-dots">
            <span className="text-muted">Tu trayectoria en TPs parecidas:</span>
            <span className="inline-flex items-center gap-1.5">
              {trajectory.map((ep, idx) => (
                <span
                  key={`${ep.episode_id}-${idx}`}
                  aria-label={appropriationAriaLabel(ep.appropriation, ep.pasiva_por_sobreuso)}
                  data-testid={`trajectory-dot-${ep.appropriation ?? "unknown"}`}
                  className="inline-block w-2 h-2 rounded-full"
                  style={{
                    backgroundColor: appropriationColor(ep.appropriation, ep.pasiva_por_sobreuso),
                  }}
                />
              ))}
            </span>
          </div>
        )}
      </div>

      <footer className="flex items-center justify-between gap-3">
        {deadline && <p className={`text-xs ${deadline.colorClass}`}>{deadline.label}</p>}
        <button
          type="button"
          onClick={onSelect}
          className="ml-auto px-4 py-2 rounded text-sm font-medium text-white"
          style={{ backgroundColor: "var(--color-accent-brand)" }}
          onMouseEnter={(e) => {
            e.currentTarget.style.backgroundColor = "var(--color-accent-brand-deep)"
          }}
          onMouseLeave={(e) => {
            e.currentTarget.style.backgroundColor = "var(--color-accent-brand)"
          }}
        >
          {devuelta ? "Rehacer y re-entregar" : hasDraft ? "Continuar" : "Empezar"}
        </button>
      </footer>
    </article>
  )
}

// ─── Zona POR CORREGIR: entregadas, esperando al docente ────────────

function ZonePorCorregir({
  tareas,
  entregasByTareaId,
}: {
  tareas: AvailableTarea[]
  entregasByTareaId: Record<string, Entrega>
}) {
  return (
    <section className="mb-10" data-testid="zone-por-corregir">
      <div className="flex items-baseline gap-3 mb-3 border-b border-border-soft pb-1">
        <p className="text-xs font-mono uppercase tracking-wider text-accent-brand-deep">
          Por corregir
        </p>
        <span className="text-xs text-muted">esperando al docente</span>
      </div>
      <ul className="divide-y divide-slate-100">
        {tareas.map((t) => {
          const entrega = entregasByTareaId[t.id]
          return (
            <li key={t.id}>
              <div
                data-testid="tp-card"
                data-tp-codigo={t.codigo}
                className="py-3 flex items-start gap-4"
              >
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 mb-1 flex-wrap">
                    <span className="text-xs font-mono text-muted">{t.codigo}</span>
                    <span className="text-xs font-mono text-muted-soft">v{t.version}</span>
                    <LanguageBadge tarea={t} />
                    <span className="text-sm font-medium text-ink truncate">{t.titulo}</span>
                  </div>
                  {entrega?.submitted_at && (
                    <p className="text-xs text-muted mt-1">
                      Entregada el{" "}
                      {new Date(entrega.submitted_at).toLocaleString("es-AR", {
                        day: "2-digit",
                        month: "2-digit",
                        hour: "2-digit",
                        minute: "2-digit",
                      })}
                    </p>
                  )}
                </div>
                <span className="shrink-0 px-3 py-1.5 rounded text-xs font-medium bg-accent-brand-soft text-accent-brand-deep">
                  Esperando corrección
                </span>
              </div>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

// ─── Zona LISTO: corregidas por el docente ───────────────────────────

function ZoneListo({
  tareas,
  entregasByTareaId,
  onSelect,
}: {
  tareas: AvailableTarea[]
  entregasByTareaId: Record<string, Entrega>
  onSelect: (t: AvailableTarea) => void
}) {
  return (
    <section className="mb-10" data-testid="zone-listo">
      <div className="flex items-baseline gap-3 mb-3 border-b border-border-soft pb-1">
        <p className="text-xs font-mono uppercase tracking-wider text-success">Listo</p>
        <span className="text-xs text-muted">corregidas por el docente</span>
      </div>
      <ul className="divide-y divide-slate-100">
        {tareas.map((t) => {
          const entrega = entregasByTareaId[t.id]
          return (
            <li key={t.id}>
              <div
                data-testid="tp-card"
                data-tp-codigo={t.codigo}
                className="py-3 flex items-start gap-4"
              >
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 mb-1 flex-wrap">
                    <span className="text-xs font-mono text-muted">{t.codigo}</span>
                    <span className="text-xs font-mono text-muted-soft">v{t.version}</span>
                    <LanguageBadge tarea={t} />
                    <span className="text-sm font-medium text-ink truncate">{t.titulo}</span>
                    {entrega && <EntregaBadge estado={entrega.estado} />}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => onSelect(t)}
                  className="shrink-0 px-3 py-1.5 rounded text-xs font-medium bg-success-soft text-success hover:bg-green-200"
                >
                  Ver calificación
                </button>
              </div>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

// ─── Zona VENCIDAS: items compactos, sin CTA, color muted ─────────────

function ZoneVencidas({
  tareas,
  episodes,
  entregasByTareaId,
  onViewGrade,
}: {
  tareas: AvailableTarea[]
  episodes: StudentEpisode[]
  entregasByTareaId: Record<string, Entrega>
  onViewGrade?: ((tarea: AvailableTarea, entrega: Entrega) => void) | undefined
}) {
  return (
    <section className="mb-6" data-testid="zone-vencidas">
      <div className="flex items-baseline gap-3 mb-3 border-b border-border-soft pb-1">
        <p className="text-xs font-mono uppercase tracking-wider text-muted">Vencidas</p>
        <span className="text-xs text-muted-soft">acceso solo lectura</span>
      </div>
      <ul className="divide-y divide-slate-100">
        {tareas.map((t) => {
          const lastResult = episodes
            .filter((ep) => ep.problema_id === t.id && ep.appropriation !== null)
            .sort((a, b) => {
              const da = a.classified_at ? new Date(a.classified_at).getTime() : 0
              const db = b.classified_at ? new Date(b.classified_at).getTime() : 0
              return db - da
            })[0]
          // NB-7: una TP vencida con entrega ya calificada/devuelta debe seguir
          // siendo consultable — el alumno tiene que poder ver su nota. No se
          // habilita ninguna via de re-entrega (la TP esta vencida).
          const entrega = entregasByTareaId[t.id]
          const puedeVerNota =
            (entrega?.estado === "graded" || entrega?.estado === "returned") && onViewGrade != null
          return (
            <li key={t.id} className="py-2.5 text-xs text-muted">
              <div className="flex items-center gap-2">
                <span className="font-mono">{t.codigo}</span>
                <span className="text-muted-soft">v{t.version}</span>
                <LanguageBadge tarea={t} />
                <span className="text-body truncate">{t.titulo}</span>
                {entrega && (
                  <span className="ml-1 shrink-0">
                    <EntregaBadge estado={entrega.estado} />
                  </span>
                )}
                {puedeVerNota && entrega && (
                  <button
                    type="button"
                    data-testid={`vencida-ver-nota-${t.codigo}`}
                    onClick={() => onViewGrade?.(t, entrega)}
                    className="ml-auto shrink-0 px-2.5 py-1 rounded text-xs font-medium bg-success-soft text-success hover:bg-green-200"
                  >
                    Ver calificación →
                  </button>
                )}
              </div>
              {lastResult?.appropriation && (
                <p className="mt-1 text-muted flex items-center gap-1.5">
                  <span
                    aria-hidden="true"
                    className="inline-block w-2 h-2 rounded-full"
                    style={{
                      backgroundColor: appropriationColor(
                        lastResult.appropriation,
                        lastResult.pasiva_por_sobreuso,
                      ),
                    }}
                  />
                  Tu episodio:{" "}
                  {appropriationLabel(lastResult.appropriation, lastResult.pasiva_por_sobreuso)}
                </p>
              )}
            </li>
          )
        })}
      </ul>
    </section>
  )
}

// ─── Helpers ──────────────────────────────────────────────────────────

function appropriationColor(
  a: StudentEpisode["appropriation"] | null,
  pasivaPorSobreuso?: boolean,
): string {
  // HU-018 R03: misma regla que `MODO_SOBREUSO` de Mi progreso (color de alerta).
  if (a === "delegacion_pasiva" && pasivaPorSobreuso === true) return "var(--color-warning)"
  switch (a) {
    case "apropiacion_reflexiva":
      return "var(--color-appropriation-reflexiva)"
    case "apropiacion_superficial":
      return "var(--color-appropriation-superficial)"
    case "delegacion_pasiva":
      return "var(--color-appropriation-delegacion)"
    // Eje ortogonal "autonomo": no es parte del continuo reflexiva<->delegacion,
    // se muestra neutral (mismo criterio que web-teacher, ver docenteLabels.ts).
    case "autonomo":
      return "var(--color-neutral)"
    default:
      return "var(--color-level-meta)"
  }
}

/**
 * BUG-04 (QA 2026-09-23): "autonomo" es un valor real de
 * `Classification.appropriation` (eje ortogonal, brazo sin-tutor) que este
 * switch no cubria. Sin `default`, un valor no contemplado hacia que la
 * funcion devolviera `undefined` y el label quedara "Tu episodio: " con los
 * dos puntos colgando. Exportada para test unitario directo (pura, sin
 * React) — mismo patron que `cohortBalanceLabel` en web-teacher.
 * HU-018 C02: el alumno no lee la jerga del modelo ("apropiacion",
 * "delegacion"); lo vigila `tests/Hu018TextosAlumno.test.ts`.
 */
export function appropriationLabel(
  a: NonNullable<StudentEpisode["appropriation"]>,
  pasivaPorSobreuso?: boolean,
): string {
  // HU-018 R03: la pasiva que vino SOLO de la regla de sobreuso (lo decide el
  // backend, `pasiva_por_sobreuso`) mide frecuencia de consultas, no que el
  // tutor haya hecho el trabajo. Mismo texto que `MODO_SOBREUSO` de Mi progreso.
  if (a === "delegacion_pasiva" && pasivaPorSobreuso === true) return "muchas consultas seguidas"
  switch (a) {
    case "apropiacion_reflexiva":
      return "pensaste con el tutor"
    case "apropiacion_superficial":
      return "resolviste, con poca reflexión"
    // HU-112 C03: el tutor no hace el ejercicio (se niega a dar código); lo
    // que pasó es que el alumno le pidió la solución. Mismo texto que
    // `MODOS[0]` de Mi progreso.
    case "delegacion_pasiva":
      return "le pediste la solución al tutor"
    case "autonomo":
      return "trabajaste sin tutor"
    // B2b (v4.1.0, 2026-09-27): el arbol corrio y no pudo decidir un eje.
    // Mismo patron de bug que BUG-04 (switch exhaustivo sin default sobre un
    // tipo literal): agregar el caso acá previene el mismo ": " colgando.
    case "sin_clasificar":
      return "sin datos suficientes"
  }
}

function appropriationAriaLabel(
  a: StudentEpisode["appropriation"] | null,
  pasivaPorSobreuso?: boolean,
): string {
  if (!a) return "resultado pendiente"
  return appropriationLabel(a, pasivaPorSobreuso)
}

interface DeadlineInfo {
  label: string
  colorClass: string
}

/**
 * Formatea fecha_fin como string relativo y le asigna color segun
 * urgencia: rojo <24h, ambar <72h, gris resto.
 */
function formatDeadline(fechaFin: string | null): DeadlineInfo | null {
  if (!fechaFin) return null
  const end = new Date(fechaFin)
  if (Number.isNaN(end.getTime())) return null

  const now = Date.now()
  const diffMs = end.getTime() - now
  const absoluteLabel = end.toLocaleString("es-AR", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  })

  if (diffMs <= 0) {
    return {
      label: `${absoluteLabel} (vencido)`,
      colorClass: "text-danger font-medium",
    }
  }

  const diffHours = diffMs / (1000 * 60 * 60)
  let relative: string
  if (diffHours < 1) {
    relative = "en menos de 1 hora"
  } else if (diffHours < 24) {
    relative = `en ${Math.floor(diffHours)}h`
  } else {
    const days = Math.floor(diffHours / 24)
    relative = `en ${days}d`
  }

  let colorClass = "text-muted"
  if (diffHours < 24) {
    colorClass = "text-danger font-medium"
  } else if (diffHours < 72) {
    colorClass = "text-warning"
  }

  return {
    label: `Cierra ${absoluteLabel} (${relative})`,
    colorClass,
  }
}
