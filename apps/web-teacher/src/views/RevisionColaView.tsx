/**
 * Cola de revisión humana (B3+B5, tareas 5.7/5.8).
 *
 * Consume `GET /api/v1/classifications/review-queue` (5.3) y
 * `POST /api/v1/classifications/{episode_id}/review` (5.4). Filas densas, no
 * grilla de cards (anti-referencia de PRODUCT.md); la decisión se abre EN la
 * fila, no en un modal, porque el docente necesita ver el contexto de la fila
 * mientras decide.
 *
 * Los 47 retenidos de hoy NO son una lista plana: son preguntas distintas,
 * agrupadas por `estado_juez` en el orden inconsistente →
 * abstencion_traza_insuficiente → error_parseo → baja_confianza, seguidos de
 * los tres estados que suman los jueces v2/v3 (HU-008):
 * derivado_evidencia_insuficiente → salida_invalida → proveedor_no_disponible. El cuarto
 * estado (caso 4 de la Tabla 3.11, `regimen_llm.py:243`) no tiene casos en el
 * corpus de hoy porque el corpus todavía se clasificó con la regla booleana
 * vieja — pero el juez trivaluado YA lo puede emitir, así que está nombrado
 * acá desde el día uno y no cuando aparezca el primer caso real.
 *
 * Un grupo genérico aparte existe solo para lo verdaderamente desconocido:
 * un `estado_juez` que no es ninguno de los nombrados en `GROUP_ORDER`. Eso no es
 * información sobre el episodio — es evidencia de que el backend emitió un
 * estado que esta pantalla todavía no conoce (backend y frontend
 * desincronizados), y el copy lo dice así en vez de tratarlo como un motivo
 * más. Sirve de canario: si se agrega un estado al `Literal` de
 * `regimen_llm.py`/`juez_v2.py` y nadie actualiza esta vista, el docente lo ve acá en vez
 * de que el episodio se pierda silenciosamente.
 *
 * `ReviewQueueItemOut` no trae cantidad de eventos ni transcripción — esos
 * viven en `ctr_store` (otra base) y el classifier-service no hace joins
 * cross-base. Por eso cada fila linkea a la vista de episodio existente
 * (`/episode-n-level`) en vez de traer ese detalle acá.
 *
 * HU-068 (A4): cada fila dice quién, qué y cuándo. El alumno, el ejercicio y la
 * tarea salen de analytics (`/cohort/{id}/episodes/resumen`, una llamada por
 * comisión) y el nombre de los perfiles de la comisión; la fecha, de
 * `classified_at`. El motivo se muestra sin el código técnico del juez
 * (`juez_…:`). El UUID queda como dato secundario.
 */
import { Badge, PageContainer, StateMessage } from "@platform/ui"
import { Link } from "@tanstack/react-router"
import { useCallback, useEffect, useState } from "react"
import {
  type EpisodeResumen,
  type ReviewQueueItem,
  type TokenGetter,
  getEpisodesResumen,
  getReviewQueue,
  listStudentProfiles,
  submitReview,
} from "../lib/api"
import { studentShortLabel } from "../utils/docenteLabels"
import { helpContent } from "../utils/helpContent"

interface Props {
  comisionId: string | undefined
  getToken: TokenGetter
}

interface GroupConfig {
  estado: string
  titulo: string
  descripcion: string
  badge: "warning" | "danger" | "info" | "default"
  /**
   * `false` = el episodio NO tiene veredicto que juzgar, asi que no se ofrece
   * decidir. Hoy el grupo "el juez no llego a correr" y el de
   * `proveedor_no_disponible`: ahi el fallo es de
   * infraestructura y lo que corresponde es reclasificar, no que un docente
   * invente una etiqueta. La pantalla avisa que la decision REEMPLAZA la
   * etiqueta oficial y que esa es la que se cita en la tesis — ofrecer el boton
   * sobre un 502 es pedirle a una persona que firme un juicio que nadie emitio.
   */
  decidible?: boolean
}

// Orden fijo del shape brief, con el agregado del caso 4 de la Tabla 3.11
// (pedido por el coordinador, 2026-09-27): el juez contradiciendo la regla va
// primero porque es el único grupo donde la decisión del docente enseña algo
// sobre el clasificador. La abstención por traza insuficiente va segunda —
// antes que el JSON roto — porque el docente aprende más de una abstención
// que el sistema declaró bien que de una falla de formato. Los números NO se
// hardcodean (principio 4, PRODUCT.md) — se leen del largo de cada grupo ya
// filtrado.

