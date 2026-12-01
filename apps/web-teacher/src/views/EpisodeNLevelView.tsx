import { Button, Input, Label, PageContainer } from "@platform/ui"
import { Link } from "@tanstack/react-router"
import { useCallback, useEffect, useMemo, useState } from "react"
import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip } from "recharts"
import { useViewMode } from "../hooks/useViewMode"
import {
  type AppropriationLabel,
  type EpisodeClassification,
  type NLevel,
  type NLevelDistribution,
  type RegimenLLM,
  getEpisodeClassification,
  getEpisodeNLevelDistribution,
} from "../lib/api"
import { useTutorialDeVista } from "../tour/useTutorialDeVista"
import { nivelesTour } from "../tour/vistas"
import {
  NLEVEL_DOCENTE,
  NLEVEL_INVESTIGADOR,
  SUBGRUPO_DOCENTE,
  SUBGRUPO_SOBREUSO,
  USO_INTENSIVO_LABEL,
  explicarEstadoDocente,
} from "../utils/docenteLabels"
import { helpContent } from "../utils/helpContent"
import { lecturaJuez } from "../utils/lecturaJuez"

interface Props {
  getToken: () => Promise<string | null>
  initialEpisodeId?: string
}

const LEVEL_TOKEN_VAR: Record<NLevel, string> = {
  N1: "--color-level-n1",
  N2: "--color-level-n2",
  N3: "--color-level-n3",
  N4: "--color-level-n4",
  meta: "--color-level-meta",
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
  for (const lvl of Object.keys(LEVEL_TOKEN_VAR) as NLevel[]) {
    const raw = root.getPropertyValue(LEVEL_TOKEN_VAR[lvl]).trim()
    if (raw) {
      out[lvl] =
        raw.startsWith("oklch") || raw.startsWith("#") ? raw : `var(${LEVEL_TOKEN_VAR[lvl]})`
    } else {
      out[lvl] = fallback[lvl]
    }
  }
  return out as Record<NLevel, string>
}

function formatSeconds(s: number): string {
  if (s < 60) return `${s.toFixed(1)}s`
  const m = Math.floor(s / 60)
  const rest = s - m * 60
  return `${m}m ${rest.toFixed(0)}s`
}

function formatMinutes(s: number): string {
  if (s < 60) return `${Math.round(s)} seg`
  const m = Math.floor(s / 60)
  const rest = Math.round(s - m * 60)
  if (rest === 0) return `${m} min`
  return `${m} min ${rest} seg`
}

function dominantLevel(
  dist: Record<NLevel, number>,
  labels: Record<string, string>,
): { level: NLevel; ratio: number; label: string } | null {
  const total = Object.values(dist).reduce((a, b) => a + b, 0)
  if (total === 0) return null
  const levels: NLevel[] = ["N1", "N2", "N3", "N4", "meta"]
  let max: NLevel = "N1"
  for (const l of levels) {
    if ((dist[l] ?? 0) > (dist[max] ?? 0)) max = l
  }
  return { level: max, ratio: (dist[max] ?? 0) / total, label: labels[max] ?? max }
}

