/**
 * «Cómo va este alumno» (HU-075, C07, C07b y C09).
 *
 * Un solo modo (C01). Arriba, la tendencia y los avisos en palabras. Después,
 * la evolución por unidad (con nombre, o «Unidad sin nombre», nunca un UUID) y
 * los trabajos prácticos del más nuevo al más viejo: cada TP con cómo le fue,
 * y cada ejercicio con su estado («Terminado», «En pausa», «Rehecho después de
 * entregar») y su veredicto en la misma escala que la pantalla del episodio
 * (`utils/veredicto.ts`).
 *
 * Lo de investigación (slope numérico, cuartil, agrupación por plantilla,
 * versión del etiquetador) sigue existiendo detrás de «Ver el detalle
 * técnico»: se arma recién al abrirlo.
 */
import { Badge, PageContainer } from "@platform/ui"
import { Link } from "@tanstack/react-router"
import { ChevronDown, ChevronRight, TriangleAlert } from "lucide-react"
import { useEffect, useMemo, useState } from "react"
import { useStudentProfiles } from "../hooks/useStudentProfiles"
import {
  type CIIEvolutionLongitudinal,
  type CIIEvolutionTemplate,
  type CIIEvolutionUnidad,
  type StudentAlertsPayload,
  type StudentEpisode,
  type StudentEpisodesPayload,
  type StudentTrajectory,
  getCohortProgression,
  getStudentAlerts,
  getStudentCIIEvolution,
  getStudentEpisodes,
  listTpEjercicios,
} from "../lib/api"
import {
  APPROPRIATION_REIFICATION_DISCLAIMER,
  slopeToDocente,
  studentShortLabel,
} from "../utils/docenteLabels"
import { computeDocenteWorkSummary } from "../utils/docenteWorkSummary"
import { helpContent } from "../utils/helpContent"
import { estadoEpisodio } from "../utils/lineaDeTiempo"
import { COLOR_CASO, ESCALA, type Veredicto, veredictoDe } from "../utils/veredicto"

interface Props {
  getToken: () => Promise<string | null>
  initialComisionId?: string
  initialStudentId?: string
}

const PARECE_UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}/i

/** C07: el nombre de una unidad, nunca su UUID. */
export function nombreUnidad(id: string | null, nombre: string | null): string {
  if (id === "sin_unidad") return "Sin unidad"
  if (!nombre || nombre === id || PARECE_UUID.test(nombre)) return "Unidad sin nombre"
  return nombre
}

function resolveScoreColors(): [string, string, string] {
  return [COLOR_CASO.pasiva, COLOR_CASO.superficial, COLOR_CASO.reflexiva]
}

function slopeLabel(slope: number | null): { label: string; arrow: string; color: string } {
  if (slope === null) return { label: "datos insuficientes", arrow: "?", color: "text-muted-soft" }
  if (slope > 0.1) return { label: "mejorando", arrow: "↑", color: "text-[var(--color-success)]" }
  if (slope < -0.1) return { label: "empeorando", arrow: "↓", color: "text-[var(--color-danger)]" }
  return { label: "estable", arrow: "→", color: "text-muted" }
}

function Sparkline({ scores, colors }: { scores: number[]; colors: [string, string, string] }) {
  if (scores.length === 0) return <div className="text-xs text-muted-soft">sin datos</div>
  const W = 120
  const H = 36
  const PAD = 4
  const innerW = W - PAD * 2
  const innerH = H - PAD * 2
  const stepX = scores.length > 1 ? innerW / (scores.length - 1) : 0
  const yFor = (s: number) => PAD + innerH - (s / 2) * innerH
  const points = scores.map((s, i) => `${PAD + i * stepX},${yFor(s)}`).join(" ")
  return (
    <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} className="shrink-0" role="img">
      <title>Evolución en {scores.length} ejercicios</title>
      {[0, 1, 2].map((s) => (
        <line
          key={s}
          x1={PAD}
          y1={yFor(s)}
          x2={W - PAD}
          y2={yFor(s)}
          stroke="#e2e8f0"
          strokeWidth={0.5}
          strokeDasharray="2 2"
        />
      ))}
      {scores.length > 1 && (
        <polyline
          points={points}
          fill="none"
          stroke="#475569"
          strokeWidth={1.5}
          strokeLinejoin="round"
        />
      )}
      {scores.map((s, i) => (
        <circle
          // biome-ignore lint/suspicious/noArrayIndexKey: posicion temporal estable
          key={i}
          cx={PAD + i * stepX}
          cy={yFor(s)}
          r={3}
          fill={colors[s] ?? "#64748b"}
          stroke="white"
          strokeWidth={1}
        />
      ))}
    </svg>
  )
}

