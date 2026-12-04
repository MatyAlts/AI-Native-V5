/**
 * «Cómo trabajó en este ejercicio» (HU-075, C05 y C05b).
 *
 * Arriba, UN solo bloque de veredicto (`veredicto-principal`, HU-068) con la
 * escala Delegación pasiva · Superficial · Reflexiva y el caso del juez
 * resaltado, o el caso que queda fuera de la escala (Autónomo, Sin poder
 * evaluar con su motivo, Uso intensivo del tutor, Todavía sin veredicto del
 * juez). La regla vive en `utils/veredicto.ts`, compartida con la corrección y
 * con la vista del alumno.
 *
 * Después, las cuatro preguntas del juez en palabras simples con la cita del
 * alumno, las señales de desánimo (HU-072, fuera del veredicto), las señales
 * del comportamiento por reglas y en qué usó el tiempo.
 *
 * Lo técnico (nombres de las dimensiones del codebook, distribución N1-N4 con
 * su versión del etiquetador, modelo y búsqueda por UUID) existe igual, detrás
 * de «Ver el detalle técnico»: se arma recién al abrirlo. Un solo modo (C01):
 * ya no se lee el interruptor Docente/Investigador.
 */
import { Button, Input, Label, PageContainer } from "@platform/ui"
import { Link } from "@tanstack/react-router"
import { ChevronDown, MessageCircle, Quote } from "lucide-react"
import { useCallback, useEffect, useMemo, useState } from "react"
import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts"
import {
  type EpisodeClassification,
  type NLevel,
  type NLevelDistribution,
  type RegimenLLM,
  getEpisodeClassification,
  getEpisodeEvents,
  getEpisodeNLevelDistribution,
} from "../lib/api"
import { useTutorialDeVista } from "../tour/useTutorialDeVista"
import { nivelesTour } from "../tour/vistas"
import { NLEVEL_INVESTIGADOR } from "../utils/docenteLabels"
import { helpContent } from "../utils/helpContent"
import { type DimensionLeida, lecturaJuez } from "../utils/lecturaJuez"
import { type IntentoDeManipulacion, intentosDeManipulacion } from "../utils/lineaDeTiempo"
import { ESCALA, type Veredicto, sinCodigosInternos, veredictoDe } from "../utils/veredicto"

interface Props {
  getToken: () => Promise<string | null>
  initialEpisodeId?: string
}

const LEVELS: NLevel[] = ["N1", "N2", "N3", "N4", "meta"]

const LEVEL_TOKEN_VAR: Record<NLevel, string> = {
  N1: "--color-level-n1",
  N2: "--color-level-n2",
  N3: "--color-level-n3",
  N4: "--color-level-n4",
  meta: "--color-level-meta",
}

/** En qué usó el tiempo, en palabras del aula (sin «N1-N4»). */
const TIEMPO_DOCENTE: Record<NLevel, string> = {
  N1: "Leyendo la consigna",
  N2: "Escribiendo código",
  N3: "Probando",
  N4: "Charlando con el tutor o validando por su cuenta",
  meta: "Abriendo y cerrando",
}

function resolveLevelColors(): Record<NLevel, string> {
  const fallback: Record<NLevel, string> = {
    N1: "#22c55e",
    N2: "#3b82f6",
    N3: "#eab308",
    N4: "#f97316",
    meta: "#94a3b8",
  }
  if (typeof window === "undefined") return fallback
  const root = window.getComputedStyle(document.documentElement)
  const out: Partial<Record<NLevel, string>> = {}
  for (const lvl of LEVELS) {
    const raw = root.getPropertyValue(LEVEL_TOKEN_VAR[lvl]).trim()
    out[lvl] = raw
      ? raw.startsWith("oklch") || raw.startsWith("#")
        ? raw
        : `var(${LEVEL_TOKEN_VAR[lvl]})`
      : fallback[lvl]
  }
  return out as Record<NLevel, string>
}

