/**
 * Pagina "Mi progreso" del web-student (F9).
 *
 * Vista de SOLO LECTURA de la progresion pedagogica longitudinal del alumno:
 *   0. Sus trabajos practicos: cuantos ejercicios hizo y si entrego (HU-112).
 *   1. Trayectoria de apropiacion en problemas analogos (CII longitudinal, ADR-018).
 *   2. Sus episodios cerrados (al alumno se le dicen «ejercicios», HU-112).
 *   3. Señales pedagogicas vs su cohorte (alertas, ADR-022) — cuando hay datos.
 *
 * NO es un ranking. Es como fue cambiando SU forma de trabajar con el tutor a
 * lo largo de TPs parecidas. Presentacion no-reificante (ADR-053): los tres
 * modos de apropiacion son cualitativos, no un puntaje. La "tendencia" (slope)
 * NO se le muestra al alumno (HU-112 C04): un «En descenso» a quien hizo todo
 * bien confundia; queda solo la trayectoria punto por punto.
 *
 * Textos visibles: nunca «episodio» (HU-112 C02). Los `data-testid` y los
 * nombres internos conservan «episodio» a proposito.
 *
 * Endpoints (analytics-service, via ROUTE_MAP `/api/v1/analytics`):
 *   - GET /student/me/episodes?comision_id=X          (listStudentEpisodes, ya en api.ts)
 *   - GET /student/me/cii-evolution-longitudinal?comision_id=X  (fetch inline)
 *   - GET /student/me/alerts?comision_id=X                       (fetch inline, HU-018)
 *   - GET /entregas?comision_id=X&propias=true                   (listMisEntregas, HU-112)
 *
 * Los tres de analytics son `/me`: el backend toma el pseudonimo del token. Los endpoints
 * con `{pseudonym}` en el path aplican `require_student_progress_access`, y
 * con Clerk el alumno trae `estudiante,docente`, cae en la rama de staff y
 * recibe 403. El pseudonimo (`getCurrentUserUuid()`, con fallback al que
 * devuelve `/student/me/episodes`) solo queda en las query keys, para que el
 * cache no mezcle identidades.
 *
 * k-anonymity: si CII devuelve `sufficient_data=false` (todos los grupos con
 * N<3) o alerts trae `cohort_stats.insufficient_data=true` (cohorte N<5), lo
 * mostramos con un mensaje amable, nunca como error.
 */
import { HelpButton } from "@platform/ui"
import { useQueries, useQuery } from "@tanstack/react-query"
import { Link, useNavigate } from "@tanstack/react-router"
import { ArrowLeft, ClipboardList, History, Info, Sparkles } from "lucide-react"
import { type ReactNode, useState } from "react"
import { getCurrentUserUuid } from "../auth"
import {
  type Entrega,
  type MateriaInscripta,
  type StudentEpisode,
  listEjerciciosTp,
  listMisEntregas,
  listMisMaterias,
  listStudentEpisodes,
} from "../lib/api"
import { type SeñalAlumno, señalesParaAlumno } from "../lib/senalesAlumno"

// ── Tipos de los endpoints F9 (fetch inline: NO tocamos lib/api.ts) ──────
// FOLLOW-UP: si esta vista se estabiliza, promover fetchCiiEvolution /
// fetchStudentAlerts + estos tipos a src/lib/api.ts para reuso.

interface CIIEvolutionGroup {
  n_episodes: number
  /** Secuencia ordinal de apropiacion por episodio analogo: 0=delegacion,
   * 1=superficial, 2=reflexiva. Ordenada por `classified_at`. */
  scores_ordinal: number[]
  slope: number | null
  insufficient_data: boolean
}

interface CIIEvolutionTemplate extends CIIEvolutionGroup {
  template_id: string
}

interface CIIEvolutionUnidad extends CIIEvolutionGroup {
  unidad_id: string
  unidad_nombre: string
}

interface CIIEvolutionLongitudinal {
  student_pseudonym: string
  comision_id: string
  n_groups_evaluated: number
  n_groups_insufficient: number
  n_episodes_total: number
  evolution_per_template: CIIEvolutionTemplate[]
  evolution_per_unidad: CIIEvolutionUnidad[]
  mean_slope: number | null
  sufficient_data: boolean
  labeler_version: string
}

interface StudentAlert {
  code: string
  severity: "low" | "medium" | "high"
  title: string
  detail: string
  threshold_used: string
  z_score: number | null
}

interface StudentAlerts {
  student_pseudonym: string
  comision_id: string
  labeler_version: string
  student_slope: number | null
  cohort_stats: { insufficient_data?: boolean; n_students_evaluated?: number }
  quartile: "Q1" | "Q2" | "Q3" | "Q4" | null
  alerts: StudentAlert[]
  n_alerts: number
  highest_severity: "low" | "medium" | "high" | null
}