function formatShortDate(iso: string | null): string {
  if (!iso) return "sin fecha"
  return new Date(iso).toLocaleDateString("es-AR", { day: "2-digit", month: "2-digit" })
}

const SEVERITY_BADGE_STYLES: Record<string, string> = {
  low: "bg-surface-alt text-body",
  medium: "bg-warning-soft text-warning border border-warning/40",
  high: "bg-danger-soft text-danger border border-danger/40",
}

const SEVERITY_DOCENTE_LABEL: Record<string, string> = {
  low: "Leve",
  medium: "Moderada",
  high: "Importante",
}

const QUARTILE_LABELS: Record<string, string> = {
  Q1: "Q1 (peor 25%)",
  Q2: "Q2",
  Q3: "Q3",
  Q4: "Q4 (mejor 25%)",
}

const QUARTILE_DOCENTE: Record<string, string> = {
  Q1: "Por debajo de sus compañeros",
  Q2: "En la media baja",
  Q3: "En la media alta",
  Q4: "Entre los mejores",
}

export function StudentLongitudinalView({ getToken, initialComisionId, initialStudentId }: Props) {
  const studentId = initialStudentId ?? null
  const comisionId = initialComisionId ?? null
  const [data, setData] = useState<CIIEvolutionLongitudinal | null>(null)
  const [alertsData, setAlertsData] = useState<StudentAlertsPayload | null>(null)
  const [episodesData, setEpisodesData] = useState<StudentEpisodesPayload | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [verTecnico, setVerTecnico] = useState(false)
  const profilesMap = useStudentProfiles(comisionId, getToken)
  const scoreColors = useMemo(resolveScoreColors, [])

  useEffect(() => {
    if (!studentId || !comisionId) return
    setLoading(true)
    setError(null)
    setData(null)
    setAlertsData(null)
    setEpisodesData(null)
    Promise.all([
      getStudentCIIEvolution(studentId, comisionId, getToken),
      getStudentAlerts(studentId, comisionId, getToken),
      getStudentEpisodes(studentId, comisionId, getToken),
    ])
      .then(([evo, alerts, episodes]) => {
        setData(evo)
        setAlertsData(alerts)
        setEpisodesData(episodes)
      })
      .catch((e) => setError(String(e)))
      .finally(() => setLoading(false))
  }, [studentId, comisionId, getToken])

  // HU-068 (A6): cada episodio se lee por su ejercicio. Una llamada por TP con
  // episodios de ejercicio; si falla, la fila cae al nombre genérico.
  const [titulosEjercicio, setTitulosEjercicio] = useState<Record<string, string>>({})
  useEffect(() => {
    const episodios = episodesData?.episodes
    if (!Array.isArray(episodios)) return
    const tps = [...new Set(episodios.filter((e) => e.ejercicio_id).map((e) => e.problema_id))]
    if (tps.length === 0) return
    let vigente = true
    Promise.all(tps.map((tp) => listTpEjercicios(tp, getToken).catch(() => [])))
      .then((listas) => {
        if (!vigente) return
        const titulos: Record<string, string> = {}
        for (const lista of listas) {
          for (const te of lista) {
            if (te.ejercicio?.titulo) titulos[te.ejercicio_id] = te.ejercicio.titulo
          }
        }
        setTitulosEjercicio(titulos)
      })
      .catch(() => {})
    return () => {
      vigente = false
    }
  }, [episodesData, getToken])

  const docenteSlope = data ? slopeToDocente(data.mean_slope) : null
  const nombre = studentId ? studentShortLabel(studentId, profilesMap) : ""

  return (
    <PageContainer
      title="Cómo va este alumno"
      description={nombre ? `Alumno: ${nombre}` : "Elegí un alumno para ver cómo viene."}
      eyebrow="Inicio · Mis alumnos · Detalle"
      helpContent={helpContent.studentLongitudinal}
    >
      <div className="space-y-6">
        {comisionId && (
          <Link
            to="/progression"
            search={{ comisionId }}
            className="press-shrink inline-flex items-center gap-1 text-xs text-muted hover:text-ink transition-colors"
          >
            ← Volver a cómo avanza la clase
          </Link>
        )}

        {/* HU-075: desde el menú se llega con la comisión y sin alumno: se
            elige de la lista de la comisión. */}
        {comisionId && !studentId && (
          <ElegirAlumno comisionId={comisionId} getToken={getToken} nombres={profilesMap} />
        )}

        {!comisionId && !loading && (
          <div className="rounded-2xl border border-dashed border-border bg-surface p-8">
            <p className="font-semibold text-ink">No hay ninguna comisión elegida.</p>
            <p className="mt-2 text-sm text-muted leading-relaxed">
              Elegí una comisión arriba, o volvé a{" "}
              <Link to="/" className="text-accent-brand-deep underline hover:text-accent-brand">
                tus comisiones
              </Link>
              .
            </p>
          </div>
        )}

        {loading && (
          <div className="space-y-4 animate-fade-in" aria-hidden="true">
            <div className="skeleton h-32 rounded-2xl" />
            <div className="skeleton h-48 rounded-2xl" />
          </div>
        )}

        {error && (
          <div className="rounded-2xl border border-danger/30 bg-danger-soft p-4">
            <div className="text-sm font-semibold text-danger">Error consultando al alumno</div>
            <div className="mt-1.5 font-mono text-xs text-danger/85 break-all">{error}</div>
          </div>
        )}

        {data && (
          <div className="space-y-6">
            {docenteSlope && (
              <Resumen
                data={data}
                docenteSlope={docenteSlope}
                episodes={episodesData?.episodes ?? null}
              />
            )}

            {alertsData && alertsData.alerts.length > 0 && (
              <div className="rounded-2xl border border-warning/30 bg-warning-soft p-5 space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-sm font-semibold text-warning">
                    <TriangleAlert className="h-4 w-4 shrink-0" aria-hidden="true" />
                    {`${alertsData.n_alerts} punto${alertsData.n_alerts !== 1 ? "s" : ""} de atención`}
                  </div>
                  {alertsData.quartile && (
                    <span className="text-xs text-warning/90">
                      {QUARTILE_DOCENTE[alertsData.quartile] ?? alertsData.quartile}
                    </span>
                  )}
                </div>
                <ul className="space-y-1.5">
                  {alertsData.alerts.map((a) => (
                    <li key={a.code} className="flex items-start gap-2 text-xs text-ink">
                      <span
                        className={`shrink-0 rounded px-2 py-0.5 text-[10px] uppercase font-semibold ${SEVERITY_BADGE_STYLES[a.severity] ?? ""}`}
                      >
                        {SEVERITY_DOCENTE_LABEL[a.severity] ?? a.severity}
                      </span>
                      <span>
                        <strong>{a.title}</strong>
                        {": "}
                        {a.detail}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {data.evolution_per_unidad.length > 0 &&
              !data.evolution_per_unidad.every((e) => e.insufficient_data) && (
                <UnidadTable entries={data.evolution_per_unidad} colors={scoreColors} />
              )}

            {episodesData && Array.isArray(episodesData.episodes) && (
              <TrabajosPracticos
                episodes={episodesData.episodes}
                titulosEjercicio={titulosEjercicio}
              />
            )}

            <button
              type="button"
              onClick={() => setVerTecnico((v) => !v)}
              aria-expanded={verTecnico}
              className="press-shrink inline-flex items-center gap-1.5 rounded-full px-3 py-2 text-xs font-medium text-muted hover:text-ink hover:bg-surface-alt transition-colors"
            >
              {verTecnico ? "Ocultar el detalle técnico" : "Ver el detalle técnico"}
              <ChevronDown
                aria-hidden="true"
                className={`h-3.5 w-3.5 transition-transform ${verTecnico ? "rotate-180" : ""}`}
              />
            </button>

            {verTecnico && (
              <section
                aria-label="Detalle técnico"
                data-testid="detalle-tecnico"
                className="space-y-4 rounded-2xl border border-border bg-canvas p-4"
              >
                <DetalleTecnico data={data} alertsData={alertsData} colors={scoreColors} />
              </section>
            )}
          </div>
        )}
      </div>
    </PageContainer>
  )
}

/**
 * HU-075: la lista de alumnos de la comisión para elegir, con un resumen
 * corto. Sale de `GET /cohort/{id}/progression` (lo que ya usa «Cómo avanza la
 * clase») más los nombres de `/students/profiles`; un alumno con perfil y sin
 * ejercicios también aparece.
 */
function ElegirAlumno({
  comisionId,
  getToken,
  nombres,
}: {
  comisionId: string
  getToken: () => Promise<string | null>
  nombres: Map<string, string>
}) {
  const [trayectorias, setTrayectorias] = useState<StudentTrajectory[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    let vigente = true
    setTrayectorias(null)
    setError(null)
    getCohortProgression(comisionId, getToken)
      .then((p) => {
        if (vigente) setTrayectorias(p.trajectories ?? [])
      })
      .catch((e) => {
        if (vigente) setError(String(e))
      })
    return () => {
      vigente = false
    }
  }, [comisionId, getToken])

  if (error) {
    return (
      <div className="rounded-2xl border border-danger/30 bg-danger-soft p-4 text-sm text-danger">
        No pudimos traer los alumnos de la comisión: {error}
      </div>
    )
  }
  if (trayectorias === null) {
    return <div className="skeleton h-48 rounded-2xl" aria-hidden="true" />
  }

  const porAlumno = new Map<string, StudentTrajectory | undefined>(
    trayectorias.map((t) => [t.student_pseudonym, t]),
  )
  for (const pseudo of nombres.keys()) if (!porAlumno.has(pseudo)) porAlumno.set(pseudo, undefined)
  const alumnos = [...porAlumno.keys()]
    .map((pseudo) => ({
      pseudo,
      nombre: studentShortLabel(pseudo, nombres),
      t: porAlumno.get(pseudo),
    }))
    .sort((a, b) => a.nombre.localeCompare(b.nombre, "es"))

  if (alumnos.length === 0) {
    return (
      <div className="rounded-2xl border border-dashed border-border bg-surface p-8 text-sm text-muted">
        Esta comisión todavía no tiene alumnos con actividad.
      </div>
    )
  }

  return (
    <section
      aria-label="Elegir alumno"
      className="overflow-hidden rounded-2xl border border-border bg-surface"
    >
      <header className="border-b border-border px-5 py-3">
        <h2 className="text-sm font-semibold text-ink">Elegí un alumno</h2>
        <p className="text-xs text-muted">Su último veredicto y cuántos ejercicios hizo.</p>
      </header>
      <ul aria-label="Alumnos de la comisión" className="divide-y divide-border-soft">
        {alumnos.map(({ pseudo, nombre, t }) => {
          const ultimo = t?.points?.[t.points.length - 1]
          const v = ultimo
            ? veredictoDe(ultimo)
            : t?.last_classification
              ? veredictoDe({ appropriation: t.last_classification })
              : null
          const n = t?.n_episodes ?? 0
          return (
            <li key={pseudo}>
              <Link
                to="/student-longitudinal"
                search={{ comisionId, studentId: pseudo }}
                className="group flex items-center gap-3 px-5 py-3 hover:bg-canvas transition-colors"
              >
                <span className="flex-1 min-w-0">
                  <span className="block truncate text-sm font-medium text-ink">{nombre}</span>
                  <span className="text-[11px] text-muted">
                    {n === 0
                      ? "Sin ejercicios todavía"
                      : `${n} ${n === 1 ? "ejercicio" : "ejercicios"}`}
                  </span>
                </span>
                {v && v.caso !== "pendiente" && <ChipVeredicto v={v} />}
                <ChevronRight
                  aria-hidden="true"
                  className="h-4 w-4 shrink-0 text-border-strong group-hover:text-ink"
                />
              </Link>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

function Resumen({
  data,
  docenteSlope,
  episodes,
}: {
  data: CIIEvolutionLongitudinal
  docenteSlope: ReturnType<typeof slopeToDocente>
  episodes: StudentEpisode[] | null
}) {
  const workSummary = computeDocenteWorkSummary(
    data.n_episodes_total,
    data.n_groups_evaluated,
    episodes,
  )
  return (
    <div className="rounded-2xl border border-border bg-surface p-6 shadow-[0_2px_8px_-2px_rgba(0,0,0,0.05)] animate-fade-in-up">
      <div className="flex items-center gap-4 mb-3">
        <span className={`text-4xl leading-none ${docenteSlope.color}`} aria-hidden="true">
          {docenteSlope.emoji}
        </span>
        <div>
          <div className="text-lg font-semibold text-ink">{docenteSlope.label}</div>
          {docenteSlope.action && (
            <div className="text-sm text-warning/85 mt-0.5">{docenteSlope.action}</div>
          )}
        </div>
      </div>
      <div className="flex flex-wrap gap-x-8 gap-y-2 text-sm text-muted">
        <div>
          <span className="font-semibold text-ink">{data.n_episodes_total}</span> trabajo
          {data.n_episodes_total !== 1 ? "s" : ""} completado
          {data.n_episodes_total !== 1 ? "s" : ""}
        </div>
        <div>
          <span className="font-semibold text-ink">{data.n_groups_evaluated}</span> tipo
          {data.n_groups_evaluated !== 1 ? "s" : ""} de trabajo
        </div>
      </div>
      {workSummary.caption && (
        <p className="mt-2 text-xs text-muted-soft" data-testid="docente-work-summary-caption">
          {workSummary.caption}
        </p>
      )}
    </div>
  )
}

// Los tres puntos de la escala y los dos casos que quedan fuera, cada uno con
// su color propio (el autónomo no es «sin dato»: LeyendaApropiacion.test).
const LEYENDA_FUERA_DE_ESCALA = [
  { nombre: "Autónomo", color: "var(--color-appropriation-autonomo)" },
  { nombre: "Sin poder evaluar", color: "var(--color-appropriation-sin-clasificar)" },
] as const

function LeyendaEscala() {
  return (
    <div className="flex flex-wrap items-center gap-4 text-xs text-muted">
      {[
        ...ESCALA.map((p) => ({ nombre: p.nombre, color: resolveScoreColors()[p.punto] })),
        ...LEYENDA_FUERA_DE_ESCALA,
      ].map((p) => (
        <span key={p.nombre} className="flex items-center gap-1.5">
          <span
            aria-hidden="true"
            className="inline-block h-2 w-2 rounded-full"
            style={{ backgroundColor: p.color }}
          />
          {p.nombre}
        </span>
      ))}
    </div>
  )
}

function UnidadTable({
  entries,
  colors,
}: {
  entries: CIIEvolutionUnidad[]
  colors: [string, string, string]
}) {
  return (
    <section
      aria-label="Evolución por unidad"
      className="overflow-hidden rounded-2xl border border-border bg-surface"
    >
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-3">
        <h2 className="text-sm font-semibold text-ink">Cómo evolucionó en cada unidad</h2>
        <LeyendaEscala />
      </header>
      <ul className="divide-y divide-border-soft">
        {entries.map((entry) => {
          const docente = slopeToDocente(entry.insufficient_data ? null : entry.slope)
          const nombre = nombreUnidad(entry.unidad_id, entry.unidad_nombre)
          const sinNombre = nombre !== entry.unidad_nombre
          return (
            <li key={entry.unidad_id} className="flex items-center gap-4 px-5 py-3">
              <span
                className={`flex-1 min-w-0 truncate text-sm ${sinNombre ? "italic text-muted" : "font-medium text-ink"}`}
              >
                {nombre}
              </span>
              <span className="text-xs text-muted shrink-0">
                {entry.n_episodes} {entry.n_episodes === 1 ? "ejercicio" : "ejercicios"}
              </span>
              {entry.insufficient_data ? (
                <span className="text-xs text-muted shrink-0">
                  faltan ejercicios para ver la tendencia
                </span>
              ) : (
                <>
                  <Sparkline scores={entry.scores_ordinal} colors={colors} />
                  <span className={`flex items-center gap-1.5 text-sm shrink-0 ${docente.color}`}>
                    <span className="text-lg leading-none">{docente.emoji}</span>
                    {docente.label}
                  </span>
                </>
              )}
            </li>
          )
        })}
      </ul>
    </section>
  )
}

// ── Trabajos prácticos ─────────────────────────────────────────────────

interface EpisodeGroup {
  problemaId: string
  codigo: string | null
  titulo: string | null
  unidad: string | null
  ultima: string
  episodes: StudentEpisode[]
}

/** C07: TPs del más nuevo al más viejo (por su ejercicio más reciente). */
function groupEpisodesByTp(episodes: StudentEpisode[]): EpisodeGroup[] {
  const byTp = new Map<string, EpisodeGroup>()
  for (const ep of episodes) {
    let group = byTp.get(ep.problema_id)
    if (!group) {
      group = {
        problemaId: ep.problema_id,
        codigo: ep.tarea_codigo,
        titulo: ep.tarea_titulo,
        unidad:
          ep.unidad_id || ep.unidad_nombre ? nombreUnidad(ep.unidad_id, ep.unidad_nombre) : null,
        ultima: "",
        episodes: [],
      }
      byTp.set(ep.problema_id, group)
    }
    group.episodes.push(ep)
    const t = ep.opened_at ?? ""
    if (t > group.ultima) group.ultima = t
  }
  const groups = [...byTp.values()]
  for (const g of groups) {
    // Dentro del TP, en el orden en que los hizo (intento 1, 2, ...).
    g.episodes.sort((a, b) => {
      if (a.opened_at === null) return b.opened_at === null ? 0 : 1
      if (b.opened_at === null) return -1
      return a.opened_at.localeCompare(b.opened_at)
    })
  }
  return groups.sort((a, b) => b.ultima.localeCompare(a.ultima))
}

function intentoDe(ep: StudentEpisode, group: EpisodeGroup, idx: number): number {
  if (!ep.ejercicio_id) return 1
  return group.episodes.slice(0, idx + 1).filter((e) => e.ejercicio_id === ep.ejercicio_id).length
}

function nombreDeEpisodio(
  ep: StudentEpisode,
  group: EpisodeGroup,
  idx: number,
  titulosEjercicio: Record<string, string>,
): string {
  if (!ep.ejercicio_id) {
    return group.episodes.length > 1 ? `Intento ${idx + 1}` : "Trabajo completo"
  }
  const titulo = titulosEjercicio[ep.ejercicio_id] ?? "Ejercicio"
  const intento = intentoDe(ep, group, idx)
  return intento > 1 ? `${titulo} · intento ${intento}` : titulo
}

function veredictoDeEpisodio(ep: StudentEpisode): Veredicto | null {
  // Un ejercicio en pausa todavía no se evalúa: su estado ya lo dice.
  if (ep.estado === "paused" && !ep.appropriation) return null
  return veredictoDe(ep.appropriation ? ep : null)
}

const TONO_ESTADO: Record<ReturnType<typeof estadoEpisodio>["tono"], string> = {
  ok: "bg-success-soft text-success",
  pausa: "bg-warning-soft text-warning",
  curso: "bg-accent-brand-soft text-accent-brand-deep",
  cortado: "bg-surface-alt text-muted",
}

function ChipVeredicto({ v }: { v: Veredicto }) {
  const motivo =
    v.caso === "sin_poder_evaluar"
      ? v.motivo === "el juez no pudo decidir"
        ? "sin veredicto del juez"
        : v.motivo
      : null
  return (
    <span className="inline-flex flex-col items-end shrink-0">
      <span
        className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-semibold text-ink"
        style={{ backgroundColor: `color-mix(in oklch, ${v.color} 18%, white)` }}
      >
        <span
          aria-hidden="true"
          className="inline-block h-2 w-2 rounded-full"
          style={{ backgroundColor: v.color }}
        />
        {v.nombre}
      </span>
      {motivo && <span className="mt-0.5 text-[11px] text-muted">{motivo}</span>}
    </span>
  )
}

function ResumenTp({ episodes }: { episodes: StudentEpisode[] }) {
  const terminados = episodes.filter((e) => e.estado === "closed").length
  const enPausa = episodes.filter((e) => e.estado === "paused").length
  const puntos = episodes
    .map(veredictoDeEpisodio)
    .filter((v): v is Veredicto => v !== null && v.caso !== "pendiente")
  return (
    <span className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted">
      <span>
        {terminados} {terminados === 1 ? "terminado" : "terminados"}
        {enPausa > 0 ? ` · ${enPausa} en pausa` : ""}
      </span>
      {puntos.length > 0 && (
        <span className="flex items-center gap-1" aria-hidden="true">
          {puntos.map((v, i) => (
            <span
              // biome-ignore lint/suspicious/noArrayIndexKey: orden temporal estable
              key={i}
              className="inline-block h-2.5 w-2.5 rounded-full"
              style={{ backgroundColor: v.color }}
              title={v.nombre}
            />
          ))}
        </span>
      )}
    </span>
  )
}

function TrabajosPracticos({
  episodes,
  titulosEjercicio,
}: {
  episodes: StudentEpisode[]
  titulosEjercicio: Record<string, string>
}) {
  if (episodes.length === 0) {
    return (
      <div className="rounded-2xl border border-dashed border-border bg-surface p-6 text-center text-sm text-muted">
        Este alumno todavía no empezó ningún ejercicio.
      </div>
    )
  }
  const groups = groupEpisodesByTp(episodes)
  return (
    <section
      aria-label="Trabajos prácticos"
      className="overflow-hidden rounded-2xl border border-border bg-surface"
    >
      <header className="border-b border-border px-5 py-3">
        <h2 className="text-sm font-semibold text-ink">Sus trabajos prácticos</h2>
        <p className="text-xs text-muted">
          Del más nuevo al más viejo. Tocá un ejercicio para ver cómo trabajó.
        </p>
      </header>
      <div data-testid="student-episodes-list">
        {groups.map((group) => (
          <div
            key={group.problemaId}
            data-testid="student-episodes-tp-group"
            className="border-t border-border-soft first:border-t-0"
          >
            <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1 px-5 pt-4 pb-2">
              {group.codigo ? (
                <>
                  <span className="text-sm font-semibold text-ink">{group.codigo}</span>
                  {group.titulo && <span className="text-sm text-body">{group.titulo}</span>}
                </>
              ) : (
                <span className="text-sm italic text-muted">Trabajo sin asignar</span>
              )}
              {group.unidad && (
                <span className="rounded-full bg-surface-alt px-2 py-0.5 text-[11px] text-muted">
                  {group.unidad}
                </span>
              )}
              <span className="ml-auto">
                <ResumenTp episodes={group.episodes} />
              </span>
            </div>
            <ul className="pb-2">
              {group.episodes.map((ep, idx) => {
                const v = veredictoDeEpisodio(ep)
                const estado = estadoEpisodio(ep.estado)
                const rehecho = intentoDe(ep, group, idx) >= 2
                const citaDesanimo = ep.desanimo?.[0]
                return (
                  <li key={ep.episode_id} className="px-2">
                    <Link
                      to="/episode-n-level"
                      search={{ episodeId: ep.episode_id }}
                      data-testid="student-episode-row"
                      className="group flex items-center gap-3 rounded-xl px-3 py-2.5 hover:bg-canvas transition-colors"
                    >
                      <span className="flex min-w-0 flex-1 flex-col gap-1">
                        <span className="truncate text-sm font-medium text-ink">
                          {nombreDeEpisodio(ep, group, idx, titulosEjercicio)}
                        </span>
                        <span className="flex flex-wrap items-center gap-1.5">
                          <span
                            data-testid={
                              ep.estado === "paused" ? "episode-paused-badge" : undefined
                            }
                            className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${TONO_ESTADO[estado.tono]}`}
                          >
                            {estado.nombre}
                          </span>
                          {rehecho && (
                            <span className="rounded-full bg-accent-brand-soft px-2 py-0.5 text-[11px] font-medium text-accent-brand-deep">
                              Rehecho después de entregar
                            </span>
                          )}
                          <span className="text-[11px] text-muted">
                            {formatShortDate(ep.opened_at)}
                          </span>
                        </span>
                        {citaDesanimo && (
                          <span
                            data-testid="episode-desanimo"
                            className="flex min-w-0 items-baseline gap-1.5 text-xs text-muted"
                            title={citaDesanimo}
                          >
                            <span className="shrink-0 font-medium text-warning">Desánimo:</span>
                            <span className="truncate italic">«{citaDesanimo}»</span>
                          </span>
                        )}
                      </span>
                      {v && <ChipVeredicto v={v} />}
                      <ChevronRight
                        aria-hidden="true"
                        className="h-4 w-4 shrink-0 text-border-strong group-hover:text-ink"
                      />
                    </Link>
                  </li>
                )
              })}
            </ul>
          </div>
        ))}
      </div>
    </section>
  )
}

// ── Detalle técnico (se arma solo al abrirlo) ──────────────────────────

function DetalleTecnico({
  data,
  alertsData,
  colors,
}: {
  data: CIIEvolutionLongitudinal
  alertsData: StudentAlertsPayload | null
  colors: [string, string, string]
}) {
  const meanLabel = slopeLabel(data.mean_slope)
  return (
    <>
      <div className="rounded-xl border border-border bg-surface px-5 py-4">
        <div className="mb-3 flex items-center gap-3">
          <span className={`text-3xl leading-none ${meanLabel.color}`} aria-hidden="true">
            {meanLabel.arrow}
          </span>
          <div>
            <div className="text-base font-semibold capitalize text-ink">{meanLabel.label}</div>
            <div className="text-xs text-muted">tendencia general (slope ordinal, ADR-018)</div>
          </div>
        </div>
        <div className="flex flex-wrap gap-x-8 gap-y-2 text-sm">
          <div>
            <span className="font-semibold text-ink">{data.n_episodes_total}</span>
            <span className="ml-1 text-muted">episodios analizables</span>
          </div>
          <div>
            <span className="font-semibold text-ink">{data.n_groups_evaluated}</span>
            <span className="ml-1 text-muted">templates</span>
          </div>
          <div>
            <span className="font-mono font-semibold text-ink">
              {data.mean_slope === null
                ? "—"
                : `${data.mean_slope > 0 ? "+" : ""}${data.mean_slope.toFixed(3)}`}
            </span>
            <span className="ml-1 text-muted">slope prom.</span>
          </div>
          <div className="self-end text-xs text-muted">labeler v{data.labeler_version}</div>
        </div>
      </div>

      {alertsData && (
        <div className="rounded-xl border border-border bg-surface px-5 py-4 text-sm">
          {alertsData.alerts.length > 0 ? (
            <p>
              {alertsData.n_alerts} alerta{alertsData.n_alerts !== 1 ? "s" : ""}
              {alertsData.quartile &&
                ` · ${QUARTILE_LABELS[alertsData.quartile] ?? alertsData.quartile}`}
            </p>
          ) : (
            <p>
              <strong>Sin alertas</strong>: el estudiante está dentro del rango esperado de la
              cohorte
              {alertsData.quartile && ` (${QUARTILE_LABELS[alertsData.quartile]})`}.
            </p>
          )}
        </div>
      )}

      {/* ADR-053: marcador anti-reificación del perfil de apropiación. */}
      <p
        className="text-[11px] italic leading-relaxed text-muted"
        data-testid="appropriation-reification-disclaimer"
      >
        {APPROPRIATION_REIFICATION_DISCLAIMER}
      </p>

      {data.evolution_per_template.length > 0 && (
        <TemplateTable
          entries={data.evolution_per_template}
          colors={colors}
          labelerVersion={data.labeler_version}
        />
      )}
    </>
  )
}

function TemplateTable({
  entries,
  colors,
  labelerVersion,
}: {
  entries: CIIEvolutionTemplate[]
  colors: [string, string, string]
  labelerVersion: string
}) {
  return (
    <div className="overflow-hidden rounded-xl border border-border bg-surface">
      <table className="w-full text-sm">
        <thead className="bg-canvas text-left text-xs uppercase tracking-wider text-muted border-b border-border">
          <tr>
            <th className="px-4 py-2.5 font-medium">Template</th>
            <th className="px-4 py-2.5 font-medium">N episodios</th>
            <th className="px-4 py-2.5 font-medium">Trayectoria ordinal</th>
            <th className="px-4 py-2.5 font-medium">Tendencia</th>
            <th className="px-4 py-2.5 font-medium text-right">Slope</th>
          </tr>
        </thead>
        <tbody>
          {entries.map((entry) => {
            const { label, arrow, color } = slopeLabel(entry.slope)
            return (
              <tr key={entry.template_id} className="border-b border-border last:border-0">
                <td className="px-4 py-3 font-mono text-xs text-muted break-all">
                  {entry.template_id}
                </td>
                <td className="px-4 py-3 text-ink">{entry.n_episodes}</td>
                <td className="px-4 py-3">
                  <Sparkline scores={entry.scores_ordinal} colors={colors} />
                </td>
                <td className="px-4 py-3">
                  <div className={`flex items-center gap-1.5 ${color}`}>
                    <span className="text-xl leading-none">{arrow}</span>
                    <span className="capitalize">{label}</span>
                  </div>
                </td>
                <td className="px-4 py-3 text-right font-mono text-ink">
                  {entry.slope === null
                    ? "sin slope"
                    : `${entry.slope > 0 ? "+" : ""}${entry.slope.toFixed(3)}`}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
      <div className="border-t border-border bg-canvas px-4 py-2 text-xs text-muted">
        Cada punto es un episodio (
        <Badge className="text-white border-0" style={{ background: colors[0] }}>
          delegación=0
        </Badge>{" "}
        <Badge className="text-white border-0" style={{ background: colors[1] }}>
          superficial=1
        </Badge>{" "}
        <Badge className="text-white border-0" style={{ background: colors[2] }}>
          reflexiva=2
        </Badge>
        ), ordenado por fecha de clasificación. Labeler v{labelerVersion}.
      </div>
    </div>
  )
}