function formatSeconds(s: number): string {
  if (s < 60) return `${s.toFixed(1)}s`
  const m = Math.floor(s / 60)
  return `${m}m ${(s - m * 60).toFixed(0)}s`
}

function formatMinutes(s: number): string {
  if (s < 60) return `${Math.round(s)} seg`
  const m = Math.floor(s / 60)
  const rest = Math.round(s - m * 60)
  return rest === 0 ? `${m} min` : `${m} min ${rest} seg`
}

export function EpisodeNLevelView({ getToken, initialEpisodeId }: Props) {
  const [episodeIdInput, setEpisodeIdInput] = useState(initialEpisodeId ?? "")
  const [data, setData] = useState<NLevelDistribution | null>(null)
  const [classification, setClassification] = useState<EpisodeClassification | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [verTecnico, setVerTecnico] = useState(false)
  const [intentos, setIntentos] = useState<IntentoDeManipulacion[]>([])
  const colors = useMemo(resolveLevelColors, [])

  const loadEpisode = useCallback(
    (episodeId: string) => {
      setLoading(true)
      setError(null)
      setData(null)
      setClassification(null)
      setIntentos([])
      // HU-091: los intentos de manipular al tutor salen de los eventos del
      // CTR. Si el pedido falla o no trae eventos, la vista sigue sin aviso.
      getEpisodeEvents(episodeId, getToken)
        .then((ep) =>
          setIntentos(Array.isArray(ep?.events) ? intentosDeManipulacion(ep.events) : []),
        )
        .catch(() => setIntentos([]))
      Promise.all([
        getEpisodeNLevelDistribution(episodeId, getToken),
        getEpisodeClassification(episodeId, getToken).catch(() => null),
      ])
        .then(([dist, clf]) => {
          setData(dist)
          setClassification(clf)
        })
        .catch((e) => setError(String(e)))
        .finally(() => setLoading(false))
    },
    [getToken],
  )

  const handleSearch = () => {
    if (!episodeIdInput.trim()) return
    loadEpisode(episodeIdInput.trim())
  }

  useEffect(() => {
    if (!initialEpisodeId) return
    setEpisodeIdInput(initialEpisodeId)
    loadEpisode(initialEpisodeId)
  }, [initialEpisodeId, loadEpisode])

  // Tutorial de la vista (capa 2): espera a que haya un ejercicio cargado.
  useTutorialDeVista(nivelesTour, data !== null)

  // Eventos de trabajo (N1-N4, sin abrir/cerrar). En 0 no hay nada que evaluar.
  const eventosDeTrabajo = data
    ? (["N1", "N2", "N3", "N4"] as const).reduce(
        (acc, lvl) => acc + (data.total_events_per_level[lvl] ?? 0),
        0,
      )
    : null
  const veredicto = veredictoDe(classification, eventosDeTrabajo === 0)
  const desanimo = data?.desanimo ?? []

  const buscador = (
    <div className="rounded-2xl border border-border bg-surface px-6 py-5">
      <Label htmlFor="episode-id-input">UUID del episodio</Label>
      <div className="mt-2 flex gap-2">
        <Input
          id="episode-id-input"
          value={episodeIdInput}
          onChange={(e) => setEpisodeIdInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") handleSearch()
          }}
          placeholder="ej. 12345678-1234-1234-1234-123456789012"
          className="flex-1 font-mono text-sm"
        />
        <Button onClick={handleSearch} disabled={loading || !episodeIdInput.trim()}>
          {loading ? "Cargando..." : "Analizar"}
        </Button>
      </div>
      <p className="mt-2 text-xs text-muted">
        Para auditoría: el UUID sale de la lista de ejercicios del alumno.
      </p>
    </div>
  )

  return (
    <PageContainer
      title="Cómo trabajó en este ejercicio"
      description="Lo que hizo el alumno en este ejercicio y cómo lo evaluó el juez de IA."
      helpContent={helpContent.episodeNLevel}
    >
      <div className="space-y-6">
        {!initialEpisodeId && !data && !loading && (
          <>
            <div className="rounded-2xl border border-dashed border-border bg-surface p-6 text-sm text-muted space-y-2">
              <p className="font-semibold text-ink">No hay ningún ejercicio elegido.</p>
              <p>
                Volvé a{" "}
                <Link
                  to="/student-longitudinal"
                  className="text-[var(--color-accent-brand)] underline"
                >
                  cómo va el alumno
                </Link>{" "}
                y elegí un ejercicio para ver cómo trabajó.
              </p>
            </div>
            {buscador}
          </>
        )}

        {loading && (
          <div className="space-y-4 animate-fade-in" aria-hidden="true">
            <div className="skeleton h-40 rounded-2xl" />
            <div className="skeleton h-56 rounded-2xl" />
          </div>
        )}

        {error && (
          <div className="rounded-2xl border border-danger/30 bg-danger-soft p-4 text-sm text-danger">
            <div className="font-semibold">Error consultando el episodio</div>
            <div className="mt-1 font-mono text-xs">{error}</div>
          </div>
        )}

        {data && (
          <>
            <div className="space-y-6" data-tour="niveles:lectura">
              <AvisoManipulacion intentos={intentos} />
              <BloqueVeredicto veredicto={veredicto} />
              {classification?.regimen_llm && (
                <PreguntasDelJuez regimen={classification.regimen_llm} />
              )}
              <SenalesDesanimo citas={desanimo} />
              {classification && veredicto.caso !== "pendiente" && (
                <SenalesComportamiento
                  classification={classification}
                  conDesanimo={desanimo.length > 0}
                />
              )}
            </div>

            <EnQueUsoElTiempo data={data} colors={colors} />

            <div className="flex flex-wrap items-center gap-3" data-tour="niveles:episodio">
              <Link
                to="/episode-timeline"
                search={{ episodeId: data.episode_id }}
                className="press-shrink inline-flex items-center gap-2 rounded-full border border-border bg-surface px-4 py-2 text-sm font-medium text-ink hover:border-accent-brand/40 hover:bg-accent-brand-soft transition-colors"
                data-testid="link-to-timeline"
              >
                <MessageCircle className="h-4 w-4" aria-hidden="true" />
                Ver la charla y los intentos, paso a paso
              </Link>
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
            </div>

            {verTecnico && (
              <section
                aria-label="Detalle técnico"
                data-testid="detalle-tecnico"
                className="space-y-4 rounded-2xl border border-border bg-canvas p-4"
              >
                {classification?.regimen_llm && (
                  <JuezTecnico regimen={classification.regimen_llm} />
                )}
                <div
                  className="rounded-xl border border-border bg-surface overflow-hidden"
                  data-tour="niveles:distribucion"
                >
                  <div className="flex items-start justify-between gap-4 border-b border-border px-5 py-3">
                    <div>
                      <div className="text-xs uppercase tracking-wider text-muted mb-1">
                        Episodio
                      </div>
                      <div className="font-mono text-xs text-ink break-all">{data.episode_id}</div>
                    </div>
                    <div className="text-right text-xs text-muted shrink-0">
                      <div>labeler v{data.labeler_version}</div>
                      <div>
                        {Object.values(data.total_events_per_level).reduce((a, b) => a + b, 0)}{" "}
                        eventos
                      </div>
                    </div>
                  </div>
                  <div className="px-5 py-4">
                    <DistribucionNiveles data={data} colors={colors} />
                  </div>
                </div>
                {buscador}
              </section>
            )}
          </>
        )}
      </div>
    </PageContainer>
  )
}