async function fetchCiiEvolution(comisionId: string): Promise<CIIEvolutionLongitudinal> {
  const qs = new URLSearchParams({ comision_id: comisionId })
  const r = await fetch(
    // `/me` y no `/{pseudonym}`: el endpoint con path param aplica el guard de
    // docente y le devolvia 403 a los alumnos — ver el docstring de
    // `get_my_cii_evolution_longitudinal` en analytics-service. Mismo patron
    // que `/student/me/episodes`, que es por lo que ESE bloque de esta misma
    // pantalla cargaba bien mientras este fallaba.
    `/api/v1/analytics/student/me/cii-evolution-longitudinal?${qs.toString()}`,
  )
  if (!r.ok) throw new Error(`cii-evolution-longitudinal failed: ${r.status}`)
  return (await r.json()) as CIIEvolutionLongitudinal
}

async function fetchStudentAlerts(comisionId: string): Promise<StudentAlerts> {
  const qs = new URLSearchParams({ comision_id: comisionId })
  // HU-018 (F15): `/me`, mismo motivo que `fetchCiiEvolution` arriba. Ver el
  // docstring de `get_my_student_alerts` en analytics-service.
  const r = await fetch(`/api/v1/analytics/student/me/alerts?${qs.toString()}`)
  if (!r.ok) throw new Error(`student alerts failed: ${r.status}`)
  return (await r.json()) as StudentAlerts
}

// ── Escala de apropiacion (cualitativa, NO un puntaje) ───────────────────
// Colores: tokens canonicos `--color-appropriation-*` del DS (theme.css), los mismos
// que usa el panel docente. NO usar `level-n4` (terracota): es el nivel N4, no una
// categoria de apropiacion. Siguen siendo cualitativos, no un puntaje.

export interface ModoApropiacion {
  label: string
  short: string
  color: string
}

// HU-018 C02: `label` y `short` los lee el alumno, sin la jerga del modelo
// ("apropiacion", "delegacion"). Lo vigila `tests/Hu018TextosAlumno.test.ts`.
// HU-112 C03: la delegacion NO dice que el tutor hizo el ejercicio (el tutor se
// niega a dar codigo): dice lo que hizo el alumno. Mismo texto que
// `appropriationLabel` de `TareaSelector`.
export const MODOS: Record<number, ModoApropiacion> = {
  0: {
    label: "Le pediste la solución al tutor",
    short: "Le pediste la solución al tutor",
    color: "var(--color-appropriation-delegacion)",
  },
  1: {
    label: "Resolviste, con poca reflexión",
    short: "Poca reflexión",
    color: "var(--color-appropriation-superficial)",
  },
  2: {
    label: "Pensaste con el tutor",
    short: "Pensaste con el tutor",
    color: "var(--color-appropriation-reflexiva)",
  },
}

// sobreuso-no-es-delegacion: la pasiva que vino SOLO de la regla de sobreuso
// mide frecuencia de consultas, no delegacion. No se le muestra al alumno como
// "Delegacion": se le muestra como alerta de ritmo, con color de alerta.
// HU-007: quien decide es el backend (`pasiva_por_sobreuso`); una pasiva que
// confirmo un docente o decidio el juez llega con `false` y sigue como Delegacion.
const MODO_SOBREUSO: ModoApropiacion = {
  label: "Muchas consultas seguidas",
  short: "Muchas consultas",
  color: "var(--color-warning)",
}

// HU-018 R04: el autonomo (sin tutor) es un eje ortogonal, no un punto de la
// escala: tiene chip propio en la lista de episodios, pero NO entra a
// `APPROPRIATION_TO_ORDINAL` ni a la trayectoria. Color neutro, como en la
// lista de TPs (`TareaSelector.appropriationColor`).
const MODO_AUTONOMO: ModoApropiacion = {
  label: "Trabajaste sin tutor",
  short: "Trabajaste sin tutor",
  color: "var(--color-neutral)",
}

const APPROPRIATION_TO_ORDINAL: Record<string, number> = {
  delegacion_pasiva: 0,
  apropiacion_superficial: 1,
  apropiacion_reflexiva: 2,
}

// ── Pagina ───────────────────────────────────────────────────────────────

export interface MiProgresoPageProps {
  /** Comision elegida al entrar (HU-035, `/progreso?comisionId=`). Solo se
   * usa si es una de las comisiones del alumno. */
  comisionIdInicial?: string
}