const GROUP_ORDER: GroupConfig[] = [
  {
    estado: "inconsistente",
    titulo: "El juez contradijo a la regla determinista",
    descripcion: "El veredicto del juez y el del árbol no coinciden. Decidí quién tenía razón.",
    badge: "warning",
  },
  {
    // Caso 4 de la Tabla 3.11 (regimen_llm.py:243): ninguna dimensión hace
    // falsa la fórmula y alguna dimensión necesaria es "no evaluable" — la
    // traza no alcanza para decidir. NO es "el juez se equivocó" (eso es
    // `inconsistente`) ni "el juez rompió el formato" (eso es
    // `error_parseo`): el juez se abstuvo correctamente porque no había con
    // qué juzgar. La pregunta al docente es confirmar esa abstención o
    // aportar el juicio que el sistema no pudo emitir.
    estado: "abstencion_traza_insuficiente",
    titulo: "Abstención por traza insuficiente",
    descripcion:
      "La traza del episodio no alcanzaba para evaluar una dimensión decisiva. Confirmá la abstención o aportá el juicio que el sistema no pudo emitir.",
    badge: "warning",
  },
  {
    estado: "error_parseo",
    titulo: "El juez no devolvió un veredicto legible",
    descripcion: "El juez respondió JSON inválido. No hay veredicto semántico que juzgar acá.",
    badge: "danger",
  },
  {
    estado: "baja_confianza",
    titulo: "El juez no alcanzó el umbral de confianza",
    descripcion: "El umbral de 0,70 actuó sobre este episodio.",
    badge: "info",
  },
  // Estados de los jueces v2/v3 (HU-008; `juez_v2.py::_verificar_evidencia`).
  // Los dos primeros son veredictos que el verificador de evidencia NO aceptó:
  // hubo lectura del modelo, pero no se pudo respaldar con lo que escribió el
  // alumno, así que el docente decide. El tercero no es un veredicto: el
  // ai-gateway respondió con el proveedor mock y no hubo LLM real detrás.
  {
    estado: "derivado_evidencia_insuficiente",
    titulo: "El juez no respaldo su lectura con evidencia",
    descripcion:
      "El juez marco una dimension sin citar lo que escribio el alumno, asi que su lectura no se toma. Mira el episodio y decidi la etiqueta.",
    badge: "warning",
  },
  {
    estado: "salida_invalida",
    titulo: "El juez cito algo que no esta en la traza",
    descripcion:
      "El juez respondio, pero cito texto que el alumno no escribio o un mensaje que no existe. No hay veredicto que se pueda comprobar: mira el episodio y decidi la etiqueta.",
    badge: "danger",
  },
  {
    estado: "proveedor_no_disponible",
    titulo: "No habia un modelo de IA real conectado",
    descripcion:
      "El clasificador corrio sin un modelo de IA real detras, asi que no hay veredicto que revisar. No es una decision pedagogica: es configuracion del servicio. Estos episodios hay que volver a clasificarlos con el servicio activo; no hace falta que decidas nada.",
    badge: "danger",
    decidible: false,
  },
]

// Grupo defensivo: NO es un motivo del episodio, es información
// sobre una desincronización entre backend y frontend — el clasificador
// emitió un `estado_juez` que esta pantalla no tiene nombrado en
// `GROUP_ORDER`. El copy tiene que decir eso, no inventar una pregunta al
// docente sobre un episodio que en realidad está bien.
// El juez NO llego a correr. `classify_ep.py:199` escribe el motivo y hace
// `return` ANTES de setear `features["regimen_llm"]`, asi que estos episodios
// no tienen `estado_juez`: no hay veredicto, ni bueno ni malo. Medido en
// produccion el 2026-09-29: 18 de 23 items de la cola eran esto, todos con
// `502 Bad Gateway` del ai-gateway.
//
// Hasta ese dia caian en OTROS_GROUP, que le decia al docente que era una
// desincronizacion de frontend. Era falso y lo mandaba a reportar un bug que no
// existe — cuando lo que pasaba era que el gateway estaba caido.
const SIN_JUEZ_GROUP: GroupConfig = {
  estado: "__sin_juez__",
  titulo: "El juez no llego a correr",
  descripcion:
    "El clasificador no pudo consultar al modelo, asi que no hay veredicto que revisar. No es una decision pedagogica: es una falla de infraestructura. Estos episodios se reclasifican cuando el servicio vuelva — no hace falta que decidas nada.",
  badge: "danger",
  decidible: false,
}