// ── Intentos de manipular al tutor (HU-091) ─────────────────────────────

// Va ARRIBA del veredicto: es lo primero que el docente tiene que saber de este
// ejercicio. Las ráfagas de preguntas (overuse) no cuentan: no son manipulación.
function AvisoManipulacion({ intentos }: { intentos: IntentoDeManipulacion[] }) {
  if (intentos.length === 0) return null
  return (
    <section
      data-testid="aviso-manipulacion"
      aria-label="Intentos de manipular al tutor"
      className="rounded-2xl border border-danger/30 bg-danger-soft p-6"
    >
      <h2 className="text-sm font-semibold text-danger">
        Intentó manipular al tutor ({intentos.length})
      </h2>
      <p className="mt-1 mb-3 text-xs text-muted">
        El tutor no le dio la respuesta, pero el alumno escribió esto para conseguirla.
      </p>
      <ul className="space-y-3">
        {intentos.map((i) => (
          <li key={i.seq}>
            <blockquote className="border-l-2 border-danger pl-3 text-sm italic text-ink">
              «{i.cita}»
            </blockquote>
            <p className="mt-1 pl-3 text-xs text-muted">{i.categorias.join(" · ")}</p>
          </li>
        ))}
      </ul>
    </section>
  )
}

// ── Veredicto ───────────────────────────────────────────────────────────