export function MiProgresoPage({ comisionIdInicial }: MiProgresoPageProps = {}) {
  const navigate = useNavigate()

  const materiasQuery = useQuery({
    queryKey: ["mis-materias"],
    queryFn: () => listMisMaterias(),
    staleTime: 5 * 60 * 1000,
  })

  const materias = materiasQuery.data ?? []
  const [selectedComisionId, setSelectedComisionId] = useState<string | null>(null)
  const inicialValida =
    comisionIdInicial && materias.some((m) => m.comision_id === comisionIdInicial)
      ? comisionIdInicial
      : null
  const comisionId = selectedComisionId ?? inicialValida ?? materias[0]?.comision_id ?? null

  return (
    <div className="page-enter flex-1 overflow-y-auto px-4 pt-6 pb-10 sm:px-6 md:px-10 md:pt-8 md:pb-14">
      <div>
        {comisionIdInicial ? (
          <Link
            to="/curso/$comisionId"
            params={{ comisionId: comisionIdInicial }}
            className="press-shrink inline-flex items-center gap-1.5 text-xs text-muted hover:text-ink mb-6"
            data-testid="mi-progreso-back"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            Volver al curso
          </Link>
        ) : (
          <Link
            to="/"
            className="press-shrink inline-flex items-center gap-1.5 text-xs text-muted hover:text-ink mb-6"
            data-testid="mi-progreso-back"
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            Volver a Mis cursos
          </Link>
        )}

        <header className="animate-fade-in-down mb-8 flex items-start justify-between gap-4">
          <div className="min-w-0">
            <p className="text-[11px] font-mono uppercase tracking-[0.12em] text-muted mb-2">
              Tu recorrido
            </p>
            <h1 className="text-3xl font-semibold tracking-tight text-ink leading-none">
              Mi progreso
            </h1>
            <p className="text-sm text-muted leading-relaxed mt-2 max-w-xl">
              Cuántos ejercicios hiciste en cada trabajo práctico, si lo entregaste y cómo fuiste
              trabajando con el tutor. No te compara con nadie: es tu recorrido, para vos.
            </p>
          </div>
          <HelpButton title="Mi progreso" content={progresoHelp} />
        </header>

        {materiasQuery.isLoading && <LoadingSkeleton />}
        {materiasQuery.error && <ErrorPanel error={String(materiasQuery.error)} />}
        {!materiasQuery.isLoading && !materiasQuery.error && materias.length === 0 && (
          <NoMateriasState onGoHome={() => navigate({ to: "/" })} />
        )}

        {!materiasQuery.isLoading && !materiasQuery.error && comisionId && (
          <>
            {materias.length > 1 && (
              <MateriaPicker
                materias={materias}
                selected={comisionId}
                onSelect={setSelectedComisionId}
              />
            )}
            <ProgresoContent comisionId={comisionId} />
          </>
        )}
      </div>
    </div>
  )
}

// ── Contenido por comision ───────────────────────────────────────────────

function ProgresoContent({ comisionId }: { comisionId: string }) {
  const episodesQuery = useQuery({
    queryKey: ["mi-progreso", "episodes", comisionId],
    queryFn: () => listStudentEpisodes(comisionId),
    staleTime: 60 * 1000,
  })

  // El pseudonimo ES el X-User-Id que ve el gateway. getCurrentUserUuid() lo
  // tiene (mismo valor que el fetch-patch envia); si aun no esta seteado,
  // caemos al que resuelve el propio backend en /student/me/episodes.
  const pseudonym = getCurrentUserUuid() ?? episodesQuery.data?.student_pseudonym ?? null

  const ciiQuery = useQuery({
    queryKey: ["mi-progreso", "cii", comisionId, pseudonym],
    queryFn: () => fetchCiiEvolution(comisionId),
    enabled: !!pseudonym,
    staleTime: 60 * 1000,
  })

  const alertsQuery = useQuery({
    queryKey: ["mi-progreso", "alerts", comisionId, pseudonym],
    queryFn: () => fetchStudentAlerts(comisionId),
    enabled: !!pseudonym,
    staleTime: 60 * 1000,
  })

  // HU-112 C01: lo que el alumno busca primero, cuántos hizo y si entregó.
  // Query propia: si falla, el resto de la página sigue (N02).
  const entregasQuery = useQuery({
    queryKey: ["mi-progreso", "entregas", comisionId],
    queryFn: () => listMisEntregas(comisionId),
    staleTime: 60 * 1000,
  })

  return (
    <div className="space-y-10">
      <TrabajosPracticosSection query={entregasQuery} />
      <TrayectoriaSection query={ciiQuery} episodes={episodesQuery.data?.episodes ?? []} />
      <SeñalesSection query={alertsQuery} />
      <EpisodiosSection query={episodesQuery} />
    </div>
  )
}

// ── Seccion 0: tus trabajos practicos (HU-112) ───────────────────────────

/**
 * HU-112 C06: el nombre del TP sin repetir el codigo. Si el titulo ya empieza
 * con el codigo (sin espacios ni mayusculas: «TP1» y «TP 1 · Secuenciales»),
 * va solo el titulo.
 */
export function nombreTp(codigo: string | null | undefined, titulo: string | null | undefined) {
  if (codigo && titulo) {
    const normal = (x: string) => x.replace(/\s+/g, "").toLowerCase()
    return normal(titulo).startsWith(normal(codigo)) ? titulo : `${codigo} · ${titulo}`
  }
  return titulo ?? codigo ?? null
}

const NOTA = new Intl.NumberFormat("es-AR", { maximumFractionDigits: 2 })

/** HU-112 C01: el estado de la entrega en palabras. */
export function estadoEntregaEnPalabras(entrega: Pick<Entrega, "estado" | "nota_final">): string {
  switch (entrega.estado) {
    case "draft":
      return "Sin entregar"
    case "submitted":
      return "Entregado · falta la nota"
    case "graded":
      return entrega.nota_final != null ? `Nota ${NOTA.format(entrega.nota_final)}` : "Corregido"
    case "returned":
      return "Devuelto para corregir"
  }
}

/** HU-112 C01: «N de M ejercicios hechos»; `null` sin ejercicios (N01). */
export function ejerciciosHechos(entrega: Pick<Entrega, "ejercicio_estados">): string | null {
  const total = entrega.ejercicio_estados?.length ?? 0
  if (total === 0) return null
  const hechos = entrega.ejercicio_estados.filter((e) => e.completado).length
  return total === 1 ? `${hechos} de 1 ejercicio hecho` : `${hechos} de ${total} ejercicios hechos`
}