function NLevelDistributionChart({
  data,
  colors,
  isDocente,
}: {
  data: NLevelDistribution
  colors: Record<NLevel, string>
  isDocente: boolean
}) {
  const total = Object.values(data.distribution_seconds).reduce((a, b) => a + b, 0)
  const levels: NLevel[] = ["N1", "N2", "N3", "N4", "meta"]
  const levelLabels = isDocente ? NLEVEL_DOCENTE : NLEVEL_INVESTIGADOR

  if (total === 0) {
    return (
      <div className="rounded-xl border border-dashed border-border p-8 text-center text-muted text-sm">
        {isDocente
          ? "Todavia no hay datos de esta sesion."
          : "Sin datos de duracion. El episodio aun no tiene eventos persistidos o el modo dev del analytics-service no tiene CTR configurado."}
      </div>
    )
  }

  const pieData = levels
    .map((lvl) => ({
      name: lvl,
      value: data.distribution_seconds[lvl] ?? 0,
      color: colors[lvl],
    }))
    .filter((d) => d.value > 0)

  const maxSecs = Math.max(...levels.map((l) => data.distribution_seconds[l] ?? 0), 1)

  return (
    <div className="flex flex-col gap-6 sm:flex-row sm:items-start">
      <div className="w-full sm:w-52 shrink-0">
        <ResponsiveContainer width="100%" height={200}>
          <PieChart>
            <Pie
              data={pieData}
              cx="50%"
              cy="50%"
              innerRadius={55}
              outerRadius={85}
              paddingAngle={2}
              dataKey="value"
            >
              {pieData.map((entry) => (
                <Cell key={entry.name} fill={entry.color} />
              ))}
            </Pie>
            <Tooltip
              formatter={(value) => [
                isDocente ? formatMinutes(Number(value)) : formatSeconds(Number(value)),
                "tiempo",
              ]}
              contentStyle={{ fontSize: "12px", borderRadius: "8px", border: "1px solid #EAEAEA" }}
            />
          </PieChart>
        </ResponsiveContainer>
      </div>

      <div className="flex-1 space-y-3">
        {levels.map((lvl) => {
          const secs = data.distribution_seconds[lvl] ?? 0
          const count = data.total_events_per_level[lvl] ?? 0
          const ratio = data.distribution_ratio[lvl] ?? 0
          const barWidth = (secs / maxSecs) * 100
          return (
            <div key={lvl}>
              <div className="flex items-center justify-between mb-1">
                <div className="flex items-center gap-2">
                  <span
                    aria-hidden="true"
                    className="inline-block w-2.5 h-2.5 rounded-full shrink-0"
                    style={{ backgroundColor: colors[lvl] }}
                  />
                  <span className="text-sm font-medium text-ink">{levelLabels[lvl] ?? lvl}</span>
                </div>
                <span className="text-xs text-muted font-mono">
                  {(ratio * 100).toFixed(1)}%<span className="mx-1 text-border">·</span>
                  {isDocente ? formatMinutes(secs) : formatSeconds(secs)}
                  {!isDocente && (
                    <>
                      <span className="mx-1 text-border">·</span>
                      {count} ev.
                    </>
                  )}
                </span>
              </div>
              <div className="h-1.5 bg-border rounded-full overflow-hidden">
                <div
                  className="h-full rounded-full transition-all"
                  style={{ width: `${barWidth}%`, backgroundColor: colors[lvl] }}
                />
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}

export function EpisodeNLevelView({ getToken, initialEpisodeId }: Props) {
  const [episodeIdInput, setEpisodeIdInput] = useState(initialEpisodeId ?? "")
  const [data, setData] = useState<NLevelDistribution | null>(null)
  const [classification, setClassification] = useState<EpisodeClassification | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const colors = useMemo(resolveLevelColors, [])
  const [viewMode] = useViewMode()
  const isDocente = viewMode === "docente"

  const loadEpisode = useCallback(
    (episodeId: string) => {
      setLoading(true)
      setError(null)
      setData(null)
      setClassification(null)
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

  const dom = data
    ? dominantLevel(data.distribution_seconds, isDocente ? NLEVEL_DOCENTE : NLEVEL_INVESTIGADOR)
    : null

  // Tutorial de la vista (capa 2). Espera a que haya una sesion cargada: sin datos
  // esta pantalla es un formulario de busqueda y no hay nada que explicar todavia.
  useTutorialDeVista(nivelesTour, data !== null)

  return (
    <PageContainer
      title={isDocente ? "Que hizo el alumno en esta sesion" : "Distribucion N1-N4 por episodio"}
      description={
        isDocente
          ? "Mirá en que actividades paso mas tiempo el alumno durante el trabajo practico."
          : "Drill-down del tiempo invertido por el estudiante en cada nivel analitico de un episodio (componente C3.2 de la tesis, ADR-020)"
      }
      helpContent={helpContent.episodeNLevel}
    >
      <div className="space-y-6">
        {!initialEpisodeId && !data && !loading && (
          <div className="rounded-xl border border-dashed border-border bg-white p-6 text-sm text-muted space-y-2">
            <p className="font-semibold text-ink">
              {isDocente
                ? "No hay ninguna sesion seleccionada."
                : "Llegaste aca sin episodio seleccionado."}
            </p>
            <p>
              {isDocente ? (
                <>
                  Volve a la{" "}
                  <Link
                    to="/student-longitudinal"
                    className="text-[var(--color-accent-brand)] underline"
                  >
                    vista del alumno
                  </Link>{" "}
                  y elegi un trabajo para ver que hizo.
                </>
              ) : (
                <>
                  Volve a la lista del estudiante (
                  <Link
                    to="/student-longitudinal"
                    className="text-[var(--color-accent-brand)] underline"
                  >
                    evolucion del estudiante
                  </Link>
                  ) y elegi un episodio para ver su distribucion N1-N4.
                </>
              )}
            </p>
            {!isDocente && (
              <p className="text-xs text-muted pt-2 border-t border-border mt-3">
                Tambien podes pegar un UUID a mano (auditoria) en el formulario de abajo.
              </p>
            )}
          </div>
        )}

        {error && (
          <div className="rounded-xl border border-danger/30 bg-danger-soft p-4 text-sm text-danger">
            <div className="font-semibold">Error consultando el episodio</div>
            <div className="mt-1 font-mono text-xs">{error}</div>
          </div>
        )}

        {data && (
          <>
            {isDocente && (
              <div className="space-y-6" data-tour="niveles:lectura">
                {dom && <DocenteInterpretation dominant={dom} />}
                <DocenteAppropriationVerdict classification={classification} distribution={data} />
                <SenalesDesanimo citas={data.desanimo ?? []} />
              </div>
            )}
            {classification?.regimen_llm && <DocenteJuezLLM regimen={classification.regimen_llm} />}
            <div
              className="rounded-xl border border-border bg-white overflow-hidden"
              data-tour="niveles:distribucion"
            >
              <div className="flex items-start justify-between gap-4 border-b border-border px-6 py-4">
                <div data-tour="niveles:episodio">
                  <div className="text-xs uppercase tracking-wider text-muted mb-1">
                    {isDocente ? "Sesion" : "Episodio"}
                  </div>
                  <div className="font-mono text-sm text-ink break-all">
                    {isDocente ? data.episode_id.slice(0, 8) : data.episode_id}
                  </div>
                  <Link
                    to="/episode-timeline"
                    search={{ episodeId: data.episode_id }}
                    className="inline-block mt-2 text-xs text-[var(--color-accent-brand)] hover:underline"
                    data-testid="link-to-timeline"
                  >
                    Ver timeline detallado de eventos →
                  </Link>
                </div>
                {!isDocente && (
                  <div className="text-right text-xs text-muted shrink-0">
                    <div>labeler v{data.labeler_version}</div>
                    <div>
                      {Object.values(data.total_events_per_level).reduce((a, b) => a + b, 0)}{" "}
                      eventos
                    </div>
                  </div>
                )}
              </div>
              <div className="px-6 py-5">
                <NLevelDistributionChart data={data} colors={colors} isDocente={isDocente} />
              </div>
            </div>
          </>
        )}

        {!isDocente && (
          <details
            className="rounded-xl border border-border bg-white"
            open={!initialEpisodeId && !data}
          >
            <summary className="cursor-pointer px-6 py-3 text-sm font-medium text-ink hover:bg-canvas transition-colors">
              Buscar otro episodio por UUID
            </summary>
            <div className="px-6 pb-5 pt-2">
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
                El UUID se obtiene desde la lista de episodios del estudiante o del CTR.
              </p>
            </div>
          </details>
        )}
      </div>
    </PageContainer>
  )
}

const JUEZ_REVISION_MSG: Record<string, string> = {
  inconsistente:
    "La lectura del modelo no fue consistente con la regla; el episodio va a revision humana.",
  baja_confianza: "El modelo no tuvo confianza suficiente; el episodio va a revision humana.",
  error_parseo: "El modelo no devolvio una lectura valida para este episodio.",
  abstencion_traza_insuficiente:
    "La regla no pudo decidir con la traza disponible (una dimension no evaluable); el episodio va a revision humana.",
  // Estados de los jueces v2/v3 (`juez_v2.py::_verificar_evidencia` y el
  // chequeo del proveedor mock). Texto pensado para el docente, sin jerga.
  derivado_evidencia_insuficiente:
    "El modelo afirmo algo sobre el alumno sin citar lo que el alumno escribio. Sin esa evidencia no se toma su lectura; el episodio va a revision humana.",
  salida_invalida:
    "El modelo respondio, pero su lectura no se pudo comprobar: cito algo que el alumno no escribio o un mensaje que no existe en la traza. No se toma como veredicto; el episodio va a revision humana.",
  proveedor_no_disponible:
    "No habia un modelo de IA real conectado cuando se clasifico este episodio, asi que no hay veredicto. No es una lectura sobre el alumno: hay que volver a clasificarlo con el servicio activo.",
}

// Veredicto del juez LLM del eje fino. Es la clasificacion OFICIAL del episodio
// (ya no es modo sombra): gobierna la etiqueta de apropiacion. Cita la evidencia
// textual del alumno por cada una de las 4 dimensiones de la rubrica. Las
// formas del juez v1 y de los v2/v3 se unifican en `utils/lecturaJuez.ts`.
function DocenteJuezLLM({ regimen }: { regimen: RegimenLLM }) {
  const kicker = (
    <div className="text-xs uppercase tracking-wider text-muted">
      Veredicto del juez IA <span className="font-normal normal-case">· clasificacion oficial</span>
    </div>
  )

  const lectura = lecturaJuez(regimen)
  if (lectura === null) {
    return (
      <div className="rounded-xl border border-dashed border-border bg-canvas px-6 py-4">
        {kicker}
        <p className="text-sm text-muted mt-1.5">
          {JUEZ_REVISION_MSG[regimen.estado] ?? "Sin lectura disponible."}
        </p>
      </div>
    )
  }

  const conf = regimen.confianza !== null ? Math.round(regimen.confianza * 100) : null

  return (
    <div className="rounded-xl border border-border bg-canvas px-6 py-5">
      {kicker}
      <div className="flex items-baseline gap-3 mt-3 mb-4">
        <span className={`inline-block w-2 h-2 rounded-full ${lectura.dot}`} aria-hidden />
        <span className="text-lg font-semibold text-ink">{lectura.label}</span>
        {conf !== null && <span className="text-sm text-muted">confianza {conf}%</span>}
        {lectura.frontera !== null && (
          <span className="text-xs rounded-full border border-warning px-2 py-0.5 text-ink">
            {lectura.frontera}
          </span>
        )}
      </div>

      <dl className="space-y-2.5">
        {lectura.dims.map((d) => (
          <div
            key={d.nombre}
            className="grid grid-cols-[7.5rem_5.5rem_1fr] gap-x-3 items-baseline text-sm"
          >
            <dt className="text-ink">{d.nombre}</dt>
            <dd className={d.on ? "text-ink" : "text-muted"}>{d.estado}</dd>
            <dd className="text-muted italic">
              {d.ev ? `“${d.ev}”` : ""}
              {d.ev && d.localizador ? (
                <span className="not-italic text-xs"> · {d.localizador}</span>
              ) : null}
            </dd>
          </div>
        ))}
      </dl>

      <p className="text-sm text-ink mt-4 pt-3 border-t border-border">
        {lectura.justificacionGlobal}
      </p>
      <p className="text-xs text-muted mt-2">
        Esta es la clasificacion oficial del episodio. Modelo {regimen.model_used} ·{" "}
        {regimen.prompt_version}.
      </p>
    </div>
  )
}

function DocenteInterpretation({
  dominant,
}: {
  dominant: { level: NLevel; ratio: number; label: string }
}) {
  const pct = Math.round(dominant.ratio * 100)
  const insights: Record<NLevel, string> = {
    N1: "El alumno paso la mayor parte del tiempo leyendo el enunciado. Puede que le cueste entender la consigna o que sea un problema nuevo para el.",
    N2: "El alumno dedico bastante tiempo a planificar y escribir codigo (todavia sin ejecutarlo). Buena senal de estrategia antes de validar.",
    N3: "El alumno paso la mayor parte del tiempo ejecutando codigo y corriendo tests. Esta validando activamente su solucion.",
    // N4 tiene DOS entradas desde v1.2.0: el dialogo con la IA (ADR-020) y los
    // tests que pasan sin tutor reciente (apropiacion reflexiva, ADR-033/034).
    // El texto no puede afirmar "uso el tutor" sin mirar cual de las dos fue:
    // ya mostro "paso el tiempo usando el tutor IA" en un episodio donde el
    // dialogo duro 3 segundos y el resto era una corrida de tests (06/08).
    N4: "El alumno paso la mayor parte del tiempo dialogando con el tutor IA o validando su solucion por su cuenta (tests en verde sin consultar). Mira el timeline para distinguir cual de las dos: si predomina el dialogo, conviene revisar si esta entendiendo o solo copiando respuestas.",
    meta: "La mayor parte del tiempo fue de inicio y cierre de sesion. Puede que la sesion haya sido muy corta.",
  }

  return (
    <div className="rounded-xl border border-border bg-white px-6 py-4 text-sm text-ink">
      <strong>{pct}% del tiempo</strong> lo paso <strong>{dominant.label.toLowerCase()}</strong>.{" "}
      {insights[dominant.level]}
    </div>
  )
}

// B2b (6.4/6.5): `Partial` en vez de `Record` exhaustivo — `sin_clasificar`
// (el arbol corrio y no pudo decidir un eje, 5to valor real de
// `appropriation` desde 6.2) NO tiene entrada propia acá; usa el fallback
// `APPROPRIATION_DISPLAY_FALLBACK` en el punto de uso, siguiendo el patron
// de `docenteLabels.ts` (`dict[category] ?? category`). Antes este Record
// era exhaustivo sobre las 4 claves viejas SIN fallback: indexar con un
// valor no contemplado devolvia `undefined` y la linea siguiente
// (`display.container`) rompia con TypeError — la vista a la que linkea la
// cola de revision humana, asi que el docente que hacia click desde la cola
// se comia el crash.
const APPROPRIATION_DISPLAY: Partial<
  Record<AppropriationLabel, { label: string; chip: string; container: string; headline: string }>
> = {
  delegacion_pasiva: {
    label: "Delegacion pasiva",
    chip: "bg-danger text-white",
    container: "border-danger/30 bg-danger-soft",
    headline:
      "El alumno tendio a pedir y copiar del tutor sin reflexionar. Conviene revisarlo con el.",
  },
  apropiacion_superficial: {
    label: "Apropiacion superficial",
    chip: "bg-warning text-warning-soft",
    container: "border-warning/30 bg-warning-soft",
    headline:
      "El alumno intento, pero el trabajo no termino de sostenerse en las tres dimensiones. Esta en zona media.",
  },
  apropiacion_reflexiva: {
    label: "Apropiacion reflexiva",
    chip: "bg-success text-white",
    container: "border-success/30 bg-success-soft",
    headline: "Trabajo sostenido y coherente: ritmo, verbalizaciones e iteraciones se acompanaron.",
  },
  // Eje ORTOGONAL (gris): trabajo autonomo sin tutor. No esta en el continuo
  // superficial↔reflexiva — no se interpreta como "mejor" ni "peor".
  autonomo: {
    label: "Autonomo (sin tutor)",
    chip: "bg-neutral text-white",
    container: "border-border-strong/40 bg-surface-alt",
    headline:
      "El alumno trabajo por su cuenta, sin apoyarse en el tutor. Es un perfil propio, no un punto de la escala de apropiacion.",
  },
}

// sobreuso-no-es-delegacion (P1 del plan CIbSE 2027): la pasiva que vino SOLO
// de la regla de sobreuso se muestra como alerta de frecuencia, no como
// delegacion. Warning, no danger: no es un regimen de apropiacion.
const USO_INTENSIVO_DISPLAY = {
  label: USO_INTENSIVO_LABEL,
  chip: "bg-warning text-white",
  container: "border-warning/30 bg-warning-soft",
  headline:
    "El alumno consulto al tutor muchas veces en poco tiempo. Es una alerta de frecuencia: no dice si penso o delego. Para saberlo, conviene leer la conversacion.",
}

// B2b (6.4/6.5): fallback para `sin_clasificar` (y cualquier valor futuro sin
// entrada propia). "Sin clasificar" no es un estado de error: es informacion
// sobre el episodio — mismo tratamiento visual neutro que "autonomo" (gris),
// sin inventar un color nuevo.
const APPROPRIATION_DISPLAY_FALLBACK = {
  label: "Sin clasificar",
  chip: "bg-neutral text-white",
  container: "border-border-strong/40 bg-surface-alt",
  headline:
    "El arbol no pudo decidir un eje para este episodio. No es un error del alumno ni del sistema.",
}

// HU-072 (A3): lo que el alumno escribio sobre abandonar o rendirse, tal cual.
// Va FUERA del veredicto: es una senal para acompanarlo, no un diagnostico ni
// cambia la apropiacion. Las citas las calcula el backend
// (`platform_ops.senales_de_desanimo`); la UI no recalcula la regla.
function SenalesDesanimo({ citas }: { citas: string[] }) {
  if (citas.length === 0) return null
  return (
    <section
      data-testid="senales-desanimo"
      aria-label="Señales de desánimo"
      className="rounded-xl border border-border bg-white px-6 py-4"
    >
      <span className="text-xs uppercase tracking-wider text-muted">Señales de desánimo</span>
      <p className="mt-1 mb-3 text-xs text-muted">
        El alumno escribió esto durante la sesión. Es una señal para acompañarlo, no un diagnóstico
        ni parte del veredicto.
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
    </section>
  )
}

function DocenteAppropriationVerdict({
  classification,
  distribution,
}: {
  classification: EpisodeClassification | null
  distribution: NLevelDistribution | null
}) {
  if (classification === null) {
    return (
      <div className="rounded-xl border border-dashed border-border bg-white px-6 py-4 text-sm text-muted">
        Este episodio todavia no fue clasificado. Una vez cerrado, aparece aca el veredicto de
        apropiacion.
      </div>
    )
  }

  // Eventos cognitivos = niveles N1-N4 (excluye `meta` = abrir/cerrar).
  // Si es 0, el episodio esta vacio y no es evaluable.
  const eventosCognitivos = distribution
    ? (["N1", "N2", "N3", "N4"] as const).reduce(
        (acc, lvl) => acc + (distribution.total_events_per_level[lvl] ?? 0),
        0,
      )
    : null

  // Fix 2026-06-10 #6: el texto del estado sale del subgrupo real del
  // episodio (Autonomo competente ≠ texto generico de "apropiacion
  // reflexiva"). Colores/severidad siguen mapeando al eje canonico.
  const subgrupoKey = classification.subgrupo?.key ?? null
  const explicacion = explicarEstadoDocente(classification, eventosCognitivos, subgrupoKey)
  // HU-007: el booleano lo calcula el backend; la UI no recalcula la regla.
  const sobreuso = classification.pasiva_por_sobreuso === true
  const display = sobreuso
    ? USO_INTENSIVO_DISPLAY
    : (APPROPRIATION_DISPLAY[classification.appropriation] ?? APPROPRIATION_DISPLAY_FALLBACK)

  // Episodio sin actividad: chip neutro en vez del veredicto de apropiación
  // (no tiene sentido decir "superficial" si el alumno no trabajó).
  const containerCls = explicacion.sinActividad ? "border-border bg-surface-alt" : display.container
  const chipCls = explicacion.sinActividad
    ? "bg-surface border border-border text-muted"
    : display.chip
  // El label y la accion del subgrupo de sobreuso vienen del backend como
  // "Dependiente (sobreuso)" / "Intervenir ..." (subgrupo.py, persistido). Mientras
  // el backend marque `pasiva_por_sobreuso` se reemplazan por el lenguaje de alerta.
  const subgrupoLabel = sobreuso
    ? SUBGRUPO_DOCENTE[SUBGRUPO_SOBREUSO]
    : classification.subgrupo?.label
  const subgrupoAccion = sobreuso
    ? "Leer la conversacion antes de concluir. Si pide respuestas, invitarlo a proponer una idea propia antes de consultar."
    : classification.subgrupo?.accion_docente
  const subgrupoChip = subgrupoKey && subgrupoKey !== "indeterminado" ? subgrupoLabel : null
  // El EJE (grupo macro de apropiacion) es el chip principal con color; el
  // SUBGRUPO va al lado como chip neutro. Antes se mostraba SOLO el subgrupo
  // y el eje quedaba invisible — el docente no veia a que grupo pertenecia.
  const ejeLabel = explicacion.sinActividad ? "Sin actividad evaluable" : display.label

  // HU-068 (A2): sin veredicto del juez ni revision, la etiqueta es la del
  // proxy conductual. El bloque principal no la muestra como un hecho.
  const sinVeredicto = classification.sin_veredicto === true
  const perfilVisible = !explicacion.sinActividad

  // HU-068 (A1): UN veredicto arriba (`veredicto-principal`). El perfil por
  // reglas (subgrupo, dimensiones, accion) va aparte como «Señales del
  // comportamiento»: describe la actividad, no decide la apropiacion.
  return (
    <div className="space-y-4">
      <div
        data-testid="veredicto-principal"
        className={`rounded-xl border px-6 py-4 ${
          sinVeredicto ? "border-border bg-surface-alt" : containerCls
        }`}
      >
        <div className="flex flex-wrap items-center gap-3 mb-2">
          <span className="text-xs uppercase tracking-wider text-muted">Veredicto</span>
          <span
            className={`inline-flex items-center px-2.5 py-1 rounded-full text-xs font-semibold ${
              sinVeredicto ? "bg-surface border border-border text-ink" : chipCls
            }`}
          >
            {sinVeredicto ? "Sin veredicto · pendiente de revisión" : ejeLabel}
          </span>
        </div>
        <p className="text-sm text-ink font-medium">
          {sinVeredicto
            ? "El juez no pudo decidir este episodio y todavia no lo reviso un docente. Hasta que se revise en la cola de revision, no hay una etiqueta de apropiacion oficial."
            : explicacion.sinActividad
              ? explicacion.resumen
              : display.headline}
        </p>
      </div>

      {(perfilVisible || explicacion.acciones.length > 0) && (
        <section
          aria-label="Señales del comportamiento"
          className="rounded-xl border border-border bg-white px-6 py-4"
        >
          <div className="flex flex-wrap items-center gap-3 mb-1">
            <span className="text-xs uppercase tracking-wider text-muted">
              Señales del comportamiento
            </span>
            {perfilVisible && subgrupoChip && (
              <span className="inline-flex items-center px-2.5 py-1 rounded-full text-xs font-medium bg-surface border border-border text-ink">
                {subgrupoChip}
              </span>
            )}
          </div>
          <p className="text-xs text-muted mb-2">
            Lectura por reglas de lo que hizo durante la sesion (ritmo, consultas, ejecuciones).
            Ayuda a acompañarlo; no es el veredicto.
          </p>
          {perfilVisible && <p className="text-sm text-ink">{explicacion.resumen}</p>}
          {explicacion.acciones.length > 0 && (
            <div className="mt-3">
              <span className="text-xs font-semibold uppercase tracking-wider text-muted">
                Para acompañarlo
              </span>
              <ul className="mt-1.5 space-y-1">
                {explicacion.acciones.map((f) => (
                  <li key={f} className="flex gap-2 text-xs text-muted leading-relaxed">
                    <span
                      aria-hidden="true"
                      className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-muted"
                    />
                    <span>{f}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {classification.subgrupo && perfilVisible && (
            <div className="mt-4 pt-3 border-t border-border/60">
              <div className="flex flex-wrap items-center gap-2 mb-2">
                <span className="text-xs font-semibold uppercase tracking-wider text-muted">
                  Perfil detallado
                </span>
                <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium bg-surface border border-border text-ink">
                  {subgrupoLabel}
                </span>
              </div>
              <div className="grid grid-cols-2 gap-x-4 gap-y-1.5 max-w-md">
                {(
                  [
                    ["Autonomia", classification.subgrupo.dimensiones.autonomia],
                    ["Experimentacion", classification.subgrupo.dimensiones.experimentacion],
                    ["Persistencia", classification.subgrupo.dimensiones.persistencia],
                    ["Foco", classification.subgrupo.dimensiones.foco],
                  ] as const
                ).map(([nombre, val]) => (
                  <div key={nombre} className="flex items-center gap-2">
                    <span className="text-[11px] text-muted min-w-[92px]">{nombre}</span>
                    <div className="flex-1 h-2 bg-border rounded overflow-hidden">
                      <div
                        className="h-full bg-accent-brand rounded"
                        style={{ width: `${Math.round(val * 100)}%` }}
                      />
                    </div>
                    <span className="text-[11px] text-muted w-9 text-right">
                      {Math.round(val * 100)}%
                    </span>
                  </div>
                ))}
              </div>
              {subgrupoAccion && (
                <p className="mt-2.5 text-xs text-muted leading-relaxed">
                  <span className="font-medium text-ink">Sugerencia: </span>
                  {subgrupoAccion}
                </p>
              )}
            </div>
          )}
        </section>
      )}
    </div>
  )
}