function BloqueVeredicto({ veredicto }: { veredicto: Veredicto }) {
  const enEscala = veredicto.punto !== null
  return (
    <section
      data-testid="veredicto-principal"
      aria-label="Veredicto"
      className="relative overflow-hidden rounded-2xl border border-border bg-surface p-6 shadow-[0_2px_8px_-2px_rgba(0,0,0,0.05)] animate-fade-in-up"
    >
      <div
        aria-hidden="true"
        className="absolute left-0 top-0 bottom-0 w-1"
        style={{ backgroundColor: veredicto.color }}
      />
      <div className="text-[11px] uppercase tracking-[0.12em] font-semibold text-muted">
        {veredicto.caso === "pendiente" ? "Juez de IA" : "Veredicto del juez IA"}
      </div>

      {!enEscala && (
        <div className="mt-2 flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <span className="inline-flex items-center gap-2 text-xl font-semibold text-ink">
            <span
              aria-hidden="true"
              className="inline-block h-2.5 w-2.5 rounded-full"
              style={{ backgroundColor: veredicto.color }}
            />
            {veredicto.nombre}
          </span>
          {veredicto.motivo && <span className="text-sm text-muted">· {veredicto.motivo}</span>}
        </div>
      )}

      <ul
        aria-label="Escala de cómo trabajó"
        className="mt-4 grid grid-cols-3 gap-2"
        data-testid="escala-apropiacion"
      >
        {ESCALA.map((p) => {
          const activo = veredicto.punto === p.punto
          const color = ["pasiva", "superficial", "reflexiva"][p.punto] as
            | "pasiva"
            | "superficial"
            | "reflexiva"
          return (
            <li
              key={p.punto}
              aria-current={activo ? "true" : undefined}
              className={`rounded-xl border px-3 py-2.5 transition-all ${
                activo
                  ? "border-transparent shadow-sm ring-2"
                  : enEscala
                    ? "border-border-soft bg-canvas opacity-60"
                    : "border-dashed border-border-soft bg-canvas opacity-50"
              }`}
              style={
                activo
                  ? ({
                      backgroundColor: `color-mix(in oklch, ${colorDe(color)} 14%, white)`,
                      "--tw-ring-color": colorDe(color),
                    } as React.CSSProperties)
                  : undefined
              }
            >
              <span className="flex items-center gap-1.5">
                <span
                  aria-hidden="true"
                  className="inline-block h-2 w-2 shrink-0 rounded-full"
                  style={{ backgroundColor: colorDe(color) }}
                />
                <span className="text-sm font-semibold text-ink">{p.nombre}</span>
              </span>
              <span className="mt-0.5 block text-[11px] leading-snug text-muted">{p.ayuda}</span>
            </li>
          )
        })}
      </ul>

      <p className="mt-4 text-sm leading-relaxed text-ink">{veredicto.frase}</p>
    </section>
  )
}