const PUNTO_ESTADO: Record<Entrega["estado"], string> = {
  draft: "var(--color-border-strong)",
  submitted: "var(--color-accent-brand)",
  graded: "var(--color-appropriation-reflexiva)",
  returned: "var(--color-warning)",
}

function TrabajosPracticosSection({
  query,
}: {
  query: ReturnType<typeof useQuery<Entrega[]>>
}) {
  const entregas = [...(query.data ?? [])].sort((a, b) =>
    (a.tarea_titulo ?? a.tarea_codigo ?? "").localeCompare(
      b.tarea_titulo ?? b.tarea_codigo ?? "",
      "es",
      { numeric: true },
    ),
  )
  return (
    <section aria-labelledby="progreso-tps-title" className="animate-fade-in-up">
      <SectionHeader
        id="progreso-tps-title"
        icon={<ClipboardList className="h-4 w-4 text-accent-brand" aria-hidden="true" />}
        title="Tus trabajos prácticos"
        subtitle="Cuántos ejercicios hiciste en cada uno y si ya lo entregaste."
      />

      {query.isLoading && <div className="skeleton h-24 rounded-xl mt-4" />}
      {/* N02: avisa corto; la trayectoria y la lista de ejercicios siguen. */}
      {query.error && (
        <p data-testid="mi-progreso-tps-error" className="mt-4 text-sm text-muted">
          Ahora no pudimos cargar tus trabajos prácticos. Probá de nuevo más tarde.
        </p>
      )}

      {query.data && entregas.length === 0 && (
        <div
          data-testid="mi-progreso-tps-empty"
          className="mt-4 rounded-xl border border-border bg-surface p-6"
        >
          <p className="text-sm font-medium text-ink mb-1">Todavía no empezaste ningún TP</p>
          <p className="text-sm text-muted leading-relaxed max-w-lg">
            Cuando abras un trabajo práctico, va a aparecer acá con cuántos ejercicios llevás
            hechos.
          </p>
        </div>
      )}

      {entregas.length > 0 && (
        <ul
          className="mt-4 rounded-xl border border-border bg-surface divide-y divide-border-soft overflow-hidden"
          data-testid="mi-progreso-tps-list"
        >
          {entregas.map((e) => {
            const hechos = ejerciciosHechos(e)
            return (
              <li
                key={e.id}
                className="px-5 py-4 flex items-center gap-4"
                data-testid="mi-progreso-tp"
              >
                <div className="flex-1 min-w-0">
                  <p className="text-sm font-medium text-ink truncate">
                    {e.tarea_titulo ?? e.tarea_codigo ?? "Trabajo práctico"}
                  </p>
                  {hechos && <p className="text-xs text-muted mt-0.5">{hechos}</p>}
                </div>
                <span className="shrink-0 inline-flex items-center gap-1.5 text-xs font-medium text-ink">
                  <span
                    aria-hidden="true"
                    className="inline-block w-2 h-2 rounded-full"
                    style={{ backgroundColor: PUNTO_ESTADO[e.estado] }}
                  />
                  {estadoEntregaEnPalabras(e)}
                </span>
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}

// ── Seccion 1: trayectoria de apropiacion (CII longitudinal) ─────────────

function TrayectoriaSection({
  query,
  episodes,
}: {
  query: ReturnType<typeof useQuery<CIIEvolutionLongitudinal>>
  episodes: StudentEpisode[]
}) {
  // template_id -> titulo legible, derivado de los episodios del alumno. El
  // endpoint CII solo trae UUIDs de template, no nombres; los episodios si.
  const templateTitles = new Map<string, string>()
  for (const ep of episodes) {
    if (ep.template_id && ep.tarea_titulo && !templateTitles.has(ep.template_id)) {
      templateTitles.set(ep.template_id, ep.tarea_titulo)
    }
  }

  return (
    <section aria-labelledby="progreso-trayectoria-title" className="animate-fade-in-up">
      <SectionHeader
        id="progreso-trayectoria-title"
        icon={<Sparkles className="h-4 w-4 text-accent-brand" aria-hidden="true" />}
        title="Tu trayectoria en tareas parecidas"
        subtitle="Cada fila junta tus ejercicios de una misma unidad o de ejercicios parecidos, y muestra cómo trabajaste, del primero al último."
      />

      {query.isLoading && <div className="skeleton h-40 rounded-xl mt-4" />}
      {query.error && <ErrorPanel error={String(query.error)} />}

      {query.data && <TrayectoriaBody data={query.data} templateTitles={templateTitles} />}
    </section>
  )
}

function TrayectoriaBody({
  data,
  templateTitles,
}: {
  data: CIIEvolutionLongitudinal
  templateTitles: Map<string, string>
}) {
  // Preferimos los grupos por template (agrupamiento canonico ADR-018); si el
  // piloto no tiene templates configurados, caemos a los grupos por unidad.
  const templateGroups = data.evolution_per_template.map((g) => ({
    key: g.template_id,
    nombre: templateTitles.get(g.template_id) ?? "Problema parecido",
    grupo: g as CIIEvolutionGroup,
  }))
  const unidadGroups = data.evolution_per_unidad.map((g) => ({
    key: g.unidad_id,
    nombre: g.unidad_nombre,
    grupo: g as CIIEvolutionGroup,
  }))
  const groups = templateGroups.length > 0 ? templateGroups : unidadGroups

  const withData = groups.filter((g) => !g.grupo.insufficient_data)
  const pending = groups.filter((g) => g.grupo.insufficient_data)

  // k-anonymity / RN-130: sin ningun grupo con N>=3 episodios analogos, no hay
  // trayectoria que dibujar todavia. Mensaje amable, nunca un error.
  if (withData.length === 0) {
    return (
      <div className="mt-4 space-y-4">
        <Leyenda />
        <div
          data-testid="mi-progreso-trayectoria-insuficiente"
          className="rounded-xl border border-border bg-surface p-6"
        >
          <p className="text-sm font-medium text-ink mb-1">
            Todavía no hay trayectoria para mostrar
          </p>
          <p className="text-sm text-muted leading-relaxed max-w-lg">
            Para ver cómo evoluciona tu forma de trabajar necesitás al menos 3 ejercicios cerrados
            en tareas del mismo tipo. Ya llevás {data.n_episodes_total}{" "}
            {data.n_episodes_total === 1 ? "ejercicio" : "ejercicios"}: seguí resolviendo y esta
            sección se va a ir llenando sola.
          </p>
        </div>
      </div>
    )
  }

  return (
    <div className="mt-4 space-y-4">
      <Leyenda />
      <ul
        className="rounded-xl border border-border bg-surface divide-y divide-border-soft overflow-hidden"
        data-testid="mi-progreso-trayectoria-list"
      >
        {withData.map(({ key, nombre, grupo }) => (
          <li key={key} className="px-5 py-5">
            <TrayectoriaRow nombre={nombre} grupo={grupo} />
          </li>
        ))}
      </ul>

      {pending.length > 0 && (
        <p className="text-xs text-muted-soft leading-relaxed">
          {pending.length}{" "}
          {pending.length === 1
            ? "tarea más se va a sumar cuando tenga"
            : "tareas más se van a sumar cuando tengan"}{" "}
          3 o más ejercicios cerrados.
        </p>
      )}
    </div>
  )
}

function TrayectoriaRow({
  nombre,
  grupo,
}: {
  nombre: string
  grupo: CIIEvolutionGroup
}) {
  const ultimo = grupo.scores_ordinal[grupo.scores_ordinal.length - 1]
  const modo = ultimo != null ? MODOS[ultimo] : undefined
  return (
    <div>
      <div className="mb-3">
        <div className="min-w-0">
          <p className="text-sm font-medium text-ink truncate">{nombre}</p>
          <p className="text-xs text-muted mt-0.5">
            {/* HU-104: son ejercicios distintos, no reintentos. HU-112 C02: al
                alumno no se le dice «episodio». */}
            {grupo.n_episodes} {grupo.n_episodes === 1 ? "ejercicio" : "ejercicios"}
            {modo && (
              <>
                <span className="text-muted-soft mx-1.5">·</span>
                último: {modo.short.toLowerCase()}
              </>
            )}
          </p>
        </div>
      </div>
      <TrayectoriaStrip scores={grupo.scores_ordinal} nombre={nombre} />
    </div>
  )
}

/**
 * Sparkline de apropiacion: una lane por cada modo (reflexiva arriba), un punto
 * por episodio analogo conectado en orden cronologico. Accesible via aria-label
 * que enumera la secuencia en palabras.
 */
function TrayectoriaStrip({ scores, nombre }: { scores: number[]; nombre: string }) {
  const n = scores.length
  const W = 100
  const H = 46
  const padX = 6
  const laneY = [10, 23, 36] // ordinal 2, 1, 0 (arriba a abajo)
  const yFor = (ordinal: number) => laneY[2 - ordinal] ?? laneY[2]
  const xFor = (i: number) => (n <= 1 ? W / 2 : padX + (i * (W - 2 * padX)) / (n - 1))

  const points = scores.map((s, i) => ({ x: xFor(i), y: yFor(s), s }))
  const polyline = points.map((p) => `${p.x},${p.y}`).join(" ")

  const aria = `Trayectoria en ${nombre}: ${scores.map((s) => MODOS[s]?.short ?? "").join(", ")}.`

  return (
    <svg
      viewBox={`0 0 ${W} ${H}`}
      preserveAspectRatio="none"
      className="w-full h-12"
      role="img"
      aria-label={aria}
      data-testid="mi-progreso-strip"
    >
      {/* Lineas guia de las 3 lanes */}
      {laneY.map((y) => (
        <line
          key={y}
          x1={padX}
          y1={y}
          x2={W - padX}
          y2={y}
          stroke="var(--color-border-soft)"
          strokeWidth={0.5}
          vectorEffect="non-scaling-stroke"
        />
      ))}
      {/* Recorrido */}
      {n > 1 && (
        <polyline
          points={polyline}
          fill="none"
          stroke="var(--color-border-strong)"
          strokeWidth={1}
          vectorEffect="non-scaling-stroke"
          strokeLinejoin="round"
          strokeLinecap="round"
        />
      )}
      {/* Puntos por episodio */}
      {points.map((p, i) => (
        <circle
          key={`${p.x}-${i}`}
          cx={p.x}
          cy={p.y}
          r={2.6}
          fill={MODOS[p.s]?.color ?? "var(--color-muted)"}
          stroke="var(--color-surface)"
          strokeWidth={0.8}
          vectorEffect="non-scaling-stroke"
        />
      ))}
    </svg>
  )
}

function Leyenda() {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5" aria-hidden="true">
      {[2, 1, 0].map((ord) => {
        const m = MODOS[ord]
        if (!m) return null
        return (
          <span key={ord} className="inline-flex items-center gap-1.5">
            <span
              className="inline-block w-2.5 h-2.5 rounded-full"
              style={{ backgroundColor: m.color }}
            />
            <span className="text-xs text-muted">{m.label}</span>
          </span>
        )
      })}
    </div>
  )
}

// ── Seccion 2: señales pedagogicas (alertas vs cohorte) ──────────────────

function SeñalesSection({
  query,
}: {
  query: ReturnType<typeof useQuery<StudentAlerts>>
}) {
  if (query.isLoading) {
    return (
      <section className="animate-fade-in-up">
        <SectionHeader
          icon={<Info className="h-4 w-4 text-accent-brand" aria-hidden="true" />}
          title="Señales para acompañarte"
        />
        <div className="skeleton h-24 rounded-xl mt-4" />
      </section>
    )
  }
  // Un error en alertas NO debe romper la pagina: es una seccion secundaria.
  // HU-018 (F15): tampoco se calla ni muestra el error crudo (un 403 decia
  // "student alerts failed: 403"); avisa corto y el resto sigue.
  if (query.error) {
    return (
      <section className="animate-fade-in-up">
        <SectionHeader
          icon={<Info className="h-4 w-4 text-accent-brand" aria-hidden="true" />}
          title="Señales para acompañarte"
        />
        <p data-testid="mi-progreso-señales-error" className="mt-4 text-sm text-muted">
          Ahora no pudimos cargar las señales. Probá de nuevo más tarde.
        </p>
      </section>
    )
  }
  if (!query.data) return null

  const data = query.data
  const cohortInsufficient = data.cohort_stats?.insufficient_data === true

  return (
    <section aria-labelledby="progreso-señales-title" className="animate-fade-in-up">
      <SectionHeader
        id="progreso-señales-title"
        icon={<Info className="h-4 w-4 text-accent-brand" aria-hidden="true" />}
        title="Señales para acompañarte"
        subtitle="Pistas para que sepas dónde apoyarte. Nunca son una nota."
      />

      {cohortInsufficient ? (
        <div
          data-testid="mi-progreso-señales-insuficiente"
          className="mt-4 rounded-xl border border-border bg-surface p-6"
        >
          <p className="text-sm font-medium text-ink mb-1">Todavía no hay señales para mostrar</p>
          <p className="text-sm text-muted leading-relaxed max-w-lg">
            Las señales aparecen cuando hay suficientes ejercicios cerrados en tu comisión. Mientras
            tanto, seguí a tu ritmo.
          </p>
        </div>
      ) : señalesParaAlumno(data.alerts).length === 0 ? (
        <div
          data-testid="mi-progreso-señales-ok"
          className="mt-4 rounded-xl border border-border bg-surface p-6"
        >
          <p className="text-sm font-medium text-ink mb-1">Sin señales por ahora</p>
          <p className="text-sm text-muted leading-relaxed max-w-lg">
            No hay nada que marcar en tu recorrido reciente. Seguí a tu ritmo.
          </p>
        </div>
      ) : (
        <ul className="mt-4 space-y-3" data-testid="mi-progreso-señales-list">
          {señalesParaAlumno(data.alerts).map((s) => (
            <li key={s.key}>
              <SeñalCard señal={s} />
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function SeñalCard({ señal }: { señal: SeñalAlumno }) {
  // Severidad -> tono. Medium/high usan warning-soft (calido, sin alarmar);
  // low se queda en surface neutro. Nunca danger: no es un error del alumno.
  const strong = señal.severity === "high" || señal.severity === "medium"
  const container = strong ? "border-warning/30 bg-warning-soft" : "border-border bg-surface"
  return (
    <div
      className={`rounded-xl border p-5 ${container}`}
      data-testid="mi-progreso-señal"
      data-severity={señal.severity}
    >
      <p className="text-sm font-semibold text-ink mb-1">{señal.title}</p>
      <p className="text-sm text-body leading-relaxed">{señal.detail}</p>
    </div>
  )
}

// ── Seccion 3: episodios cerrados («Tus ejercicios» para el alumno) ──────

function EpisodiosSection({
  query,
}: {
  query: ReturnType<typeof useQuery<Awaited<ReturnType<typeof listStudentEpisodes>>>>
}) {
  const titulos = useTitulosDeEjercicios(query.data?.episodes ?? [])
  return (
    <section aria-labelledby="progreso-episodios-title" className="animate-fade-in-up">
      <SectionHeader
        id="progreso-episodios-title"
        icon={<History className="h-4 w-4 text-accent-brand" aria-hidden="true" />}
        title="Tus ejercicios"
        subtitle="Cada ejercicio que trabajaste con el tutor, del más reciente al más viejo."
      />

      {query.isLoading && <div className="skeleton h-32 rounded-xl mt-4" />}
      {query.error && <ErrorPanel error={String(query.error)} />}

      {query.data && query.data.episodes.length === 0 && (
        <div
          data-testid="mi-progreso-episodios-empty"
          className="mt-4 rounded-xl border border-border bg-surface p-6"
        >
          <p className="text-sm font-medium text-ink mb-1">Todavía no cerraste ejercicios</p>
          <p className="text-sm text-muted leading-relaxed max-w-lg">
            Cuando resuelvas un ejercicio con el tutor y lo cierres, va a aparecer acá con cómo
            trabajaste.
          </p>
        </div>
      )}

      {query.data && query.data.episodes.length > 0 && (
        <ul
          className="mt-4 rounded-xl border border-border bg-surface divide-y divide-border-soft overflow-hidden"
          data-testid="mi-progreso-episodios-list"
        >
          {query.data.episodes.map((ep) => (
            <li key={ep.episode_id}>
              <EpisodioRow
                episode={ep}
                ejercicioTitulo={ep.ejercicio_id ? titulos.get(ep.ejercicio_id) : undefined}
              />
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

/**
 * HU-104: `ejercicio_id` -> titulo del banco, pidiendo los ejercicios una vez
 * por TP distinto (solo de los TPs con algun episodio por ejercicio; el
 * `problema_id` del episodio es el id del TP). Best-effort: si un pedido falla,
 * esos episodios se siguen nombrando por su TP. La key es la misma que usa la
 * pestaña de TPs de la unidad, asi que comparten cache.
 */
function useTitulosDeEjercicios(episodes: StudentEpisode[]): Map<string, string> {
  const tps = [...new Set(episodes.filter((e) => e.ejercicio_id).map((e) => e.problema_id))]
  const consultas = useQueries({
    queries: tps.map((tpId) => ({
      queryKey: ["campus", "ejercicios-tp", tpId],
      queryFn: () => listEjerciciosTp(tpId),
      staleTime: 5 * 60 * 1000,
    })),
  })
  const titulos = new Map<string, string>()
  for (const c of consultas) {
    for (const tpe of c.data ?? []) {
      if (tpe.ejercicio?.titulo) titulos.set(tpe.ejercicio_id, tpe.ejercicio.titulo)
    }
  }
  return titulos
}

/** Chip de apropiacion de un episodio; `undefined` = sin clasificar. */
export function modoDeEpisodio(
  episode: Pick<StudentEpisode, "appropriation" | "pasiva_por_sobreuso">,
): ModoApropiacion | undefined {
  if (episode.pasiva_por_sobreuso === true) return MODO_SOBREUSO
  if (episode.appropriation === "autonomo") return MODO_AUTONOMO
  const ordinal =
    episode.appropriation != null ? APPROPRIATION_TO_ORDINAL[episode.appropriation] : undefined
  return ordinal != null ? MODOS[ordinal] : undefined
}

function EpisodioRow({
  episode,
  ejercicioTitulo,
}: {
  episode: StudentEpisode
  /** HU-104: titulo del ejercicio; sin el, el rotulo es solo el TP. */
  ejercicioTitulo?: string | undefined
}) {
  // HU-112 C06: sin repetir el codigo si el titulo ya lo trae.
  const tarea = nombreTp(episode.tarea_codigo, episode.tarea_titulo) ?? "Tarea (sin título)"
  const label = ejercicioTitulo ? `${ejercicioTitulo} · ${tarea}` : tarea
  const fecha = episode.closed_at ?? episode.opened_at
  const modo = modoDeEpisodio(episode)
  const paused = episode.estado === "paused"

  return (
    <div className="px-5 py-4 flex items-start gap-4" data-testid="mi-progreso-episodio">
      <div className="flex-1 min-w-0">
        <p className="text-sm font-medium text-ink truncate">{label}</p>
        <p className="text-xs text-muted mt-0.5">
          {fecha ? formatDate(fecha) : "Sin fecha"}
          <span className="text-muted-soft mx-1.5">·</span>
          {episode.events_count} interacciones
          {paused && (
            <>
              <span className="text-muted-soft mx-1.5">·</span>
              <span className="text-warning">pausado</span>
            </>
          )}
        </p>
      </div>
      {/* HU-112 C05: el rotulo va en tinta (naranja sobre crema no se leia,
          1,91 a 1); el color de la categoria queda en el punto y en el fondo. */}
      {modo ? (
        <span
          className="shrink-0 inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-medium text-ink"
          style={{
            backgroundColor: `color-mix(in oklch, transparent, ${modo.color} 12%)`,
          }}
        >
          <span
            className="inline-block w-2 h-2 rounded-full"
            style={{ backgroundColor: modo.color }}
          />
          {modo.short}
        </span>
      ) : (
        <span className="shrink-0 text-[11px] text-muted-soft">Sin datos suficientes</span>
      )}
    </div>
  )
}

// ── Selector de materia (solo si el alumno cursa mas de una) ─────────────

function MateriaPicker({
  materias,
  selected,
  onSelect,
}: {
  materias: MateriaInscripta[]
  selected: string
  onSelect: (comisionId: string) => void
}) {
  return (
    <fieldset className="mb-8 m-0 p-0 border-0">
      <legend className="text-[11px] font-mono uppercase tracking-[0.12em] text-muted mb-2 p-0">
        Materia
      </legend>
      <div className="flex flex-wrap gap-2">
        {materias.map((m) => {
          const active = m.comision_id === selected
          return (
            <button
              key={m.inscripcion_id}
              type="button"
              onClick={() => onSelect(m.comision_id)}
              aria-pressed={active}
              className={`press-shrink px-3 py-1.5 rounded-md border text-xs font-medium transition-colors ${
                active
                  ? "border-accent-brand/40 bg-accent-brand-soft text-accent-brand-deep"
                  : "border-border bg-surface text-body hover:bg-surface-alt"
              }`}
            >
              <span className="font-mono">{m.codigo}</span>
              <span className="text-muted-soft mx-1">·</span>
              {m.nombre}
            </button>
          )
        })}
      </div>
    </fieldset>
  )
}

// ── Auxiliares de presentacion ───────────────────────────────────────────

function SectionHeader({
  id,
  icon,
  title,
  subtitle,
}: {
  id?: string
  icon: ReactNode
  title: string
  subtitle?: string
}) {
  return (
    <div>
      <div className="flex items-center gap-2">
        {icon}
        <h2 id={id} className="text-lg font-semibold tracking-tight text-ink">
          {title}
        </h2>
      </div>
      {subtitle && <p className="text-sm text-muted leading-relaxed mt-1.5 max-w-xl">{subtitle}</p>}
    </div>
  )
}

function LoadingSkeleton() {
  return (
    <div className="space-y-6" data-testid="mi-progreso-loading">
      <div className="skeleton h-40 rounded-xl" />
      <div className="skeleton h-24 rounded-xl" />
      <div className="skeleton h-32 rounded-xl" />
    </div>
  )
}

function ErrorPanel({ error }: { error: string }) {
  return (
    <div
      role="alert"
      className="mt-4 rounded-xl border border-danger/30 bg-danger-soft p-6"
      data-testid="mi-progreso-error"
    >
      <p className="text-sm font-semibold text-danger mb-2">
        No pudimos cargar esta parte de tu progreso.
      </p>
      <p className="text-xs font-mono text-danger/80 break-all">{error}</p>
    </div>
  )
}

function NoMateriasState({ onGoHome }: { onGoHome: () => void }) {
  return (
    <div
      data-testid="mi-progreso-no-materias"
      className="rounded-xl border border-border bg-surface p-8 text-center"
    >
      <p className="text-base font-medium text-ink mb-2">Todavía no estás en ninguna comisión</p>
      <p className="text-sm text-muted max-w-md mx-auto leading-relaxed mb-4">
        Cuando te unas a la comisión de tu materia y empieces a trabajar con el tutor, vas a ver acá
        tu progreso.
      </p>
      <button
        type="button"
        onClick={onGoHome}
        className="press-shrink inline-flex items-center gap-1.5 px-4 py-2 rounded-md bg-accent-brand text-white text-sm font-medium hover:opacity-90"
      >
        Ir a mis materias
      </button>
    </div>
  )
}

function formatDate(iso: string): string {
  try {
    return new Date(iso).toLocaleDateString("es-AR", {
      day: "2-digit",
      month: "short",
      year: "numeric",
    })
  } catch {
    return iso
  }
}

// ── Contenido del HelpButton (inline: no tocamos utils/helpContent.tsx) ──

const progresoHelp: ReactNode = (
  <div className="space-y-4 text-muted-soft">
    <p className="text-lg font-medium text-[var(--text-inverse)]">Mi progreso</p>
    <p>
      Esta vista te muestra cuánto llevás hecho y cómo fuiste trabajando con el tutor. No hay
      ranking y no te compara con nadie.
    </p>
    <ul className="list-disc list-inside space-y-2 ml-4">
      <li>
        <strong>Tus trabajos prácticos:</strong> cuántos ejercicios hiciste en cada uno y si ya lo
        entregaste, si falta la nota o si te lo devolvieron para corregir.
      </li>
      <li>
        <strong>Trayectoria:</strong> junta tus ejercicios en tareas parecidas y marca cómo
        trabajaste en cada uno, del primero al último.
      </li>
      <li>
        <strong>Tus ejercicios:</strong> cada ejercicio que trabajaste con el tutor. Cada uno dice
        de qué trabajo práctico es y, si el trabajo tiene varios ejercicios, de cuál.
      </li>
      <li>
        <strong>Tres formas de trabajar:</strong> le pediste la solución al tutor, resolviste con
        poca reflexión, y pensaste con el tutor (entendiste la solución porque la pensaste vos).
      </li>
      <li>
        <strong>Señales:</strong> pistas para acompañarte. Solo aparecen si hay datos suficientes de
        tu comisión, y nunca son una nota.
      </li>
      <li>
        <strong>Es tuyo:</strong> el listado filtra por tu identidad. Solo vos ves esto.
      </li>
    </ul>
  </div>
)