const OTROS_GROUP: GroupConfig = {
  estado: "__otros__",
  titulo: "Estados que esta pantalla no conoce",
  descripcion:
    "El clasificador emitió un estado sin nombrar acá. No es información sobre el episodio: es una desincronización entre el backend y esta vista. Avisá para que se actualice el frontend.",
  badge: "default",
}

const VERDICT_OPTIONS: { value: string; label: string }[] = [
  { value: "delegacion_pasiva", label: "Delegación pasiva" },
  { value: "apropiacion_superficial", label: "Apropiación superficial" },
  { value: "apropiacion_reflexiva", label: "Apropiación reflexiva" },
  { value: "autonomo", label: "Autónomo (sin tutor)" },
]

function groupItems(items: ReviewQueueItem[]): { config: GroupConfig; items: ReviewQueueItem[] }[] {
  const grupos = GROUP_ORDER.map((config) => ({
    config,
    items: items.filter((i) => i.estado_juez === config.estado),
  }))
  const conocidos = new Set(GROUP_ORDER.map((g) => g.estado))
  // Dos cosas distintas que antes caian juntas:
  //   sin `estado_juez`        → el juez nunca corrio (infraestructura)
  //   con uno que no conozco   → desincronizacion backend/frontend de verdad
  const sinJuez = items.filter((i) => !i.estado_juez)
  const otros = items.filter((i) => i.estado_juez && !conocidos.has(i.estado_juez))
  if (sinJuez.length > 0) grupos.push({ config: SIN_JUEZ_GROUP, items: sinJuez })
  if (otros.length > 0) grupos.push({ config: OTROS_GROUP, items: otros })
  return grupos.filter((g) => g.items.length > 0)
}

// HU-068 (A4): el motivo sin el codigo tecnico del juez. Los motivos vienen
// como `juez_<version>_<estado>: <detalle>`. Los codigos cuyo detalle es un
// error tecnico (excepcion, JSON) se cambian por una frase; el resto muestra
// el detalle, que ya esta en castellano.
const MOTIVO_POR_CODIGO: Record<string, string> = {
  error_gateway: "No se pudo consultar al modelo de IA: el servicio respondio con un error.",
  error_parseo: "El modelo respondio algo que no se pudo leer como una lectura del episodio.",
  proveedor_no_disponible: "No habia un modelo de IA real conectado cuando se clasifico.",
}

function motivoLegible(motivo: string | null): string {
  if (!motivo) return "Sin motivo registrado."
  const m = /^juez_[a-z0-9_]*?(error_gateway|error_parseo|proveedor_no_disponible)?:\s*(.*)$/s.exec(
    motivo,
  )
  if (m) {
    const codigo = m[1]
    if (codigo && MOTIVO_POR_CODIGO[codigo]) return MOTIVO_POR_CODIGO[codigo]
    const detalle = (m[2] ?? "").trim()
    return detalle || "El juez no dejo una descripcion del motivo."
  }
  if (/^juez_[a-z0-9_]+$/.test(motivo)) return "El juez no dejo una descripcion del motivo."
  return motivo
}

// dd/mm hh:mm en hora de Argentina (la de la comision).
function fechaCorta(iso: string | null | undefined): string | null {
  if (!iso) return null
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return null
  return d.toLocaleString("es-AR", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
    timeZone: "America/Argentina/Buenos_Aires",
  })
}

interface ContextoFila {
  resumen: Map<string, EpisodeResumen>
  nombres: Map<string, string>
}

// Una llamada de resumen y una de perfiles por comision de la cola. Si alguna
// falla, la fila cae al dato que haya (el UUID sigue visible).
async function cargarContexto(
  items: ReviewQueueItem[],
  getToken: TokenGetter,
): Promise<ContextoFila> {
  const porComision = new Map<string, string[]>()
  for (const i of items) {
    const ids = porComision.get(i.comision_id) ?? []
    ids.push(i.episode_id)
    porComision.set(i.comision_id, ids)
  }
  const resumen = new Map<string, EpisodeResumen>()
  const nombres = new Map<string, string>()
  await Promise.all(
    [...porComision.entries()].map(async ([comision, ids]) => {
      const [filas, perfiles] = await Promise.all([
        getEpisodesResumen(comision, ids, getToken).catch(() => []),
        listStudentProfiles(comision, getToken).catch(() => []),
      ])
      for (const f of Array.isArray(filas) ? filas : []) resumen.set(f.episode_id, f)
      for (const p of Array.isArray(perfiles) ? perfiles : []) {
        if (p.full_name) nombres.set(p.student_pseudonym, p.full_name)
      }
    }),
  )
  return { resumen, nombres }
}