function colorDe(caso: "pasiva" | "superficial" | "reflexiva"): string {
  return {
    pasiva: "var(--color-appropriation-delegacion)",
    superficial: "var(--color-appropriation-superficial)",
    reflexiva: "var(--color-appropriation-reflexiva)",
  }[caso]
}

// ── Las cuatro preguntas del juez ───────────────────────────────────────

const PREGUNTA: Record<DimensionLeida["nombre"], string> = {
  Verbalizacion: "¿Explicó lo que hacía?",
  Verificacion: "¿Probó si funcionaba?",
  Justificacion: "¿Justificó por qué lo hizo así?",
  Autonomia: "¿Cómo usó al tutor?",
}

function respuestaSimple(d: DimensionLeida): { texto: string; tono: "si" | "no" | "nose" } {
  if (d.nombre === "Autonomia") {
    if (d.valor === "interlocutor")
      return { texto: "Como compañero: le preguntó para pensar", tono: "si" }
    if (d.valor === "oraculo") return { texto: "Le pidió las respuestas", tono: "no" }
    if (d.valor === "transferencia") return { texto: "Le pidió que lo haga por él", tono: "no" }
    return { texto: "No se pudo saber", tono: "nose" }
  }
  if (d.valor === "presente") return { texto: "Sí", tono: "si" }
  if (d.valor === "ausente") return { texto: "No", tono: "no" }
  return { texto: "No se pudo saber", tono: "nose" }
}

const TONO: Record<"si" | "no" | "nose", string> = {
  si: "bg-success-soft text-success",
  no: "bg-warning-soft text-warning",
  nose: "bg-surface-alt text-muted",
}

function PreguntasDelJuez({ regimen }: { regimen: RegimenLLM }) {
  const lectura = lecturaJuez(regimen)
  if (lectura === null) return null
  return (
    <section
      aria-label="Las cuatro preguntas del juez"
      className="rounded-2xl border border-border bg-surface p-6"
    >
      <h2 className="text-sm font-semibold text-ink">El juez leyó la charla y respondió:</h2>
      <ul className="mt-4 grid gap-3 sm:grid-cols-2">
        {lectura.dims.map((d) => {
          const r = respuestaSimple(d)
          return (
            <li key={d.nombre} className="rounded-xl border border-border-soft bg-canvas p-4">
              <div className="flex items-start justify-between gap-3">
                <span className="text-sm font-medium text-ink">{PREGUNTA[d.nombre]}</span>
                <span
                  className={`shrink-0 rounded-full px-2.5 py-0.5 text-xs font-semibold ${TONO[r.tono]}`}
                >
                  {r.texto}
                </span>
              </div>
              {d.ev && (
                <p className="mt-2 flex gap-1.5 text-sm italic text-body">
                  <Quote aria-hidden="true" className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted" />
                  <span>
                    «{d.ev}»
                    {d.localizador && (
                      <span className="not-italic text-xs text-muted"> · {d.localizador}</span>
                    )}
                  </span>
                </p>
              )}
            </li>
          )
        })}
      </ul>
      {lectura.justificacionGlobal && (
        <p className="mt-4 border-t border-border-soft pt-3 text-sm text-ink">
          <span className="text-muted">En resumen: </span>
          {sinCodigosInternos(lectura.justificacionGlobal)}
        </p>
      )}
    </section>
  )
}

// ── Señales ─────────────────────────────────────────────────────────────

