import { Button, Input, Label, MarkdownRenderer, PageContainer } from "@platform/ui"
import { Bot, CircleCheck, CircleX, Code2, DoorOpen, Info, NotebookPen } from "lucide-react"
import { BookOpen, Flag, Lightbulb, MessagesSquare, Play } from "lucide-react"
import { useCallback, useEffect, useMemo, useState } from "react"
import {
  type CTREvent,
  type ChainVerificationResult,
  type EpisodeWithEvents,
  estadoDeCadena,
  getEpisodeEvents,
  verifyEpisode,
} from "../lib/api"
import {
  ALL_CATEGORIES,
  CATEGORY_LABEL,
  type EventCategory,
  getEventMeta,
  relativeTs,
} from "../utils/eventDisplay"
import { helpContent } from "../utils/helpContent"
import { type DiffLineType, diffLines } from "../utils/lineDiff"
import {
  type Hito,
  NOMBRE_TRAMO,
  cierreConPruebas,
  duracion,
  estadoEpisodio,
  hitosDelEpisodio,
  tramosDeTiempo,
} from "../utils/lineaDeTiempo"

interface Props {
  getToken: () => Promise<string | null>
  initialEpisodeId?: string
}

// Un "intento de código" es cualquier evento que lleva el código completo del
// alumno en su payload: `edicion_codigo.snapshot` o `codigo_ejecutado.code`.
interface CodeAttempt {
  seq: number
  relTs: string
  eventType: string
  label: string
  icon: string
  code: string
}

/** Extrae el código completo de un evento de código; null si no lo lleva. */
function codeOf(payload: Record<string, unknown>, eventType: string): string | null {
  if (eventType === "edicion_codigo" && typeof payload.snapshot === "string")
    return payload.snapshot
  if (eventType === "codigo_ejecutado" && typeof payload.code === "string") return payload.code
  return null
}

const DIFF_ROW_CLASS: Record<DiffLineType, string> = {
  add: "bg-green-500/15 text-green-300",
  remove: "bg-red-500/15 text-red-300",
  equal: "text-slate-300",
}

const DIFF_SIGN: Record<DiffLineType, string> = {
  add: "+",
  remove: "-",
  equal: " ",
}

const LEVEL_COLOR: Record<string, string> = {
  N1: "bg-green-100 text-green-800 border-green-300",
  N2: "bg-blue-100 text-blue-800 border-blue-300",
  N3: "bg-yellow-100 text-yellow-800 border-yellow-300",
  N4: "bg-orange-100 text-orange-800 border-orange-300",
  meta: "bg-slate-100 text-slate-700 border-slate-300",
}

const CATEGORY_COLOR: Record<EventCategory, string> = {
  meta: "bg-slate-100 text-slate-700 border-slate-300",
  lectura: "bg-green-100 text-green-800 border-green-300",
  anotacion: "bg-purple-100 text-purple-800 border-purple-300",
  codigo: "bg-yellow-100 text-yellow-800 border-yellow-300",
  tutor: "bg-orange-100 text-orange-800 border-orange-300",
  integridad: "bg-red-100 text-red-800 border-red-300",
}

interface EnrichedEvent extends CTREvent {
  meta: ReturnType<typeof getEventMeta>
  relTs: string
}

type VerifyState =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "done"; result: ChainVerificationResult }
  | { status: "error"; message: string }

/**
 * HU-075: lo técnico de siempre (buscar por UUID, verificar la cadena, filtros,
 * diff entre intentos y la tabla de eventos con su payload). Vive plegado
 * debajo de la línea de tiempo didáctica. El botón de verificar está siempre
 * en el DOM; la tabla se arma recién cuando el docente abre el bloque
 * (`abierto`), así su vocabulario técnico no se mezcla con la lectura de aula.
 */
interface TecnicoProps {
  getToken: () => Promise<string | null>
  initialEpisodeId?: string
  data: EpisodeWithEvents | null
  loading: boolean
  load: (id: string) => Promise<void>
  abierto: boolean
}