// Errores de dominio de `submitReview`: `throwIfNotOk` (lib/api.ts) adjunta
// `status` y `detail` al Error. 400 → `detail` es un string (mensaje del
// dominio, ya legible). 409 → `detail` es `{message, retryable}`; el mensaje
// que ve el docente NO es el técnico del backend, es el que distingue las dos
// acciones posibles (reintentar vs. leer la decisión ajena).
function mensajeDeError(err: unknown): string {
  const e = err as { status?: number; detail?: unknown }
  if (e.status === 409 && e.detail && typeof e.detail === "object") {
    const detail = e.detail as { retryable?: boolean }
    return detail.retryable
      ? "El sistema reclasificó este episodio mientras decidías. Tu decisión sigue siendo válida: reintentá."
      : "Otro docente ya decidió sobre este episodio. Leé su decisión antes de insistir."
  }
  if (e.status === 400 && typeof e.detail === "string") {
    return e.detail
  }
  return String(err)
}

export function RevisionColaView({ comisionId, getToken }: Props) {
  const [items, setItems] = useState<ReviewQueueItem[] | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [expandedId, setExpandedId] = useState<string | null>(null)

  const [contexto, setContexto] = useState<ContextoFila>({
    resumen: new Map(),
    nombres: new Map(),
  })

  const fetchQueue = useCallback(() => getReviewQueue(comisionId, getToken), [comisionId, getToken])

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError(null)
    fetchQueue()
      .then((res) => {
        if (cancelled) return
        setItems(res.items)
        cargarContexto(res.items, getToken).then((ctx) => {
          if (!cancelled) setContexto(ctx)
        })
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
  }, [fetchQueue, getToken])

  const handleReviewed = (episodeId: string) => {
    setItems((prev) => prev?.filter((i) => i.episode_id !== episodeId) ?? prev)
    setExpandedId(null)
  }

  const grupos = items ? groupItems(items) : []

  return (
    <PageContainer
      title="Cola de revisión"
      description="Episodios que el clasificador no pudo resolver solo. En cada uno decidís qué etiqueta de apropiación le corresponde, después de mirar su traza; esa decisión pasa a ser la del episodio."
      eyebrow="Inicio · Cola de revisión"
      helpContent={helpContent.revisionCola}
    >
      {loading && <StateMessage variant="loading" title="Cargando la cola…" />}

      {!loading && error && (
        <StateMessage variant="error" title="No pudimos cargar la cola" description={error} />
      )}

      {!loading && !error && items && items.length === 0 && (
        <StateMessage
          variant="empty"
          title="No hay episodios retenidos en este momento."
          description="Puede ser que ya se revisó todo, o que el clasificador dejó de marcar episodios. La cola no distingue las dos cosas por sí sola."
        />
      )}

      {!loading && !error && items && items.length > 0 && (
        <div className="space-y-6" data-testid="revision-cola-grupos">
          {grupos.map(({ config, items: grupoItems }) => (
            <section key={config.estado} data-testid={`review-group-${config.estado}`}>
              <div className="flex items-baseline gap-2 mb-2">
                <Badge variant={config.badge}>{grupoItems.length}</Badge>
                <h2 className="text-sm font-semibold text-ink">{config.titulo}</h2>
              </div>
              <p className="text-xs text-muted mb-3">{config.descripcion}</p>
              <ul className="divide-y divide-border border border-border rounded-lg bg-surface">
                {grupoItems.map((item) => (
                  <ReviewRow
                    key={item.episode_id}
                    item={item}
                    expanded={expandedId === item.episode_id}
                    onToggle={() =>
                      setExpandedId((prev) => (prev === item.episode_id ? null : item.episode_id))
                    }
                    onReviewed={() => handleReviewed(item.episode_id)}
                    getToken={getToken}
                    decidible={config.decidible !== false}
                    resumen={contexto.resumen.get(item.episode_id)}
                    nombres={contexto.nombres}
                  />
                ))}
              </ul>
            </section>
          ))}
        </div>
      )}
    </PageContainer>
  )
}

interface ReviewRowProps {
  item: ReviewQueueItem
  expanded: boolean
  onToggle: () => void
  onReviewed: () => void
  getToken: TokenGetter
  decidible: boolean
  resumen: EpisodeResumen | undefined
  nombres: Map<string, string>
}