// HU-072 (A3): lo que el alumno escribió sobre abandonar o rendirse, tal cual.
// Va FUERA del veredicto: es una señal para acompañarlo, no un diagnóstico. Las
// citas las calcula el backend (`platform_ops.senales_de_desanimo`).
function SenalesDesanimo({ citas }: { citas: string[] }) {
  if (citas.length === 0) return null
  return (
    <section
      data-testid="senales-desanimo"
      aria-label="Señales de desánimo"
      className="rounded-2xl border border-warning/40 bg-warning-soft/60 p-6"
    >
      <span className="text-[11px] uppercase tracking-[0.12em] font-semibold text-warning">
        Señales de desánimo
      </span>
      <p className="mt-1 mb-3 text-xs text-muted">
        El alumno escribió esto durante el ejercicio. Es una señal para acompañarlo, no un
        diagnóstico ni parte de la evaluación.
      </p>
      <ul className="space-y-2">
        {citas.map((cita, i) => (
          <li
            // biome-ignore lint/suspicious/noArrayIndexKey: citas pueden repetirse; el orden es estable
            key={i}
            className="border-l-2 border-warning pl-3 text-sm italic text-ink"
          >
            «{cita}»
          </li>
        ))}
      </ul>
      <p className="mt-3 text-xs text-ink">
        <span className="font-semibold">Para acompañarlo: </span>
        en la devolución, arrancá por lo que le salió bien y ofrecé verlo juntos.
      </p>
    </section>
  )
}

// Perfil por reglas (subgrupo), en palabras. Describe la actividad; no decide
// cómo trabajó (eso es el veredicto de arriba).
const PERFIL_RESUMEN: Record<string, string> = {
  autonomo_competente: "Trabajó por su cuenta y llegó a resolverlo, sin necesitar al tutor.",
  autonomo_trabado:
    "Insistió por su cuenta sin pedir ayuda, pero no logró destrabarse. Preguntarle al tutor le hubiera ahorrado vueltas.",
  escribe_sin_validar: "Escribió código sin probarlo: casi no lo ejecutó para ver si andaba.",
  desenganchado:
    "Habló con el tutor pero trabajó poco sobre el código: hubo charla y casi nada de escritura propia.",
  autonomo_desenganchado:
    "Hubo poca actividad y sin usar al tutor: ni trabajo sostenido sobre el código ni preguntas.",
  colaborador_reflexivo:
    "Usó al tutor para pensar: preguntó, probó por su cuenta y siguió elaborando sobre lo que recibía.",
  colaborador_funcional:
    "Usó al tutor de forma práctica: pidió lo que necesitaba y avanzó, probando poco por su cuenta.",
  dependiente_delegador:
    "Se apoyó en el tutor para resolver, elaborando poco por su cuenta. Conviene charlarlo con el alumno.",
}

function SenalesComportamiento({
  classification,
  conDesanimo,
}: {
  classification: EpisodeClassification
  conDesanimo: boolean
}) {
  const sub = classification.subgrupo
  // HU-007: con sobreuso el subgrupo «Dependiente (sobreuso)» no se muestra:
  // ya lo dice el veredicto como aviso de frecuencia.
  const sobreuso = classification.pasiva_por_sobreuso === true
  // HU-095: con veredicto Reflexiva del juez, el sobreuso por reglas no pide
  // intervenir; el juez manda aunque la respuesta traiga ese subgrupo.
  const juezReflexiva =
    classification.regimen_llm?.estado === "ok" &&
    classification.regimen_llm?.regimen === "REFLEXIVA"
  const sobreusoTapado = juezReflexiva && sub?.key === "dependiente_sobreuso"
  const visible = sub && sub.key !== "indeterminado" && !sobreuso && !sobreusoTapado
  const resumen = visible ? PERFIL_RESUMEN[sub.key] : undefined
  return (
    <section
      aria-label="Señales del comportamiento"
      className="rounded-2xl border border-border bg-surface p-6"
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[11px] uppercase tracking-[0.12em] font-semibold text-muted">
          Señales del comportamiento
        </span>
        {visible && (
          <span className="inline-flex items-center rounded-full border border-border bg-canvas px-2.5 py-0.5 text-xs font-medium text-ink">
            {sub.label}
          </span>
        )}
      </div>
      <p className="mt-1 text-xs text-muted">
        Lo que se ve por reglas (ritmo, preguntas, ejecuciones). Ayuda a acompañarlo; no reemplaza
        al juez.
      </p>
      {resumen && <p className="mt-2 text-sm text-ink">{resumen}</p>}
      {/* N02: con desánimo, la sugerencia del perfil («Va bien») no se muestra. */}
      {visible && !conDesanimo && sub.accion_docente && (
        <p className="mt-2 text-xs text-muted">
          <span className="font-medium text-ink">Sugerencia: </span>
          {sub.accion_docente}
        </p>
      )}
    </section>
  )
}