function TimelineTecnico({
  getToken,
  initialEpisodeId,
  data,
  loading,
  load,
  abierto,
}: TecnicoProps) {
  const [episodeIdInput, setEpisodeIdInput] = useState(initialEpisodeId ?? "")
  const [activeCategories, setActiveCategories] = useState<Set<EventCategory>>(
    new Set(ALL_CATEGORIES),
  )
  const [selected, setSelected] = useState<EnrichedEvent | null>(null)
  // F6 — diff entre intentos de código.
  const [showDiff, setShowDiff] = useState(false)
  const [diffASeq, setDiffASeq] = useState<number | null>(null)
  const [diffBSeq, setDiffBSeq] = useState<number | null>(null)
  const [verify, setVerify] = useState<VerifyState>({ status: "idle" })

  // Episodio nuevo: se limpia la selección y la verificación anterior.
  // biome-ignore lint/correctness/useExhaustiveDependencies: se resetea por cambio de episodio
  useEffect(() => {
    setSelected(null)
    setVerify({ status: "idle" })
  }, [data?.id])

  const runVerify = useCallback(
    async (id: string) => {
      setVerify({ status: "loading" })
      try {
        setVerify({ status: "done", result: await verifyEpisode(id, getToken) })
      } catch (e) {
        setVerify({ status: "error", message: e instanceof Error ? e.message : String(e) })
      }
    },
    [getToken],
  )

  const enriched: EnrichedEvent[] = useMemo(() => {
    if (!data) return []
    const opened = data.events.find((e) => e.event_type === "episodio_abierto")
    const openedMs = opened ? Date.parse(opened.ts) : Date.parse(data.events[0]?.ts ?? "")
    return data.events
      .slice()
      .sort((a, b) => a.seq - b.seq)
      .map((e) => ({
        ...e,
        meta: getEventMeta(e.event_type),
        relTs: relativeTs(e.ts, openedMs),
      }))
  }, [data])

  const filtered = useMemo(
    () => enriched.filter((e) => activeCategories.has(e.meta.category)),
    [enriched, activeCategories],
  )

  const countsByCategory = useMemo(() => {
    const out: Record<EventCategory, number> = {
      meta: 0,
      lectura: 0,
      anotacion: 0,
      codigo: 0,
      tutor: 0,
      integridad: 0,
    }
    for (const e of enriched) out[e.meta.category]++
    return out
  }, [enriched])

  function toggleCategory(c: EventCategory) {
    setActiveCategories((prev) => {
      const next = new Set(prev)
      if (next.has(c)) next.delete(c)
      else next.add(c)
      return next
    })
  }

  // Intentos de código en orden temporal (los que llevan el código en el payload).
  const codeAttempts: CodeAttempt[] = useMemo(() => {
    const out: CodeAttempt[] = []
    for (const e of enriched) {
      const code = codeOf(e.payload, e.event_type)
      if (code == null) continue
      out.push({
        seq: e.seq,
        relTs: e.relTs,
        eventType: e.event_type,
        label: e.meta.label,
        icon: e.meta.icon,
        code,
      })
    }
    return out
  }, [enriched])

  // Default: comparar los dos últimos intentos consecutivos al cargar un episodio.
  useEffect(() => {
    if (codeAttempts.length >= 2) {
      setDiffASeq(codeAttempts[codeAttempts.length - 2]?.seq ?? null)
      setDiffBSeq(codeAttempts[codeAttempts.length - 1]?.seq ?? null)
    } else {
      setDiffASeq(null)
      setDiffBSeq(null)
    }
  }, [codeAttempts])

  const diff = useMemo(() => {
    const a = codeAttempts.find((c) => c.seq === diffASeq)
    const b = codeAttempts.find((c) => c.seq === diffBSeq)
    if (!a || !b) return null
    return { a, b, ...diffLines(a.code, b.code) }
  }, [codeAttempts, diffASeq, diffBSeq])

  // Abre el diff de un intento contra el intento inmediatamente anterior.
  function openDiffForAttempt(seq: number) {
    const idx = codeAttempts.findIndex((c) => c.seq === seq)
    if (idx <= 0) return
    setDiffASeq(codeAttempts[idx - 1]?.seq ?? null)
    setDiffBSeq(seq)
    setShowDiff(true)
  }

  return (
    <div className="space-y-4">
      <div className="space-y-4">
        {/* Buscador */}
        <div className="flex gap-2 items-end">
          <div className="flex-1">
            <Label htmlFor="episode-id">Episode ID</Label>
            <Input
              id="episode-id"
              value={episodeIdInput}
              onChange={(e) => setEpisodeIdInput(e.target.value)}
              placeholder="UUID del episodio (ej. 0ee0e49e-fdb1-44a4-93d2-3ca8a9aed172)"
              data-testid="timeline-episode-input"
            />
          </div>
          <Button
            onClick={() => void load(episodeIdInput)}
            disabled={loading || !episodeIdInput}
            data-testid="timeline-load"
          >
            {loading ? "Cargando..." : "Cargar"}
          </Button>
        </div>

        {data && (
          <div className="space-y-3">
            {/* Header del episodio */}
            <div className="rounded border border-border-soft bg-surface p-3 text-sm flex flex-wrap gap-x-6 gap-y-1">
              <div>
                <span className="text-muted">Episodio:</span>{" "}
                <span className="font-mono">{data.id}</span>
              </div>
              <div>
                <span className="text-muted">Eventos:</span>{" "}
                <span className="font-mono">{enriched.length}</span>
              </div>
              <div className="ml-auto flex items-center gap-2">
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  data-testid="timeline-verify"
                  disabled={verify.status === "loading"}
                  onClick={() => void runVerify(data.id)}
                >
                  {verify.status === "loading" ? "Verificando…" : "Verificar cadena criptográfica"}
                </Button>
                {verify.status === "done" &&
                  (() => {
                    const r = verify.result
                    const estado = estadoDeCadena(r)
                    if (estado === "con_huecos_registrados") {
                      return (
                        <output
                          data-testid="timeline-verify-result"
                          data-state="gaps"
                          className="text-xs font-medium text-warning"
                        >
                          Cadena con huecos registrados · {r.events_count} eventos · faltan{" "}
                          {r.seqs_faltantes ?? 0}
                        </output>
                      )
                    }
                    return (
                      <output
                        data-testid="timeline-verify-result"
                        data-state={estado === "integra" ? "ok" : "broken"}
                        className={`text-xs font-medium ${estado === "integra" ? "text-success" : "text-danger"}`}
                      >
                        {estado === "integra"
                          ? `Cadena íntegra · ${r.events_count} eventos`
                          : `Cadena rota${r.failing_seq !== null ? ` en el evento #${r.failing_seq}` : ""} · ${r.events_count} eventos`}
                      </output>
                    )
                  })()}
                {verify.status === "error" && (
                  <span
                    role="alert"
                    data-testid="timeline-verify-result"
                    data-state="error"
                    className="text-xs font-medium text-danger"
                  >
                    No se pudo verificar: {verify.message}
                  </span>
                )}
              </div>
            </div>
            {verify.status === "done" &&
              estadoDeCadena(verify.result) === "con_huecos_registrados" && (
                <p data-testid="timeline-verify-aclaracion" className="mt-2 text-xs text-muted">
                  Faltan eventos que la plataforma no pudo guardar. No es una adulteración: los que
                  están no fueron modificados.
                </p>
              )}

            {abierto && (
              <>
                {/* Filtros por categoría */}
                <div className="flex flex-wrap gap-2" data-testid="timeline-filters">
                  {ALL_CATEGORIES.map((c) => {
                    const active = activeCategories.has(c)
                    const count = countsByCategory[c]
                    return (
                      <button
                        key={c}
                        type="button"
                        onClick={() => toggleCategory(c)}
                        className={`px-3 py-1.5 rounded-full border text-xs font-medium transition-colors ${
                          active
                            ? CATEGORY_COLOR[c]
                            : "bg-surface text-muted border-border-soft opacity-50"
                        }`}
                      >
                        {CATEGORY_LABEL[c]} ({count})
                      </button>
                    )
                  })}
                </div>

                {/* F6 — Diff entre intentos de código */}
                {codeAttempts.length >= 2 && (
                  <div
                    className="rounded border border-border-soft bg-surface"
                    data-testid="timeline-diff"
                  >
                    <button
                      type="button"
                      onClick={() => setShowDiff((v) => !v)}
                      className="w-full flex items-center justify-between px-3 py-2 text-sm font-medium hover:bg-surface-alt transition-colors"
                      data-testid="timeline-diff-toggle"
                    >
                      <span>⌗ Diff entre intentos de código ({codeAttempts.length} intentos)</span>
                      <span className="text-muted text-xs">
                        {showDiff ? "Ocultar ▲" : "Ver diff ▼"}
                      </span>
                    </button>

                    {showDiff && (
                      <div className="border-t border-border-soft p-3 space-y-3">
                        {/* Selector intento A vs intento B */}
                        <div className="flex flex-wrap items-end gap-3 text-xs">
                          <label className="flex flex-col gap-1">
                            <span className="text-muted uppercase tracking-wider">
                              Intento base (A)
                            </span>
                            <select
                              value={diffASeq ?? ""}
                              onChange={(e) => setDiffASeq(Number(e.target.value))}
                              className="text-xs rounded-md border border-border-soft bg-surface px-2 py-1 hover:border-ink transition-colors"
                              data-testid="timeline-diff-a"
                            >
                              {codeAttempts.map((c) => (
                                <option key={c.seq} value={c.seq}>
                                  {c.icon} seq={c.seq} · {c.relTs} · {c.label}
                                </option>
                              ))}
                            </select>
                          </label>
                          <span className="pb-1.5 text-muted">→</span>
                          <label className="flex flex-col gap-1">
                            <span className="text-muted uppercase tracking-wider">
                              Intento nuevo (B)
                            </span>
                            <select
                              value={diffBSeq ?? ""}
                              onChange={(e) => setDiffBSeq(Number(e.target.value))}
                              className="text-xs rounded-md border border-border-soft bg-surface px-2 py-1 hover:border-ink transition-colors"
                              data-testid="timeline-diff-b"
                            >
                              {codeAttempts.map((c) => (
                                <option key={c.seq} value={c.seq}>
                                  {c.icon} seq={c.seq} · {c.relTs} · {c.label}
                                </option>
                              ))}
                            </select>
                          </label>
                          {diff && !diff.truncated && (
                            <div className="ml-auto flex gap-2 pb-1 font-mono">
                              <span className="px-2 py-0.5 rounded border border-green-300 bg-green-100 text-green-800">
                                +{diff.stats.added}
                              </span>
                              <span className="px-2 py-0.5 rounded border border-red-300 bg-red-100 text-red-800">
                                -{diff.stats.removed}
                              </span>
                            </div>
                          )}
                        </div>

                        {/* Render del diff línea-a-línea */}
                        {diff &&
                          (diff.truncated ? (
                            <p
                              className="text-xs text-warning"
                              data-testid="timeline-diff-truncated"
                            >
                              Diff no disponible: alguno de los intentos es demasiado grande para
                              compararlo línea a línea.
                            </p>
                          ) : diff.stats.added === 0 && diff.stats.removed === 0 ? (
                            <p className="text-xs text-muted">
                              Sin cambios de código entre estos dos intentos.
                            </p>
                          ) : (
                            <div
                              className="rounded bg-slate-950 text-xs font-mono overflow-auto max-h-96"
                              data-testid="timeline-diff-view"
                            >
                              {diff.lines.map((ln, idx) => (
                                <div
                                  key={`${ln.type}-${ln.aLine}-${ln.bLine}-${idx}`}
                                  className={`flex ${DIFF_ROW_CLASS[ln.type]}`}
                                >
                                  <span className="select-none px-2 text-slate-500 text-right w-10 shrink-0">
                                    {ln.aLine ?? ""}
                                  </span>
                                  <span className="select-none pr-2 text-slate-500 text-right w-10 shrink-0">
                                    {ln.bLine ?? ""}
                                  </span>
                                  <span className="select-none pr-2 shrink-0">
                                    {DIFF_SIGN[ln.type]}
                                  </span>
                                  <span className="whitespace-pre">
                                    {ln.text.length === 0 ? " " : ln.text}
                                  </span>
                                </div>
                              ))}
                            </div>
                          ))}
                      </div>
                    )}
                  </div>
                )}

                {/* Layout 2 columnas: tabla + panel lateral */}
                <div className="grid grid-cols-1 lg:grid-cols-[1fr_400px] gap-4">
                  {/* Tabla */}
                  <div
                    className="rounded border border-border-soft bg-surface overflow-hidden"
                    data-testid="timeline-table"
                  >
                    <table className="w-full text-sm">
                      <thead className="bg-surface-alt text-muted text-xs uppercase">
                        <tr>
                          <th className="px-3 py-2 text-left w-16">+ts</th>
                          <th className="px-3 py-2 text-left w-12">seq</th>
                          <th className="px-3 py-2 text-left">Evento</th>
                          {/* "N base", no "N": esta columna sale de `EVENT_META.nLevelBase`,
                          que mapea tipo-de-evento → nivel y NO aplica los overrides
                          temporales del labeler (v1.1.0 `anotacion_creada`, v1.2.0
                          `tests_ejecutados`). El nivel OFICIAL puede diferir: un
                          `tests_ejecutados` con todo en verde y sin tutor reciente
                          se contabiliza N4 aunque acá figure N3.
                          Deliberadamente NO se replican los overrides en TS — serian
                          una sexta copia de reglas que ya se desincronizaron una vez
                          (ver el gotcha de los cinco `Literal` de `origin`). El fix de
                          fondo es que el backend exponga el nivel por evento. */}
                          <th
                            className="px-3 py-2 text-left w-20"
                            title="Nivel base por tipo de evento. El nivel oficial puede diferir: el labeler aplica overrides temporales que esta vista no calcula."
                          >
                            N base
                          </th>
                          <th className="px-3 py-2 text-left">Resumen</th>
                        </tr>
                      </thead>
                      <tbody>
                        {filtered.length === 0 && (
                          <tr>
                            <td colSpan={5} className="px-3 py-6 text-center text-muted text-xs">
                              Sin eventos para los filtros activos.
                            </td>
                          </tr>
                        )}
                        {filtered.map((e) => {
                          const isSelected = selected?.seq === e.seq
                          return (
                            <tr
                              key={e.seq}
                              onClick={() => setSelected(e)}
                              onKeyDown={(ev) => {
                                if (ev.key === "Enter" || ev.key === " ") {
                                  ev.preventDefault()
                                  setSelected(e)
                                }
                              }}
                              tabIndex={0}
                              className={`cursor-pointer border-t border-border-soft hover:bg-surface-alt ${
                                isSelected ? "bg-accent-brand/10" : ""
                              }`}
                              data-testid={`timeline-row-${e.seq}`}
                            >
                              <td className="px-3 py-2 font-mono text-xs text-muted">{e.relTs}</td>
                              <td className="px-3 py-2 font-mono text-xs text-muted">{e.seq}</td>
                              <td className="px-3 py-2">
                                <span className="mr-1.5">{e.meta.icon}</span>
                                {e.meta.label}
                              </td>
                              <td className="px-3 py-2">
                                <span
                                  className={`inline-block px-2 py-0.5 rounded border text-[10px] font-mono ${
                                    LEVEL_COLOR[e.meta.nLevelBase] ?? LEVEL_COLOR.meta
                                  }`}
                                >
                                  {e.meta.nLevelBase}
                                </span>
                              </td>
                              <td className="px-3 py-2 text-xs text-body truncate max-w-md">
                                {e.meta.summary(e.payload)}
                              </td>
                            </tr>
                          )
                        })}
                      </tbody>
                    </table>
                  </div>

                  {/* Panel lateral */}
                  <div className="rounded border border-border-soft bg-surface p-4 sticky top-4 self-start max-h-[80vh] overflow-y-auto">
                    {!selected && (
                      <p className="text-sm text-muted">
                        Hacé click en una fila para ver el payload completo del evento.
                      </p>
                    )}
                    {selected && (
                      <div className="space-y-3" data-testid="timeline-detail">
                        <div>
                          <p className="text-xs font-mono uppercase tracking-wider text-muted">
                            Detalle del evento
                          </p>
                          <h3 className="font-medium text-base mt-1">
                            <span className="mr-2">{selected.meta.icon}</span>
                            {selected.meta.label}
                          </h3>
                          <p className="text-xs text-muted mt-1">
                            seq={selected.seq} · {selected.relTs} ·{" "}
                            <span className="font-mono">{selected.event_type}</span>
                          </p>
                        </div>

                        {/* F6 — atajo al diff contra el intento de código anterior */}
                        {codeOf(selected.payload, selected.event_type) != null &&
                          codeAttempts.findIndex((c) => c.seq === selected.seq) > 0 && (
                            <button
                              type="button"
                              onClick={() => openDiffForAttempt(selected.seq)}
                              className="text-xs font-medium text-accent-brand hover:underline"
                              data-testid="timeline-detail-diff"
                            >
                              ⌗ Ver diff vs intento anterior
                            </button>
                          )}

                        {/* Si es edicion_codigo, render del snapshot con monospace */}
                        {selected.event_type === "edicion_codigo" &&
                          typeof selected.payload.snapshot === "string" && (
                            <div>
                              <p className="text-xs font-mono uppercase tracking-wider text-muted mb-1">
                                Snapshot de código
                              </p>
                              <pre className="text-xs bg-slate-950 text-slate-100 p-3 rounded overflow-x-auto max-h-64">
                                {selected.payload.snapshot as string}
                              </pre>
                            </div>
                          )}

                        {/* Si es prompt o respuesta del tutor, render como texto */}
                        {(selected.event_type === "prompt_enviado" ||
                          selected.event_type === "tutor_respondio") &&
                          typeof selected.payload.content === "string" && (
                            <div>
                              <p className="text-xs font-mono uppercase tracking-wider text-muted mb-1">
                                Contenido
                              </p>
                              <div className="text-sm bg-surface-alt p-3 rounded whitespace-pre-wrap max-h-64 overflow-y-auto">
                                {selected.payload.content as string}
                              </div>
                            </div>
                          )}

                        {/* Payload crudo siempre disponible */}
                        <div>
                          <p className="text-xs font-mono uppercase tracking-wider text-muted mb-1">
                            Payload (JSON)
                          </p>
                          <pre className="text-[10px] bg-surface-alt p-2 rounded overflow-x-auto max-h-48">
                            {JSON.stringify(selected.payload, null, 2)}
                          </pre>
                        </div>

                        <div className="pt-2 border-t border-border-soft text-[10px] text-muted">
                          ts: <span className="font-mono">{selected.ts}</span>
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              </>
            )}
          </div>
        )}
      </div>
    </div>
  )
}

// ─── Línea de tiempo didáctica (HU-075, C06 · C09 · C10) ──────────────────
//
// Se lee entera sin hacer clic: la charla como chat, los intentos de código
// como hitos con el resultado de las pruebas, el cierre «con pruebas en
// verde/rojo» y la reflexión como preguntas y respuestas. Arriba, los tramos
// con su tiempo. Lo técnico queda plegado al final (`TimelineTecnico`).

const TONO_ESTADO: Record<ReturnType<typeof estadoEpisodio>["tono"], string> = {
  ok: "bg-success-soft text-success border-success/30",
  pausa: "bg-warning-soft text-warning border-warning/30",
  curso: "bg-accent-brand-soft text-accent-brand-deep border-accent-brand/30",
  cortado: "bg-surface-alt text-muted border-border",
}

const COLOR_TRAMO: Record<string, string> = {
  leyendo: "var(--color-level-n1)",
  escribiendo: "var(--color-level-n2)",
  probando: "var(--color-level-n3)",
  charlando: "var(--color-level-n4)",
  reflexionando: "var(--color-level-meta)",
}

function minuto(ts: string, inicioMs: number): string {
  const d = Math.max(0, Math.floor((Date.parse(ts) - inicioMs) / 60000))
  return `min ${d}`
}

export function EpisodeTimelineView({ getToken, initialEpisodeId }: Props) {
  const [data, setData] = useState<EpisodeWithEvents | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [tecnicoAbierto, setTecnicoAbierto] = useState(false)

  const load = useCallback(
    async (id: string) => {
      if (!id) return
      setLoading(true)
      setError(null)
      setData(null)
      try {
        setData(await getEpisodeEvents(id, getToken))
      } catch (e) {
        setError(`No se pudo cargar el episodio: ${e instanceof Error ? e.message : String(e)}`)
      } finally {
        setLoading(false)
      }
    },
    [getToken],
  )

  useEffect(() => {
    if (initialEpisodeId) void load(initialEpisodeId)
  }, [initialEpisodeId, load])

  const eventos = data?.events ?? []
  const hitos = useMemo(() => hitosDelEpisodio(eventos), [eventos])
  const tramos = useMemo(() => tramosDeTiempo(eventos), [eventos])
  const inicioMs = useMemo(() => {
    const ts = eventos.map((e) => Date.parse(e.ts)).filter(Number.isFinite)
    return ts.length > 0 ? Math.min(...ts) : 0
  }, [eventos])
  const finMs = useMemo(() => {
    const ts = eventos.map((e) => Date.parse(e.ts)).filter(Number.isFinite)
    return ts.length > 0 ? Math.max(...ts) : 0
  }, [eventos])
  const totalTramos = tramos.reduce((a, t) => a + t.segundos, 0)
  const estado = estadoEpisodio(data?.estado)
  const mensajes = hitos.filter((h) => h.tipo === "alumno").length
  const pruebas = hitos.filter((h) => h.tipo === "probo").length

  return (
    <PageContainer
      title="Paso a paso del ejercicio"
      description="La charla con el tutor, los intentos de código y en qué se fue el tiempo, en orden."
      helpContent={helpContent.episodeNLevel}
    >
      <div className="space-y-6">
        {loading && (
          <div className="space-y-4 animate-fade-in" aria-hidden="true">
            <div className="skeleton h-24 rounded-2xl" />
            <div className="skeleton h-72 rounded-2xl" />
          </div>
        )}

        {error && (
          <div
            className="rounded-2xl border border-danger/30 bg-danger-soft p-4 text-sm text-danger"
            data-testid="timeline-error"
          >
            {error}
          </div>
        )}

        {data && (
          <>
            {/* Resumen + estado (C09) */}
            <section className="rounded-2xl border border-border bg-surface p-6 shadow-[0_2px_8px_-2px_rgba(0,0,0,0.05)] animate-fade-in-up">
              <div className="flex flex-wrap items-center gap-3">
                <span
                  data-testid="estado-episodio"
                  className={`inline-flex items-center rounded-full border px-3 py-1 text-xs font-semibold ${TONO_ESTADO[estado.tono]}`}
                >
                  {estado.nombre}
                </span>
                <span className="text-sm text-muted">
                  {duracion((finMs - inicioMs) / 1000)} en total · {mensajes}{" "}
                  {mensajes === 1 ? "mensaje al tutor" : "mensajes al tutor"} · {pruebas}{" "}
                  {pruebas === 1 ? "vez probó" : "veces probó"}
                </span>
              </div>

              {/* Tramos con su tiempo (C10) */}
              {tramos.length > 0 && (
                <>
                  <h2 className="mt-5 text-sm font-semibold text-ink">En qué se fue el tiempo</h2>
                  <div
                    aria-hidden="true"
                    className="mt-2 flex h-2.5 w-full overflow-hidden rounded-full bg-surface-alt"
                  >
                    {tramos.map((t) => (
                      <div
                        key={t.tramo}
                        style={{
                          width: `${(t.segundos / totalTramos) * 100}%`,
                          backgroundColor: COLOR_TRAMO[t.tramo],
                        }}
                      />
                    ))}
                  </div>
                  <ul aria-label="Tramos del ejercicio" className="mt-3 grid gap-2 sm:grid-cols-2">
                    {tramos.map((t) => (
                      <li
                        key={t.tramo}
                        className="flex items-center gap-2 rounded-lg bg-canvas px-3 py-2 text-sm"
                      >
                        <span
                          aria-hidden="true"
                          className="inline-block h-2 w-2 shrink-0 rounded-full"
                          style={{ backgroundColor: COLOR_TRAMO[t.tramo] }}
                        />
                        <span className="flex-1 text-ink">{NOMBRE_TRAMO[t.tramo]}</span>
                        <span className="font-mono text-xs tabular-nums text-muted">
                          {duracion(t.segundos)}
                        </span>
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </section>

            {/* Línea de tiempo (C06) */}
            <section
              aria-label="Línea de tiempo"
              className="rounded-2xl border border-border bg-surface p-6"
            >
              <h2 className="text-sm font-semibold text-ink">Lo que pasó, en orden</h2>
              {hitos.length === 0 ? (
                <p className="mt-2 text-sm text-muted">Todavía no hay nada registrado.</p>
              ) : (
                <ol className="relative mt-4 space-y-4 before:absolute before:left-[15px] before:top-2 before:bottom-2 before:w-px before:bg-border">
                  {hitos.map((h) => (
                    <HitoItem key={h.seq} hito={h} cuando={minuto(h.ts, inicioMs)} />
                  ))}
                </ol>
              )}
            </section>
          </>
        )}

        {/* Datos técnicos, plegados (C06) */}
        <details
          className="rounded-2xl border border-border bg-canvas"
          open={!initialEpisodeId && !data}
          onToggle={(e) => setTecnicoAbierto((e.currentTarget as HTMLDetailsElement).open)}
        >
          <summary className="cursor-pointer px-5 py-3 text-xs font-medium text-muted hover:text-ink">
            Datos técnicos (auditoría e investigación)
          </summary>
          <div className="px-5 pb-5">
            <TimelineTecnico
              getToken={getToken}
              {...(initialEpisodeId ? { initialEpisodeId } : {})}
              data={data}
              loading={loading}
              load={load}
              abierto={tecnicoAbierto || (!initialEpisodeId && !data)}
            />
          </div>
        </details>
      </div>
    </PageContainer>
  )
}

function Marca({ children, tono }: { children: React.ReactNode; tono: string }) {
  return (
    <span
      aria-hidden="true"
      className={`relative z-10 flex h-8 w-8 shrink-0 items-center justify-center rounded-full border-2 border-surface ${tono}`}
    >
      {children}
    </span>
  )
}

/**
 * Ajustes del markdown del tutor dentro de la burbuja: sin margen de más
 * arriba y abajo, y un bloque de código sin lenguaje (```) con fondo propio en
 * vez del estilo de código en línea repetido renglón por renglón.
 */
const PROSA_TUTOR = [
  "[&>*:first-child]:mt-0",
  "[&>*:last-child]:mb-0",
  "[&_pre]:my-2",
  "[&_pre]:overflow-x-auto",
  "[&_pre]:rounded-lg",
  "[&_pre]:border",
  "[&_pre]:border-border-soft",
  "[&_pre]:bg-surface-alt",
  "[&_pre]:p-3",
  "[&_pre]:text-xs",
  "[&_pre_code]:border-0",
  "[&_pre_code]:bg-transparent",
  "[&_pre_code]:p-0",
].join(" ")

function HitoItem({ hito, cuando }: { hito: Hito; cuando: string }) {
  const hora = <span className="text-[11px] font-mono text-muted-soft">{cuando}</span>
  switch (hito.tipo) {
    case "abrio":
      return (
        <li className="flex items-center gap-3">
          <Marca tono="bg-surface-alt text-muted">
            <DoorOpen className="h-4 w-4" />
          </Marca>
          <span className="text-sm text-muted">Abrió el ejercicio</span>
          {hora}
        </li>
      )
    case "leyo":
      return (
        <li className="flex items-center gap-3">
          <Marca tono="bg-success-soft text-success">
            <BookOpen className="h-4 w-4" />
          </Marca>
          <span className="text-sm text-ink">
            Leyó la consigna{hito.segundos > 0 ? ` (${duracion(hito.segundos)})` : ""}
          </span>
          {hora}
        </li>
      )
    case "alumno":
      return (
        <li className="flex items-start gap-3">
          <Marca tono="bg-accent-brand text-white">
            <MessagesSquare className="h-4 w-4" />
          </Marca>
          <div className="min-w-0 max-w-3xl">
            <div className="mb-1 flex items-center gap-2 text-xs text-muted">
              <span className="font-semibold text-ink">El alumno</span>
              {hora}
            </div>
            <p className="whitespace-pre-wrap rounded-2xl rounded-tl-sm bg-accent-brand-soft px-4 py-2.5 text-sm text-ink">
              {hito.texto}
            </p>
          </div>
        </li>
      )
    case "tutor":
      return (
        <li className="flex items-start gap-3">
          <Marca tono="bg-ink text-white">
            <Bot className="h-4 w-4" />
          </Marca>
          <div className="min-w-0 flex-1 max-w-4xl">
            <div className="mb-1 flex items-center gap-2 text-xs text-muted">
              <span className="font-semibold text-ink">El tutor</span>
              {hora}
            </div>
            {/* HU-075 C13: con formato, como lo ve el alumno (negritas, listas,
                código), no el markdown crudo con sus asteriscos. */}
            <div className="rounded-2xl rounded-tl-sm border border-border bg-surface px-5 py-3 text-body shadow-sm">
              <MarkdownRenderer content={hito.texto} className={PROSA_TUTOR} />
            </div>
          </div>
        </li>
      )
    case "codigo":
      return (
        <li className="flex items-start gap-3">
          <Marca tono="bg-surface-alt text-ink">
            <Code2 className="h-4 w-4" />
          </Marca>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2 text-sm text-ink">
              Escribió código
              <span className="text-xs text-muted">
                ({hito.cambios} {hito.cambios === 1 ? "cambio" : "cambios"})
              </span>
              {hito.copiado && (
                <span className="rounded-full bg-warning-soft px-2 py-0.5 text-[11px] font-medium text-warning">
                  copió código del tutor
                </span>
              )}
              {hora}
            </div>
            {hito.ultimo && (
              <details className="mt-1">
                <summary className="cursor-pointer text-xs text-accent-brand-deep hover:underline">
                  Ver cómo quedó el código
                </summary>
                <pre className="mt-2 max-h-64 overflow-auto rounded-lg bg-surface-alt px-3 py-2 text-xs text-ink">
                  {hito.ultimo}
                </pre>
              </details>
            )}
          </div>
        </li>
      )
    case "probo": {
      const ok = hito.pruebas.total > 0 && hito.pruebas.pasaron >= hito.pruebas.total
      return (
        <li className="flex items-center gap-3">
          <Marca tono={ok ? "bg-success text-white" : "bg-danger text-white"}>
            {ok ? <CircleCheck className="h-4 w-4" /> : <CircleX className="h-4 w-4" />}
          </Marca>
          <span
            className={`rounded-full px-3 py-1 text-sm font-medium ${ok ? "bg-success-soft text-success" : "bg-danger-soft text-danger"}`}
          >
            Probó: {hito.pruebas.pasaron} de {hito.pruebas.total} pruebas
          </span>
          {hora}
        </li>
      )
    }
    case "ejecuto":
      return (
        <li className="flex items-start gap-3">
          <Marca tono="bg-surface-alt text-ink">
            <Play className="h-4 w-4" />
          </Marca>
          <div className="min-w-0">
            <div className="flex items-center gap-2 text-sm text-ink">
              {hito.error ? "Ejecutó el código y dio error" : "Ejecutó el código"}
              {hora}
            </div>
            {hito.salida && (
              <pre className="mt-1 max-h-32 overflow-auto rounded-lg bg-surface-alt px-3 py-1.5 text-xs text-body">
                {hito.salida}
              </pre>
            )}
          </div>
        </li>
      )
    case "anoto":
      return (
        <li className="flex items-start gap-3">
          <Marca tono="bg-surface-alt text-ink">
            <NotebookPen className="h-4 w-4" />
          </Marca>
          <div className="text-sm text-ink">
            Anotó: <span className="italic">«{hito.texto}»</span> {hora}
          </div>
        </li>
      )
    case "muchas_preguntas":
      return (
        <li className="flex items-center gap-3">
          <Marca tono="bg-surface-alt text-muted">
            <Info className="h-4 w-4" />
          </Marca>
          <span className="text-sm text-muted">
            <span className="font-medium text-ink">Muchas preguntas seguidas</span> · es un dato, no
            una falta: le escribió al tutor muchas veces en poco tiempo.
          </span>
          {hora}
        </li>
      )
    case "aviso":
      return (
        <li className="flex items-center gap-3">
          <Marca tono="bg-surface-alt text-muted">
            <Info className="h-4 w-4" />
          </Marca>
          <span className="text-sm text-muted">{hito.texto}</span>
          {hora}
        </li>
      )
    case "reflexion":
      return (
        <li className="flex items-start gap-3">
          <Marca tono="bg-accent-brand-soft text-accent-brand-deep">
            <Lightbulb className="h-4 w-4" />
          </Marca>
          <div className="min-w-0 flex-1">
            <div className="mb-2 flex items-center gap-2 text-sm font-medium text-ink">
              Su reflexión al cerrar {hora}
            </div>
            <dl className="grid gap-2 rounded-xl border border-border-soft bg-canvas p-4">
              {hito.respuestas.map((r) => (
                <div key={r.pregunta}>
                  <dt className="text-xs font-semibold text-muted">{r.pregunta}</dt>
                  <dd className="text-sm text-ink">{r.respuesta}</dd>
                </div>
              ))}
            </dl>
          </div>
        </li>
      )
    case "cerro": {
      const c = cierreConPruebas(hito.pruebas)
      const tono =
        c.tono === "verde"
          ? "bg-success text-white"
          : c.tono === "rojo"
            ? "bg-danger text-white"
            : "bg-surface-alt text-muted"
      return (
        <li className="flex items-center gap-3">
          <Marca tono={tono}>
            <Flag className="h-4 w-4" />
          </Marca>
          <span className="text-sm font-medium text-ink">
            {hito.abandono ? "Dejó el ejercicio sin cerrarlo" : "Cerró el ejercicio"} {c.texto}
            {hito.pruebas && hito.pruebas.total > 0
              ? ` (${hito.pruebas.pasaron} de ${hito.pruebas.total})`
              : ""}
          </span>
          {hora}
        </li>
      )
    }
  }
}