function ReviewRow({
  item,
  expanded,
  onToggle,
  onReviewed,
  getToken,
  decidible,
  resumen,
  nombres,
}: ReviewRowProps) {
  const [verdict, setVerdict] = useState("")
  const [reason, setReason] = useState("")
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState<string | null>(null)
  const fecha = fechaCorta(item.classified_at ?? resumen?.opened_at)

  const handleSubmit = async () => {
    setSubmitting(true)
    setSubmitError(null)
    try {
      await submitReview(item.episode_id, { verdict, reason }, getToken)
      onReviewed()
    } catch (e) {
      setSubmitError(mensajeDeError(e))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <li data-testid={`review-row-${item.episode_id}`} className="p-3">
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div className="min-w-0">
          <div className="flex flex-wrap items-baseline gap-x-2 text-sm text-ink">
            <span className="font-semibold">
              {resumen ? studentShortLabel(resumen.student_pseudonym, nombres) : "Alumno"}
            </span>
            {resumen?.ejercicio_titulo && <span>· {resumen.ejercicio_titulo}</span>}
            {resumen?.tarea_titulo && (
              <span className="text-xs text-muted">({resumen.tarea_titulo})</span>
            )}
            {fecha && <span className="text-xs text-muted tabular-nums">· {fecha}</span>}
          </div>
          <div className="text-xs text-muted mt-0.5">{motivoLegible(item.needs_review_reason)}</div>
          <div className="font-mono text-[11px] text-muted-soft break-all mt-0.5">
            {item.episode_id}
          </div>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <Link
            to="/episode-n-level"
            search={{ episodeId: item.episode_id }}
            className="text-xs text-muted hover:text-ink hover:underline"
          >
            Ver traza →
          </Link>
          <button
            type="button"
            onClick={onToggle}
            disabled={!decidible}
            title={
              decidible
                ? undefined
                : "No hay veredicto que revisar: el juez no llego a correr sobre este episodio"
            }
            className="press-shrink inline-flex items-center rounded-md border border-border bg-surface-alt px-3 py-1.5 text-xs font-medium text-ink transition-colors enabled:hover:bg-border-soft disabled:cursor-not-allowed disabled:opacity-40"
          >
            {!decidible ? "Sin veredicto" : expanded ? "Cerrar" : "Decidir"}
          </button>
        </div>
      </div>

      {expanded && (
        <div className="mt-3 rounded-md border border-border-soft bg-surface-alt p-3 space-y-3">
          <div className="rounded-md border border-warning/30 bg-warning-soft p-2.5 text-xs text-warning">
            Tu decisión reemplaza la etiqueta oficial del sistema: queda como la etiqueta vigente
            del episodio, la que se cita en la tesis. No se registra al lado.
          </div>

          <div>
            <label
              htmlFor={`verdict-${item.episode_id}`}
              className="block text-xs font-medium text-ink mb-1"
            >
              Veredicto
            </label>
            <select
              id={`verdict-${item.episode_id}`}
              value={verdict}
              onChange={(e) => setVerdict(e.target.value)}
              className="w-full border border-border rounded px-2.5 py-1.5 text-sm text-ink bg-surface focus:outline-none focus:ring-1 focus:ring-ink"
            >
              <option value="">Elegí un veredicto…</option>
              {VERDICT_OPTIONS.map((o) => (
                <option key={o.value} value={o.value}>
                  {o.label}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label
              htmlFor={`reason-${item.episode_id}`}
              className="block text-xs font-medium text-ink mb-1"
            >
              Motivo
            </label>
            <textarea
              id={`reason-${item.episode_id}`}
              rows={3}
              maxLength={2000}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="Por qué esta decisión…"
              className="w-full border border-border rounded px-2.5 py-1.5 text-sm text-ink bg-surface focus:outline-none focus:ring-1 focus:ring-ink resize-none"
            />
          </div>

          {submitError && <p className="text-xs text-danger">{submitError}</p>}

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleSubmit}
              disabled={!verdict || !reason.trim() || submitting}
              className="press-shrink inline-flex items-center rounded-md bg-accent-brand px-3 py-1.5 text-xs font-medium text-white hover:bg-accent-brand-deep disabled:cursor-not-allowed disabled:opacity-50 transition-colors"
            >
              {submitting ? "Confirmando…" : "Confirmar decisión"}
            </button>
            <button
              type="button"
              onClick={onToggle}
              disabled={submitting}
              className="press-shrink inline-flex items-center rounded-md px-3 py-1.5 text-xs font-medium text-muted hover:text-ink transition-colors"
            >
              Cancelar
            </button>
          </div>
        </div>
      )}
    </li>
  )
}