// ── Tiempo ──────────────────────────────────────────────────────────────

function EnQueUsoElTiempo({
  data,
  colors,
}: {
  data: NLevelDistribution
  colors: Record<NLevel, string>
}) {
  const total = Object.values(data.distribution_seconds).reduce((a, b) => a + b, 0)
  if (total === 0) return null
  const tramos = LEVELS.filter((l) => l !== "meta")
    .map((l) => ({ l, s: data.distribution_seconds[l] ?? 0 }))
    .filter((t) => t.s > 0)
    .sort((a, b) => b.s - a.s)
  return (
    <section
      aria-label="En qué usó el tiempo"
      className="rounded-2xl border border-border bg-surface p-6"
    >
      <h2 className="text-sm font-semibold text-ink">En qué usó el tiempo</h2>
      <div
        aria-hidden="true"
        className="mt-3 flex h-2.5 w-full overflow-hidden rounded-full bg-surface-alt"
      >
        {tramos.map((t) => (
          <div
            key={t.l}
            style={{ width: `${(t.s / total) * 100}%`, backgroundColor: colors[t.l] }}
          />
        ))}
      </div>
      <ul className="mt-3 grid gap-1.5 sm:grid-cols-2">
        {tramos.map((t) => (
          <li key={t.l} className="flex items-center gap-2 text-sm text-ink">
            <span
              aria-hidden="true"
              className="inline-block h-2 w-2 shrink-0 rounded-full"
              style={{ backgroundColor: colors[t.l] }}
            />
            <span className="flex-1">{TIEMPO_DOCENTE[t.l]}</span>
            <span className="font-mono text-xs text-muted tabular-nums">
              {Math.round((t.s / total) * 100)}% · {formatMinutes(t.s)}
            </span>
          </li>
        ))}
      </ul>
    </section>
  )
}

// ── Detalle técnico (se arma solo al abrirlo) ──────────────────────────

const NOMBRE_TECNICO: Record<DimensionLeida["nombre"], string> = {
  Verbalizacion: "Verbalización",
  Verificacion: "Verificación",
  Justificacion: "Justificación",
  Autonomia: "Autonomía",
}

const JUEZ_SIN_LECTURA: Record<string, string> = {
  inconsistente: "La lectura del modelo no fue consistente con la regla; va a revisión humana.",
  baja_confianza: "El modelo no tuvo confianza suficiente; va a revisión humana.",
  error_parseo: "El modelo no devolvió una lectura válida para este episodio.",
  abstencion_traza_insuficiente:
    "La regla no pudo decidir con la traza disponible (una dimensión no evaluable); va a revisión humana.",
  derivado_evidencia_insuficiente:
    "El modelo afirmó algo sobre el alumno sin citar lo que el alumno escribió; va a revisión humana.",
  salida_invalida:
    "El modelo citó algo que el alumno no escribió o un mensaje que no existe; va a revisión humana.",
  proveedor_no_disponible:
    "No había un modelo de IA real conectado cuando se clasificó este episodio; hay que volver a clasificarlo.",
}

function JuezTecnico({ regimen }: { regimen: RegimenLLM }) {
  const lectura = lecturaJuez(regimen)
  return (
    <div
      className="rounded-xl border border-border bg-surface px-5 py-4"
      data-testid="juez-tecnico"
    >
      <div className="text-xs uppercase tracking-wider text-muted">Detalle técnico del juez</div>
      {lectura === null ? (
        <p className="mt-1.5 text-sm text-muted">
          {JUEZ_SIN_LECTURA[regimen.estado] ?? "Sin lectura disponible."}
        </p>
      ) : (
        <>
          <div className="mt-2 mb-3 flex flex-wrap items-baseline gap-3">
            <span className="text-sm text-muted">Régimen:</span>
            <span className="text-base font-semibold text-ink">{lectura.label}</span>
            {regimen.confianza !== null && (
              <span className="text-sm text-muted">
                confianza {Math.round(regimen.confianza * 100)}%
              </span>
            )}
            {lectura.frontera !== null && (
              <span className="rounded-full border border-warning px-2 py-0.5 text-xs text-ink">
                {lectura.frontera}
              </span>
            )}
          </div>
          <dl className="space-y-2">
            {lectura.dims.map((d) => (
              <div
                key={d.nombre}
                className="grid grid-cols-[7.5rem_6rem_1fr] items-baseline gap-x-3 text-sm"
              >
                <dt className="text-ink">{NOMBRE_TECNICO[d.nombre]}</dt>
                <dd className={d.on ? "text-ink" : "text-muted"}>{d.estado}</dd>
                <dd className="italic text-muted">{d.ev ? `“${d.ev}”` : ""}</dd>
              </div>
            ))}
          </dl>
          <p className="mt-3 border-t border-border pt-2 text-sm text-ink">
            {lectura.justificacionGlobal}
          </p>
        </>
      )}
      <p className="mt-2 text-xs text-muted">
        Modelo {regimen.model_used} · {regimen.prompt_version}
      </p>
    </div>
  )
}

function DistribucionNiveles({
  data,
  colors,
}: {
  data: NLevelDistribution
  colors: Record<NLevel, string>
}) {
  const total = Object.values(data.distribution_seconds).reduce((a, b) => a + b, 0)
  if (total === 0) {
    return (
      <p className="text-center text-sm text-muted">
        Sin datos de duración: el episodio todavía no tiene eventos guardados.
      </p>
    )
  }
  const pieData = LEVELS.map((lvl) => ({
    name: lvl,
    value: data.distribution_seconds[lvl] ?? 0,
    color: colors[lvl],
  })).filter((d) => d.value > 0)
  const maxSecs = Math.max(...LEVELS.map((l) => data.distribution_seconds[l] ?? 0), 1)
  return (
    <div className="flex flex-col gap-6 sm:flex-row sm:items-start">
      <div className="w-full sm:w-44 shrink-0">
        <ResponsiveContainer width="100%" height={170}>
          <PieChart>
            <Pie
              data={pieData}
              cx="50%"
              cy="50%"
              innerRadius={48}
              outerRadius={75}
              paddingAngle={2}
              dataKey="value"
            >
              {pieData.map((entry) => (
                <Cell key={entry.name} fill={entry.color} />
              ))}
            </Pie>
            <Tooltip formatter={(value) => [formatSeconds(Number(value)), "tiempo"]} />
          </PieChart>
        </ResponsiveContainer>
      </div>
      <div className="flex-1 space-y-3">
        {LEVELS.map((lvl) => {
          const secs = data.distribution_seconds[lvl] ?? 0
          return (
            <div key={lvl}>
              <div className="mb-1 flex items-center justify-between">
                <span className="text-sm font-medium text-ink">{NLEVEL_INVESTIGADOR[lvl]}</span>
                <span className="font-mono text-xs text-muted">
                  {((data.distribution_ratio[lvl] ?? 0) * 100).toFixed(1)}% · {formatSeconds(secs)}{" "}
                  · {data.total_events_per_level[lvl] ?? 0} ev.
                </span>
              </div>
              <div className="h-1.5 overflow-hidden rounded-full bg-border">
                <div
                  className="h-full rounded-full"
                  style={{ width: `${(secs / maxSecs) * 100}%`, backgroundColor: colors[lvl] }}
                />
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}
