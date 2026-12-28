/**
 * Vista de Correcciones — el docente ve y corrige entregas de los estudiantes.
 *
 * Layout:
 *   - EntregasListView: tabla de entregas filtrada por comision + estado.
 *     Columnas: estudiante (pseudonimo), TP, estado, submitted_at.
 *     Click en fila → drill-down a GradingFormView.
 *
 *   - GradingFormView: drill-down desde una entrega. Muestra:
 *     - Estado actual de ejercicios (lista ordenada con episode_id links).
 *     - Formulario de rubrica con campos: nota_final (0-10), feedback_general,
 *       criterios opcionales (puntaje + comentario).
 *     - Boton "Calificar" → POST /api/v1/entregas/{id}/calificar.
 *     - Boton "Devolver" (visible si ya fue calificada) → POST .../return.
 */
import { Modal, PageContainer, useConfirm } from "@platform/ui"
import { Link } from "@tanstack/react-router"
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  FileCheck,
  Layers,
  SkipForward,
  Sparkles,
} from "lucide-react"
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react"
import { AvisoPresencia } from "../components/AvisoPresencia"
import { ChipVeredicto } from "../components/ChipVeredicto"
import { CorreccionIAPanel } from "../components/CorreccionIAPanel"
import { CorregirTodoIA } from "../components/CorregirTodoIA"
import { ResumenCorreccionIA } from "../components/ResumenCorreccionIA"
import {
  type ColaCorreccionIA,
  MENSAJE_SIN_CUOTA,
  type TrabajoIA,
  sinTerminar,
  useColaCorreccionIA,
} from "../hooks/useColaCorreccionIA"
import { usePresenciaCorreccion } from "../hooks/usePresenciaCorreccion"
import { useStudentProfiles } from "../hooks/useStudentProfiles"
import {
  type ArtefactoEjercicio,
  type CorreccionIA,
  listarCorreccionesIA,
  pedirCorreccionIA,
  proponerDevolucion,
} from "../lib/api"
import {
  type Calificacion,
  type CalificacionCriterio,
  type EjercicioEstado,
  type EntregaDocente,
  type StudentEpisode,
  type TareaPractica,
  type TpEjercicio,
  entregasDocenteApi,
  extractFinalCode,
  getEpisodeEvents,
  getStudentEpisodes,
  tpEjerciciosApi,
} from "../lib/api"
import { estaAprobada } from "../utils/aprobacion"
import {
  type CalificacionVigente,
  choqueDe,
  esNotaViejaDeReentrega,
  haceCuanto,
  quienCalifico,
} from "../utils/choqueCalificacion"
import {
  completarCriteriosDesdeCorrecciones,
  ejerciciosParaResumen,
  sugerirComentariosDesdeCorrecciones,
  sugerirPuntajesDesdeCorrecciones,
} from "../utils/correccionIA"
import { studentShortLabel } from "../utils/docenteLabels"
import {
  type DetallePruebas,
  type PastillaPruebas,
  etiquetaEstadoEjercicio,
  pruebasDeEjercicio,
} from "../utils/estadoEjercicio"
import { estadoEntrega } from "../utils/estadoEntrega"
import { helpContent } from "../utils/helpContent"
import { type Veredicto, veredictoDe } from "../utils/veredicto"
import { ListaSecciones, type QueueItem } from "./correcciones/ListaSecciones"

const TONO_PRUEBAS = {
  ok: "text-success",
  mal: "text-danger",
  neutro: "text-body",
} as const

// Pastilla «x de y pruebas» de un ejercicio. Verificada por el servidor: verde
// o rojo, con tilde. Declarada por el navegador del alumno: neutra, con borde
// punteado; no afirma ni verde ni rojo (ADR-066).
function PastillaDePruebas({ p }: { p: PastillaPruebas }) {
  if (p.origen === "declarado") {
    return (
      <span
        data-testid="pastilla-pruebas"
        data-origen="declarado"
        title={p.title}
        className="rounded-full border border-dashed border-border-strong bg-surface px-2 py-px text-[11px] font-medium text-body"
      >
        {p.texto}
      </span>
    )
  }
  return (
    <span
      data-testid="pastilla-pruebas"
      data-origen="verificado"
      data-tono={p.tono}
      title={p.title}
      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${
        p.tono === "ok" ? "bg-success-soft text-success" : "bg-danger-soft text-danger"
      }`}
    >
      <Check aria-hidden="true" className="h-[11px] w-[11px]" strokeWidth={3} />
      <span className="sr-only">Verificado por el servidor: </span>
      {p.texto}
    </span>
  )
}

// Los dos conteos de un ejercicio abierto. Que difieran es normal: el alumno
// prueba con los casos públicos y el servidor corre también los ocultos.
function RecuadroPruebas({ d }: { d: DetallePruebas }) {
  return (
    <div
      data-testid="recuadro-pruebas"
      className="rounded-lg border border-border-soft bg-surface-alt px-3.5 py-3"
    >
      <h4 className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-muted">
        Pruebas
      </h4>
      <dl className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-4 gap-y-1.5 text-[13px]">
        <dt className="text-body">
          En el servidor
          {d.nota === null && (
            <small className="mt-px block text-xs text-muted">
              El código entregado, contra todos los casos (también los ocultos)
            </small>
          )}
        </dt>
        <dd
          className={`text-right font-mono tabular-nums ${
            d.servidor.tono === "neutro" ? "font-medium" : "font-semibold"
          } ${TONO_PRUEBAS[d.servidor.tono]}`}
        >
          {d.servidor.texto}
        </dd>
        {d.alumno !== null && (
          <>
            <dt className="text-body">
              En el navegador del alumno
              <small className="mt-px block text-xs text-muted">
                Su último «Probar», con los casos públicos
              </small>
            </dt>
            <dd className="text-right font-mono font-medium tabular-nums text-body">{d.alumno}</dd>
          </>
        )}
      </dl>
      {d.nota !== null && <p className="mt-2.5 text-xs leading-normal text-muted">{d.nota}</p>}
    </div>
  )
}

interface Props {
  comisionId: string
  getToken: () => Promise<string | null>
}

// HU-075 (C04b): los tres pasos de corregir una entrega.
const PASOS = ["La IA corrige", "Vos revisás", "Publicás"] as const

// ─── Tipos internos ────────────────────────────────────────────────────

type CorreccionesPageView =
  | { kind: "list" }
  | { kind: "grading"; entrega: EntregaDocente; tarea: TareaPractica | null }
  // Corrección en lote (F5): recorre una cola de entregas pendientes con
  // auto-avance tras cada calificación. La cola es un snapshot armado en el
  // cliente desde la lista ya filtrada (comisión + estado + búsqueda alumno).
  | { kind: "queue"; queue: QueueItem[] }

// ─── Componente principal ──────────────────────────────────────────────

export function CorreccionesView({ comisionId, getToken }: Props) {
  const [view, setView] = useState<CorreccionesPageView>({ kind: "list" })

  if (view.kind === "list") {
    return (
      <PageContainer
        title="Correcciones"
        description="Las entregas de la comisión, agrupadas por lo que tenés que hacer con cada una. Abrí una entrega para revisar el código del estudiante y aplicar la rúbrica."
        eyebrow="Inicio · Correcciones"
        helpContent={helpContent.correcciones}
      >
        <ListaSecciones
          comisionId={comisionId}
          getToken={getToken}
          onSelectEntrega={(entrega, tarea) => setView({ kind: "grading", entrega, tarea })}
          onStartBatch={(queue) => setView({ kind: "queue", queue })}
        />
      </PageContainer>
    )
  }

  if (view.kind === "queue") {
    return (
      <PageContainer
        title="Corregir en lote"
        description="Cola de corrección: calificá cada entrega pendiente y avanzá automáticamente a la siguiente sin volver a la lista."
        eyebrow="Inicio · Correcciones · Lote"
        helpContent={helpContent.correcciones}
        fullWidth
      >
        <BatchGradingView
          queue={view.queue}
          getToken={getToken}
          onExit={() => setView({ kind: "list" })}
        />
      </PageContainer>
    )
  }

  return (
    <PageContainer
      title="Corregir entrega"
      description="La IA corrige, vos revisás ejercicio por ejercicio y publicás la nota."
      eyebrow="Inicio · Correcciones · Detalle"
      helpContent={helpContent.correcciones}
      // HU-075 C14: corregir usa todo el ancho de la pantalla.
      fullWidth
    >
      <GradingFormView
        entrega={view.entrega}
        tarea={view.tarea}
        getToken={getToken}
        onBack={() => setView({ kind: "list" })}
        onUpdated={(updated) => setView({ kind: "grading", entrega: updated, tarea: view.tarea })}
      />
    </PageContainer>
  )
}

// Resuelve el titulo real de un ejercicio de la entrega contra la composicion
// de la TP (tp_ejercicios, ADR-047). Empareja por `ejercicio_id` (identidad
// estable): si el orden cambio, el feedback sigue apuntando al ejercicio
// correcto. Fallback a `orden` solo para entregas legacy sin `ejercicio_id`.
/** Que ejercicios se pidieron corregir: las marcas, o "todos" si no hay (devolucion total / legacy). */
function textoPedidos(estados: EjercicioEstado[]): string {
  const marcados = estados.filter((e) => e.reabierto_por_docente).map((e) => e.orden)
  if (marcados.length === 0) return "todos los ejercicios"
  return `ejercicio${marcados.length > 1 ? "s" : ""} ${marcados.sort((a, b) => a - b).join(", ")}`
}

function resolveTituloEjercicio(ej: EjercicioEstado, tpEjercicios: TpEjercicio[]): string | null {
  const match = ej.ejercicio_id
    ? tpEjercicios.find((t) => t.ejercicio_id === ej.ejercicio_id)
    : tpEjercicios.find((t) => t.orden === ej.orden)
  return match?.ejercicio.titulo ?? null
}

// ─── EjercicioCodigo (bloque de codigo del estudiante por episodio) ────
//
// El codigo del alumno de UN ejercicio, mostrado DENTRO de la tarjeta del
// ejercicio (F17): no es una card propia — es un bloque de codigo. La carga
// es lazy por `active` (la tarjeta abierta): asi con TPs de 14 ejercicios no
// pedimos los 14 episodios de una. Una vez cargado queda cacheado en `code`,
// asi cerrar/reabrir la tarjeta no re-pide.
interface EjercicioCodigoProps {
  resolvedEpisodeId: string | null
  orden: number
  // La tarjeta contenedora esta abierta → dispara la carga del codigo.
  active: boolean
  getToken: () => Promise<string | null>
  // Codigo ENTREGADO (artefacto hash-sellado) de este ejercicio, o `null` si no
  // hay. Gana sobre los eventos del episodio: un reintento vacio puede pisar el
  // `episode_id` y dejar los eventos sin codigo aunque lo entregado exista.
  codigoEntregado: string | null
  // El artefacto de la entrega ya se pidio (con o sin resultado). Hasta
  // entonces no se piden los eventos, para no mostrar el codigo equivocado.
  artefactoListo: boolean
}

function EjercicioCodigo({
  resolvedEpisodeId,
  orden,
  active,
  getToken,
  codigoEntregado,
  artefactoListo,
}: EjercicioCodigoProps) {
  const [code, setCode] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [fetchError, setFetchError] = useState<string | null>(null)
  // Guarda de "ya pedido" en un ref y NO en el estado de render. Es la unica
  // forma de cortar el ciclo sin pelearse con `useExhaustiveDependencies`: un
  // ref no es dependencia reactiva, asi que leerlo no obliga a declararlo.
  const pedido = useRef<string | null>(null)

  useEffect(() => {
    if (!active || !artefactoListo || codigoEntregado !== null) return
    if (!resolvedEpisodeId || pedido.current === resolvedEpisodeId) return
    pedido.current = resolvedEpisodeId
    let cancelled = false
    setLoading(true)
    setFetchError(null)
    getEpisodeEvents(resolvedEpisodeId, getToken)
      .then((ep) => {
        // `ep.events ?? []`: defensivo ante respuestas sin `events` (evita que
        // `extractFinalCode` tire sobre un undefined).
        if (!cancelled) setCode(extractFinalCode(ep.events ?? []) ?? "// Sin código registrado")
      })
      .catch((e) => {
        if (!cancelled) setFetchError(String(e))
        // Se libera la guarda: un fallo de red tiene que poder reintentarse al
        // cerrar y reabrir la tarjeta. El exito si queda cacheado — es lo que
        // evita re-pedir los eventos cada vez que el docente despliega.
        pedido.current = null
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
    // POR QUE la guarda va en un ref y no en `code`/`loading`:
    //
    // Antes las deps eran `[active, resolvedEpisodeId, code, loading, getToken]` y
    // la guarda leia `code`/`loading`. El efecto llamaba `setLoading(true)` ->
    // cambiaba `loading`, que estaba en deps -> React corria la LIMPIEZA del efecto
    // anterior -> `cancelled = true` -> y cuando la respuesta llegaba,
    // `if (!cancelled)` era falso y el resultado se descartaba. El efecto se
    // cancelaba a si mismo: el pedido salia, volvia 200 con los eventos completos,
    // y se tiraba. `loading` quedaba en `true` para siempre, asi que no aparecia ni
    // el codigo ni el "// Sin codigo registrado" — solo un spinner infinito.
    //
    // El codigo del alumno NO SE MOSTRO NUNCA en esta vista: con esas deps no podia
    // funcionar. Detectado el 2026-08-06 mirando la pestana Network (200, 8,7 kB de
    // eventos, con el `snapshot` completo) contra una pantalla vacia.
    //
    // Sacar las deps a secas deja `useExhaustiveDependencies` en rojo — que es
    // exactamente como nacio el bug: alguien agrego `code` y `loading` para callar
    // al linter. Por eso la guarda pasa a un ref, que no es dependencia reactiva.
    // `getToken` sale de `Route.useRouteContext()` y es estable.
  }, [active, resolvedEpisodeId, getToken, artefactoListo, codigoEntregado])

  const entregado = codigoEntregado !== null
  const mostrado = entregado ? codigoEntregado : code

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[10px] font-mono uppercase tracking-wider text-muted-soft">
          Código del alumno
          {mostrado !== null && (
            <span className="ml-2 normal-case" data-testid={`codigo-origen-${orden}`}>
              {entregado ? "· código entregado" : "· reconstruido de la sesión"}
            </span>
          )}
        </span>
        {resolvedEpisodeId && (
          <Link
            to="/episode-n-level"
            search={{ episodeId: resolvedEpisodeId }}
            className="text-xs font-medium text-accent-brand-deep hover:underline"
            data-testid={`ep-link-${orden}`}
          >
            Ver cómo trabajó →
          </Link>
        )}
      </div>

      {!resolvedEpisodeId && !entregado && (
        <p className="text-xs text-muted">Sin episodio asociado a este ejercicio.</p>
      )}

      {resolvedEpisodeId && !entregado && loading && (
        <div className="flex items-center justify-center py-6">
          <div
            className="inline-block w-4 h-4 border-2 border-t-transparent rounded-full motion-safe:animate-spin"
            style={{ borderColor: "var(--color-accent-brand)", borderTopColor: "transparent" }}
          />
        </div>
      )}

      {fetchError && <p className="text-xs text-danger">{fetchError}</p>}

      {mostrado !== null && !loading && (
        <pre className="rounded-md bg-surface-alt px-3 py-2.5 text-xs font-mono text-ink overflow-x-auto whitespace-pre max-h-80 overflow-y-auto">
          {mostrado}
        </pre>
      )}
    </div>
  )
}

// ─── Rubrica por criterio en la correccion (F4) ────────────────────────
//
// El backend acepta `detalle_criterios` tanto en el POST /calificar como en el
// PATCH /calificacion. El shape que espera el schema `CriterioCalificacion`
// (evaluation-service) es `{ criterio, puntaje, max_puntaje, comentario }`,
// que ahora coincide con `CalificacionCriterio` de `lib/api.ts` (HALLAZGO-B,
// QA 2026-09-24 — antes decia `{ nombre, puntaje, peso, comentario }` y esta
// vista lo esquivaba con tipos locales + un cast `as unknown as`).
//
// `DetalleCriterioPayload` sigue existiendo porque cumple un rol propio, no
// solo esquivar el desajuste: es el shape de ESCRITURA (lo que esta vista
// construye para el POST/PATCH), con `puntaje`/`max_puntaje` como `number`
// puro porque son valores recien calculados localmente. `CalificacionCriterio`
// es el shape de LECTURA de la respuesta del backend, donde esos campos
// pueden llegar como `string` (Pydantic serializa `Decimal` como string en
// modo JSON) — es mas laxo a proposito. `DetalleCriterioPayload` es
// estructuralmente asignable a `CalificacionCriterio` (number ⊆ number|string),
// asi que ya no hace falta castear al pasarlo al metodo tipado.
interface DetalleCriterioPayload {
  criterio: string
  puntaje: number
  max_puntaje: number
  comentario: string | null
}

// Body de calificacion con el shape correcto de criterios (para el PATCH local).
interface CalificacionBody {
  nota_final: number
  feedback_general: string
  detalle_criterios?: DetalleCriterioPayload[]
}

// Una fila de rubrica a calificar: aplana los criterios de cada ejercicio de la
// TP. `criterioLabel` es la identidad estable que se persiste como `criterio` y
// se usa para re-emparejar la calificacion guardada al re-editar. Si hay mas de
// un ejercicio con rubrica, se prefija con el titulo para desambiguar.
interface RubricaRow {
  key: string
  // Identidad del ejercicio dueño del criterio (F17): agrupa las filas por
  // ejercicio. `ejercicioId` es la identidad estable (ADR-047); `orden` el
  // fallback para emparejar contra `ejercicio_estados` legacy sin id.
  ejercicioId: string | null
  orden: number
  ejercicioTitulo: string
  nombre: string
  descripcion: string
  puntajeMax: number
  criterioLabel: string
}

function buildRubricaRows(tpEjercicios: TpEjercicio[]): RubricaRow[] {
  const conRubrica = tpEjercicios
    .slice()
    .sort((a, b) => a.orden - b.orden)
    .filter((t) => (t.ejercicio.rubrica?.criterios?.length ?? 0) > 0)
  const multi = conRubrica.length > 1
  const rows: RubricaRow[] = []
  for (const t of conRubrica) {
    const criterios = t.ejercicio.rubrica?.criterios ?? []
    criterios.forEach((c, i) => {
      rows.push({
        key: `${t.ejercicio_id}#${i}`,
        ejercicioId: t.ejercicio_id ?? null,
        orden: t.orden,
        ejercicioTitulo: t.ejercicio.titulo,
        nombre: c.nombre,
        descripcion: c.descripcion,
        puntajeMax: Number.parseFloat(c.puntaje_max) || 0,
        criterioLabel: multi ? `${t.ejercicio.titulo}: ${c.nombre}` : c.nombre,
      })
    })
  }
  return rows
}

// Una tarjeta de correccion por ejercicio (F17): unifica en un mismo bloque el
// codigo del alumno de ESE ejercicio (via `resolvedEpisodeId`) y sus criterios
// de rubrica (`rows`). El docente corrige un ejercicio de punta a punta sin
// scrollear entre codigo y rubrica desconectados.
interface EjercicioGrupo {
  // Clave estable para el estado de colapso local.
  id: string
  orden: number
  // Identidad estable del ejercicio (ADR-047), si se conoce: el artefacto se
  // empareja por ella y cae a `orden` solo si falta de algun lado.
  ejercicioId: string | null
  titulo: string
  // El alumno completo el ejercicio (dato de `ejercicio_estados`).
  completado: boolean
  // «Completado», «Pendiente» o (sin conteo de pruebas) la etiqueta de HU-063.
  etiquetaEstado: string
  // Pastilla y recuadro de pruebas, con su origen (ADR-066). `null` si no hay
  // ningún conteo.
  pruebas: { pastilla: PastillaPruebas; detalle: DetallePruebas } | null
  resolvedEpisodeId: string | null
  rows: RubricaRow[]
}

// Artefacto entregado de un ejercicio: por `ejercicio_id` cuando ambos lados lo
// tienen (sobrevive a que la TP se reordene), y por `orden` en otro caso.
function buscarArtefacto(
  artefactos: ArtefactoEjercicio[],
  grupo: { ejercicioId: string | null; orden: number },
): ArtefactoEjercicio | undefined {
  if (grupo.ejercicioId) {
    const porId = artefactos.find((a) => a.ejercicio_id === grupo.ejercicioId)
    if (porId) return porId
  }
  return artefactos.find((a) => a.orden === grupo.orden && (!a.ejercicio_id || !grupo.ejercicioId))
}

// Clave de agrupamiento de un ejercicio: su identidad estable si la tiene
// (ADR-047), o su `orden` como fallback (misma logica que resolveTituloEjercicio).
function grupoKey(ejercicioId: string | null, orden: number): string {
  return ejercicioId ?? `orden:${orden}`
}

interface Subtotal {
  sumP: number
  sumMax: number
  filled: number
  corregido: boolean
}

// Subtotal de un ejercicio: suma de puntos asignados sobre suma de maximos.
// `filled` = cuantos criterios tienen un valor cargado (para mostrar "—" cuando
// no se empezo). `corregido` = todos los criterios tienen un puntaje valido
// (0..max) → alimenta el contador de progreso.
function subtotalDe(rows: RubricaRow[], scores: Record<string, string>): Subtotal {
  let sumP = 0
  let sumMax = 0
  let filled = 0
  let allValid = rows.length > 0
  for (const r of rows) {
    sumMax += r.puntajeMax
    const raw = (scores[r.key] ?? "").trim()
    if (raw === "") {
      allValid = false
      continue
    }
    const v = Number.parseFloat(raw)
    if (Number.isNaN(v) || v < 0 || v > r.puntajeMax) {
      allValid = false
      continue
    }
    sumP += v
    filled += 1
  }
  return { sumP, sumMax, filled, corregido: rows.length > 0 && allValid }
}

// Empareja una calificacion guardada a las filas de rubrica actuales para
// pre-llenar los inputs. Primero por `criterioLabel` (identidad estable), luego
// por `nombre` como fallback si la rubrica cambio desde que se califico.
function mapSavedToInputs(
  rows: RubricaRow[],
  saved: CalificacionCriterio[],
): { scores: Record<string, string>; comments: Record<string, string> } {
  const scores: Record<string, string> = {}
  const comments: Record<string, string> = {}
  for (const row of rows) {
    const match =
      saved.find((s) => s.criterio === row.criterioLabel) ??
      saved.find((s) => s.criterio === row.nombre)
    if (match) {
      scores[row.key] = String(match.puntaje)
      comments[row.key] = match.comentario ?? ""
    }
  }
  return { scores, comments }
}

// Serializa las filas al shape que espera el backend. Solo viajan los criterios
// con un puntaje escrito: un casillero vacio no se manda (antes se guardaba como
// 0 y el alumno veia criterios en 0 que el docente nunca puso, F13 de HU-014).
// Un "0" escrito si viaja, como 0. Sin ninguno escrito devuelve [].
function serializeCriterios(
  rows: RubricaRow[],
  scores: Record<string, string>,
  comments: Record<string, string>,
): DetalleCriterioPayload[] {
  return rows
    .filter((row) => (scores[row.key] ?? "").trim() !== "")
    .map((row) => ({
      criterio: row.criterioLabel,
      puntaje: Number.parseFloat((scores[row.key] ?? "").trim()),
      max_puntaje: row.puntajeMax,
      comentario: (comments[row.key] ?? "").trim() || null,
    }))
}

// Nota total sugerida desde los criterios: proporcion del puntaje asignado sobre
// el maximo posible, escalada a 0-10 y redondeada a 0.5 (el step del input). El
// docente sigue gobernando la nota — esto solo la sugiere.
//
// Solo cuentan los criterios completados (HU-016): la suma de los puntajes
// escritos sobre la suma de los maximos de ESOS criterios. Un vacio no es 0,
// igual que en lo que se guarda (`serializeCriterios`); contarlo como 0
// sugeria un 3.3 con un solo criterio corregido al maximo. Un valor fuera de
// rango tampoco cuenta (lo frena `validateCriterios` al publicar). Sin ningun
// criterio completado no hay sugerencia (null).
function suggestNota(rows: RubricaRow[], scores: Record<string, string>): number | null {
  let sumP = 0
  let sumMax = 0
  for (const r of rows) {
    const raw = (scores[r.key] ?? "").trim()
    if (raw === "") continue
    const v = Number.parseFloat(raw)
    if (Number.isNaN(v) || v < 0 || v > r.puntajeMax) continue
    sumP += v
    sumMax += r.puntajeMax
  }
  if (sumMax <= 0) return null
  const clamped = Math.max(0, Math.min(10, (sumP / sumMax) * 10))
  return Math.round(clamped * 2) / 2
}

// Valida los puntajes ingresados: cada valor no-vacio debe ser numerico y estar
// entre 0 y el maximo del criterio. Un criterio con comentario y sin puntaje
// tampoco pasa (HU-016): `serializeCriterios` no manda los criterios vacios, asi
// que ese comentario se perderia en silencio. Devuelve el mensaje de error o null.
function validateCriterios(
  rows: RubricaRow[],
  scores: Record<string, string>,
  comments: Record<string, string>,
): string | null {
  for (const row of rows) {
    const raw = (scores[row.key] ?? "").trim()
    if (raw === "") {
      if ((comments[row.key] ?? "").trim() !== "") {
        return `Falta el puntaje de "${row.nombre}": tiene un comentario pero no un puntaje. Ponele un puntaje o borra el comentario.`
      }
      continue
    }
    const v = Number.parseFloat(raw)
    if (Number.isNaN(v) || v < 0 || v > row.puntajeMax) {
      return `El puntaje de "${row.nombre}" debe estar entre 0 y ${row.puntajeMax}.`
    }
  }
  return null
}

// ─── BatchGradingView (F5 · corrección en lote con auto-avance) ────────
//
// Recorre una cola (snapshot) de entregas pendientes reusando `GradingFormView`.
// El auto-avance ocurre vía `onUpdated`: cuando el form califica con éxito, el
// padre incrementa el contador y pasa a la siguiente entrega. "Saltar" avanza
// sin calificar; "Salir de la cola" vuelve a la lista. Al terminar, muestra el
// estado de éxito con cuántas entregas se corrigieron.
//
// Bordes cubiertos:
//   - Cola vacía → empty state (defensivo; el botón que la abre ya se oculta si
//     no hay pendientes).
//   - Error al guardar → `GradingFormView` no llama `onUpdated`, así que NO se
//     avanza y el error queda visible en el form.
//   - Entrega ya calificada → `GradingFormView` en modo cola arranca editable
//     (re-corregir permitido, NB-4).

interface PreviaLote {
  entregas: number
  ejercicios: number
  /** `null` si ninguna vista previa respondio: se muestra "sin dato". */
  cuota: number | null
}

/** "Esta entrega: lista" / "Siguiente: corrigiendo 1 de 4". */
function EstadoEntregaLote({ rotulo, trabajos }: { rotulo: string; trabajos: TrabajoIA[] }) {
  const total = trabajos.length
  const listos = trabajos.filter((t) => !sinTerminar(t)).length
  const texto =
    total === 0
      ? `${rotulo}: en espera`
      : listos === total
        ? `${rotulo}: lista`
        : `${rotulo}: corrigiendo ${listos} de ${total}`
  const tono =
    total > 0 && listos === total
      ? "bg-success-soft text-success"
      : total === 0
        ? "border border-border-soft bg-surface-alt text-neutral"
        : "bg-accent-brand-soft text-accent-brand-deep"
  return <span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${tono}`}>{texto}</span>
}

interface BatchGradingViewProps {
  queue: QueueItem[]
  getToken: () => Promise<string | null>
  onExit: () => void
}

function BatchGradingView({ queue, getToken, onExit }: BatchGradingViewProps) {
  const total = queue.length
  // Posición en la cola (0-based). `gradedCount` cuenta sólo las que se
  // calificaron con éxito (no las saltadas), para el resumen final.
  const [index, setIndex] = useState(0)
  const [gradedCount, setGradedCount] = useState(0)

  const advance = () => setIndex((i) => i + 1)
  const handleGraded = () => {
    setGradedCount((c) => c + 1)
    advance()
  }

  // -- Corregir con IA cada entrega (change corregir-todo-ia, D5) ----------
  // Una cola para todo el lote: las correcciones de una entrega siguen
  // corriendo aunque el docente pase a la siguiente.
  const cola = useColaCorreccionIA(getToken)
  const { encolar, descartarEsperando, reiniciarCuota, cuotaAgotada, trabajos } = cola
  const [iaAuto, setIaAuto] = useState(false)
  const [previaLote, setPreviaLote] = useState<PreviaLote | null>(null)
  const [calculandoLote, setCalculandoLote] = useState(false)
  const [avisoCuota, setAvisoCuota] = useState(false)
  // Entregas ya encoladas por el modo automatico: cada una se encola una vez.
  const encoladasRef = useRef(new Set<string>())

  useEffect(() => {
    if (!iaAuto) return
    if (cuotaAgotada) {
      setIaAuto(false)
      setAvisoCuota(true)
      return
    }
    const actual = queue[index]?.entrega
    if (!actual) return
    const sig = queue[index + 1]?.entrega
    // Nunca trabajos esperando de mas de dos entregas: si el docente salteo
    // rapido, lo que no salio de las que dejo atras no sale.
    descartarEsperando(sig ? [actual.id, sig.id] : [actual.id])
    // Solo los ejercicios que la cola no tiene ya (o que quedaron sin cuota):
    // al volver a prender, lo que ya salio no se manda otra vez.
    const faltan = (e: EntregaDocente) =>
      e.ejercicio_estados
        .map((x) => x.orden)
        .filter(
          (o) =>
            !trabajos.some(
              (t) => t.entregaId === e.id && t.orden === o && t.estado !== "sin_cuota",
            ),
        )
    if (!encoladasRef.current.has(actual.id)) {
      encoladasRef.current.add(actual.id)
      encolar(actual.id, faltan(actual))
      return
    }
    // La siguiente entra recien cuando de la actual ya salio todo.
    const actualEspera = trabajos.some((t) => t.entregaId === actual.id && t.estado === "esperando")
    if (!actualEspera && sig && !encoladasRef.current.has(sig.id)) {
      encoladasRef.current.add(sig.id)
      encolar(sig.id, faltan(sig))
    }
  }, [iaAuto, index, queue, cuotaAgotada, trabajos, encolar, descartarEsperando])

  async function abrirPreviaLote() {
    setCalculandoLote(true)
    try {
      const restantes = queue.slice(index).map((q) => q.entrega)
      const ejercicios = restantes.reduce((n, e) => n + e.ejercicio_estados.length, 0)
      // La cuota sale de la vista previa de algun ejercicio (no gasta). Se
      // prueban los primeros hasta que uno responda; si ninguno, "sin dato".
      let cuota: number | null = null
      const candidatos = restantes
        .flatMap((e) => e.ejercicio_estados.map((ej) => [e.id, ej.orden] as const))
        .slice(0, 5)
      for (const [entregaId, orden] of candidatos) {
        try {
          const r = await pedirCorreccionIA(entregaId, orden, false, getToken)
          if (!("estado" in r)) {
            cuota = r.cuota_restante
            break
          }
        } catch {
          // siguiente candidato
        }
      }
      setPreviaLote({ entregas: restantes.length, ejercicios, cuota })
    } finally {
      setCalculandoLote(false)
    }
  }

  function prenderIA() {
    setPreviaLote(null)
    setAvisoCuota(false)
    reiniciarCuota()
    // Apagar (o un 429) descarta lo que esperaba. Sin olvidar que estas
    // entregas ya se encolaron, al prender de nuevo esos ejercicios no salian
    // nunca. `faltan` evita repetir lo que ya salio.
    encoladasRef.current.clear()
    setIaAuto(true)
  }

  function apagarIA() {
    setIaAuto(false)
    // Lo que ya salio sigue en el servidor; lo que esperaba, no sale.
    descartarEsperando([])
  }

  // Cola vacía (defensivo).
  if (total === 0) {
    return (
      <div
        className="rounded-2xl border border-dashed border-border bg-surface p-10 text-center animate-fade-in-up"
        data-testid="batch-empty"
      >
        <div className="inline-flex items-center justify-center rounded-full bg-surface-alt p-4 mb-4">
          <FileCheck className="h-7 w-7 text-muted" />
        </div>
        <p className="text-sm text-muted leading-relaxed max-w-md mx-auto">
          No hay entregas pendientes para corregir en lote.
        </p>
        <button
          type="button"
          onClick={onExit}
          className="press-shrink mt-5 inline-flex items-center gap-1.5 rounded-md border border-border bg-surface px-4 py-2 text-sm font-medium text-ink hover:bg-surface-alt transition-colors"
        >
          <ChevronLeft className="h-3.5 w-3.5" />
          Volver a entregas
        </button>
      </div>
    )
  }

  // Cola terminada → estado de éxito.
  if (index >= total) {
    return (
      <div
        className="rounded-2xl border border-success/30 bg-success-soft p-10 text-center animate-fade-in-up"
        data-testid="batch-done"
      >
        <div className="inline-flex items-center justify-center rounded-full bg-success/15 p-4 mb-4">
          <CheckCircle2 className="h-8 w-8 text-success" />
        </div>
        <h3 className="text-base font-semibold text-ink mb-1">Cola terminada</h3>
        <p className="text-sm text-muted leading-relaxed max-w-md mx-auto">
          {gradedCount === 0
            ? "No calificaste ninguna entrega en esta cola."
            : `Corregiste ${gradedCount} ${gradedCount === 1 ? "entrega" : "entregas"} de ${total}.`}
        </p>
        <button
          type="button"
          onClick={onExit}
          data-testid="batch-done-back"
          className="press-shrink mt-5 inline-flex items-center gap-1.5 rounded-md border border-border bg-surface px-4 py-2 text-sm font-medium text-ink hover:bg-surface-alt transition-colors"
        >
          <ChevronLeft className="h-3.5 w-3.5" />
          Volver a entregas
        </button>
      </div>
    )
  }

  const current = queue[index]
  if (!current) return null
  // Progreso: posición 1-based y porcentaje de avance sobre el total.
  const position = index + 1
  const pct = Math.round((index / total) * 100)

  return (
    <div className="space-y-5" data-testid="batch-grading-view">
      {/* Cabecera de progreso: contador "X de N" + barra + calificadas. */}
      <div className="rounded-xl border border-border bg-surface p-4 shadow-[0_1px_2px_0_rgba(0,0,0,0.04)] animate-fade-in-up">
        <div className="flex items-center justify-between gap-3 flex-wrap mb-2.5">
          <div className="flex items-center gap-2">
            <Layers className="h-4 w-4 text-accent-brand" aria-hidden="true" />
            <span className="text-sm font-semibold text-ink">Corrección en lote</span>
          </div>
          <span className="text-xs text-muted tabular-nums" data-testid="batch-progress-counter">
            Entrega <span className="font-mono text-ink">{position}</span> de{" "}
            <span className="font-mono text-ink">{total}</span>
            {gradedCount > 0 && (
              <span className="ml-2 text-success">· {gradedCount} calificadas</span>
            )}
          </span>
        </div>
        {/* Barra decorativa: el progreso lo anuncia el contador textual de
            arriba ("Entrega X de N"), por eso la barra va aria-hidden. */}
        <div
          aria-hidden="true"
          className="h-1.5 w-full overflow-hidden rounded-full bg-surface-alt"
        >
          <div
            className="h-full rounded-full transition-[width] duration-300"
            style={{ width: `${pct}%`, backgroundColor: "var(--color-accent-brand)" }}
          />
        </div>

        {/* Corregir con IA cada entrega (change corregir-todo-ia, D5). */}
        <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2">
          <button
            type="button"
            role="switch"
            aria-checked={iaAuto}
            data-testid="lote-ia-switch"
            disabled={calculandoLote}
            onClick={() => (iaAuto ? apagarIA() : void abrirPreviaLote())}
            className="inline-flex items-center gap-2 text-[13px] text-ink disabled:opacity-60"
          >
            <span
              aria-hidden="true"
              className={`relative h-5 w-[34px] shrink-0 rounded-full transition-colors ${
                iaAuto ? "bg-accent-brand" : "bg-border-strong"
              }`}
            >
              <span
                className={`absolute top-0.5 h-4 w-4 rounded-full bg-white transition-[left] ${
                  iaAuto ? "left-[16px]" : "left-0.5"
                }`}
              />
            </span>
            {calculandoLote ? "Calculando…" : "Corregir con IA cada entrega"}
          </button>
          {iaAuto && (
            <span className="flex flex-wrap gap-2" data-testid="lote-ia-estado">
              <EstadoEntregaLote
                rotulo="Esta entrega"
                trabajos={trabajos.filter((t) => t.entregaId === current.entrega.id)}
              />
              {queue[index + 1] && (
                <EstadoEntregaLote
                  rotulo="Siguiente"
                  trabajos={trabajos.filter((t) => t.entregaId === queue[index + 1]?.entrega.id)}
                />
              )}
            </span>
          )}
        </div>
        {avisoCuota && (
          <p
            className="mt-3 flex items-start gap-2 rounded-md bg-danger-soft px-3 py-2.5 text-[13px] text-body"
            data-testid="lote-ia-sin-cuota"
          >
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-danger" aria-hidden="true" />
            {MENSAJE_SIN_CUOTA} Apagamos la corrección automática; lo que ya estaba corrigiéndose
            sigue. Podés seguir calificando a mano.
          </p>
        )}
      </div>

      {previaLote && (
        <Modal
          isOpen={true}
          onClose={() => setPreviaLote(null)}
          title="Corregir con IA cada entrega"
          size="sm"
        >
          <div data-testid="lote-ia-previa" className="space-y-3 text-sm">
            <p className="text-body">
              La IA va a corregir cada entrega de la cola cuando llegues a ella, y la siguiente
              mientras revisás. No escribe ninguna nota: la ponés vos.
            </p>
            <dl className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-1 rounded-md bg-surface-alt px-3 py-2.5 text-[13px]">
              <dt>Entregas en la cola</dt>
              <dd className="text-right font-semibold tabular-nums text-ink">
                {previaLote.entregas}
              </dd>
              <dt>Ejercicios a corregir (como máximo)</dt>
              <dd
                className="text-right font-semibold tabular-nums text-ink"
                data-testid="lote-ia-ejercicios"
              >
                {previaLote.ejercicios}
              </dd>
              <dt>Te quedan hoy</dt>
              <dd
                className="text-right font-semibold tabular-nums text-ink"
                data-testid="lote-ia-cuota"
              >
                {previaLote.cuota ?? "sin dato"}
              </dd>
            </dl>
            {previaLote.cuota !== null && previaLote.cuota < previaLote.ejercicios && (
              <p className="flex items-start gap-2 rounded-md bg-warning-soft px-3 py-2.5 text-[13px] text-body">
                <AlertTriangle
                  className="mt-0.5 h-4 w-4 shrink-0 text-warning"
                  aria-hidden="true"
                />
                Tu cuota no alcanza para toda la cola: cuando se termine, la corrección automática
                se apaga y seguís a mano.
              </p>
            )}
            <p className="text-[12.5px] text-muted">
              Los ejercicios ya corregidos con el mismo código no se vuelven a pagar.
            </p>
            <div className="flex flex-wrap justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setPreviaLote(null)}
                className="press-shrink rounded-md border border-border bg-surface px-4 py-2 text-sm font-medium text-ink hover:bg-surface-alt"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={prenderIA}
                disabled={previaLote.cuota === 0}
                data-testid="lote-ia-prender"
                className="press-shrink rounded-md bg-accent-brand px-4 py-2 text-sm font-medium text-white hover:bg-accent-brand-deep disabled:opacity-60"
              >
                {previaLote.cuota === 0 ? "Sin cuota hoy" : "Prender"}
              </button>
            </div>
          </div>
        </Modal>
      )}

      {/* Form de calificación reusado en modo cola. `key` por entrega fuerza el
          remount al avanzar (limpia estado interno del form). */}
      <GradingFormView
        key={current.entrega.id}
        entrega={current.entrega}
        tarea={current.tarea}
        getToken={getToken}
        onBack={onExit}
        onUpdated={handleGraded}
        queueControls={{ onSkip: advance, onExit }}
        cola={cola}
      />
    </div>
  )
}

// ─── GradingFormView (tasks 10.3, 10.4, 10.5) ─────────────────────────

interface GradingFormViewProps {
  entrega: EntregaDocente
  tarea: TareaPractica | null
  getToken: () => Promise<string | null>
  onBack: () => void
  onUpdated: (updated: EntregaDocente) => void
  // Controles de la cola de corrección en lote (F5). Presencia = modo cola:
  // el botón de guardar pasa a "Guardar y siguiente" (el auto-avance lo hace
  // el padre vía `onUpdated`), se agregan "Saltar" y "Salir de la cola", y se
  // ocultan el back propio y "Devolver" (los provee la cola).
  queueControls?: { onSkip: () => void; onExit: () => void }
  /**
   * Cola de correcciones con IA compartida (change corregir-todo-ia). La pasa
   * el lote, para que las correcciones sigan entre una entrega y otra; sin
   * ella el form usa una propia.
   */
  cola?: ColaCorreccionIA
}

function GradingFormView({
  entrega,
  tarea,
  getToken,
  onBack,
  onUpdated,
  queueControls,
  cola: colaExterna,
}: GradingFormViewProps) {
  const profilesMap = useStudentProfiles(entrega.comision_id, getToken)
  // La propia se crea siempre (un hook no puede ser condicional) y queda
  // quieta cuando el lote pasa la suya.
  const colaPropia = useColaCorreccionIA(getToken)
  const colaIA = colaExterna ?? colaPropia
  const [nota, setNota] = useState<string>("")
  const [feedback, setFeedback] = useState("")
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState<string | null>(null)
  const [calificacion, setCalificacion] = useState<{
    nota_final: number
    feedback_general: string
    graded_at: string
    version?: number
  } | null>(null)
  // Choque con otro docente (change concurrencia-correcciones-docentes, D5): la
  // nota vigente que trajo el 409 y lo que este docente quiso publicar. Mientras
  // esta abierto no se guarda nada: decide el docente.
  const [choque, setChoque] = useState<{
    vigente: CalificacionVigente
    body: CalificacionBody
  } | null>(null)
  const [resolviendoChoque, setResolviendoChoque] = useState(false)
  const [loadingCalificacion, setLoadingCalificacion] = useState(false)
  const [calificacionError, setCalificacionError] = useState<string | null>(null)
  const [episodeResolveError, setEpisodeResolveError] = useState<string | null>(null)
  const [devolviendo, setDevolviendo] = useState(false)
  // "Pedir correccion": modal con los ejercicios a reabrir (ninguno tildado).
  const [pedirOpen, setPedirOpen] = useState(false)
  const [seleccionPedido, setSeleccionPedido] = useState<Set<number>>(new Set())
  // Las correcciones asistidas de esta entrega, para el resumen. Se cargan
  // una vez y las refresca el panel de cada ejercicio al terminar.
  const [correccionesIA, setCorreccionesIA] = useState<CorreccionIA[]>([])
  const [descargando, setDescargando] = useState(false)
  const [descargaError, setDescargaError] = useState<string | null>(null)
  const queueMode = !!queueControls
  // Reapertura del form para re-calificar una entrega ya calificada (BUG-3).
  // Mientras es `false`, los campos quedan `disabled` (solo lectura de la nota).
  // En modo cola (F5), si la entrega ya viene calificada (border NB-4: permitir
  // re-corregir), arrancamos en modo edición para que el docente pueda ajustar
  // y "Guardar y siguiente" directo sin un click extra en "Re-calificar".
  const [reediting, setReediting] = useState(
    () => queueMode && (entrega.estado === "graded" || entrega.estado === "returned"),
  )
  // Rubrica por criterio (F4). `criterioScores`/`criterioComments` son los
  // inputs editables por fila de rubrica; `savedCriterios` es lo que vino
  // guardado en la calificacion (para pre-llenar y para restaurar al cancelar).
  const [criterioScores, setCriterioScores] = useState<Record<string, string>>({})
  const [criterioComments, setCriterioComments] = useState<Record<string, string>>({})
  const [savedCriterios, setSavedCriterios] = useState<CalificacionCriterio[]>([])
  // Colapso por ejercicio (F17), estado local. `undefined` = default: la primera
  // tarjeta abierta, el resto colapsado (ver `isGrupoOpen`).
  const [openGrupos, setOpenGrupos] = useState<Record<string, boolean>>({})
  // HU-075 (C04b): ejercicios que el docente ya revisó y aceptó. Cambiar un
  // puntaje no cuenta: solo el botón «Aceptar».
  const [revisados, setRevisados] = useState<Set<string>>(new Set())
  // HU-075 (C04): publicar pide confirmación mostrando lo que verá el alumno.
  const [confirmarOpen, setConfirmarOpen] = useState(false)
  // Episodios del alumno (veredicto, desánimo y si el juez decidió), por id.
  const [episodiosAlumno, setEpisodiosAlumno] = useState<Record<string, StudentEpisode>>({})

  const yaCalificada = entrega.estado === "graded" || entrega.estado === "returned"
  // Nota aprobada (>= 6): "Pedir corrección" avisa antes de devolver. Si la
  // calificacion todavia no llego o no se pudo leer, el boton sigue visible:
  // se usa la nota vigente que ya trae el listado para que el aviso no se
  // saltee por esa via.
  const notaVigente = calificacion?.nota_final ?? entrega.nota_final ?? null
  const aprobada = estaAprobada(notaVigente)
  // Re-entrega (NB-4): el alumno re-envio una TP devuelta y la entrega quedo
  // `submitted` CON la calificacion vieja adherida. No es `yaCalificada` (nota
  // y feedback arrancan vacios; los criterios, precargados, HU-022) pero `POST /calificar` daria 409:
  // se la sondea aparte, solo como referencia y para elegir PATCH al guardar.
  const [calificacionPrevia, setCalificacionPrevia] = useState<Calificacion | null>(null)

  // Resolver episode_ids: primero de ejercicio_estados, fallback a analytics (por orden temporal)
  const [resolvedEpisodeMap, setResolvedEpisodeMap] = useState<Record<number, string>>({})
  // Artefacto entregado: UN pedido por entrega (no por tarjeta). `listo` pasa a
  // true aunque falle o no exista (404/legacy): ahi se cae a los eventos.
  const [artefactos, setArtefactos] = useState<ArtefactoEjercicio[]>([])
  const [artefactoListo, setArtefactoListo] = useState(false)

  // Composicion de la TP (tp_ejercicios, ADR-047): fuente del titulo real de
  // cada ejercicio + su `ejercicio_id` estable. `getTareaPractica` no popula
  // `tarea.ejercicios`, por eso se carga aca aparte (best-effort).
  const [tpEjercicios, setTpEjercicios] = useState<TpEjercicio[]>([])

  const fetchCorrecciones = useCallback(
    () => listarCorreccionesIA(entrega.id, getToken),
    [entrega.id, getToken],
  )

  useEffect(() => {
    let cancelled = false
    fetchCorrecciones()
      .then((cs: CorreccionIA[]) => {
        if (!cancelled) setCorreccionesIA(cs)
      })
      .catch(() => {
        // Sin correcciones todavia es lo normal: la card no se muestra.
        if (!cancelled) setCorreccionesIA([])
      })
    return () => {
      cancelled = true
    }
  }, [fetchCorrecciones])

  // HU-088: la IA propone la «Devolucion para el alumno» a partir de las
  // correcciones terminadas. Es un borrador: no se guarda ni califica nada.
  // UNA peticion automatica por apertura de entrega (`propuestaAutoDe` guarda
  // para que entrega ya se pidio), y la respuesta automatica no pisa lo que el
  // docente haya tipeado mientras tanto (`feedbackRef`). «Volver a proponer»
  // si reemplaza: lo pide el docente.
  // HU-092: pero si el campo tiene algo distinto de la ultima propuesta que
  // trajo la IA (lo escribio el docente, o la edito), pregunta antes con el
  // dialogo propio de la app. Vacio o la propuesta tal cual: reemplaza directo.
  const confirmar = useConfirm()
  const ultimaPropuestaRef = useRef<string | null>(null)
  const [propuesta, setPropuesta] = useState<"idle" | "cargando" | "lista" | "error">("idle")
  const feedbackRef = useRef(feedback)
  feedbackRef.current = feedback
  const propuestaAutoDe = useRef<string | null>(null)
  const propuestaSeq = useRef(0)
  const hayCorreccionTerminada = correccionesIA.some((c) => c.estado === "done")

  const pedirPropuesta = useCallback(
    (manual: boolean) => {
      const seq = ++propuestaSeq.current
      setPropuesta("cargando")
      proponerDevolucion(entrega.id, getToken)
        .then(({ texto }) => {
          if (seq !== propuestaSeq.current) return
          if (manual || !feedbackRef.current.trim()) {
            ultimaPropuestaRef.current = texto
            setFeedback(texto)
            setPropuesta("lista")
          } else {
            // El docente ya escribio la suya: se respeta.
            setPropuesta("idle")
          }
        })
        .catch(() => {
          if (seq === propuestaSeq.current) setPropuesta("error")
        })
    },
    [entrega.id, getToken],
  )

  const proponerConCuidado = useCallback(async () => {
    const actual = feedbackRef.current
    const escritoPorElDocente = actual.trim() !== "" && actual !== ultimaPropuestaRef.current
    if (escritoPorElDocente) {
      const ok = await confirmar({
        title: "Reemplazar la devolución",
        message:
          "La propuesta de la IA va a reemplazar lo que está escrito en la devolución. Lo que escribiste se pierde.",
        confirmLabel: "Reemplazar",
        cancelLabel: "Cancelar",
      })
      if (!ok) return
    }
    pedirPropuesta(true)
  }, [confirmar, pedirPropuesta])

  // HU-092 (C04): sobre cuantos ejercicios del TP habla la propuesta. Cuenta
  // ejercicios distintos (por `orden`) con alguna correccion terminada; las
  // que fallaron no cuentan.
  const ejerciciosCorregidosIA = useMemo(
    () => new Set(correccionesIA.filter((c) => c.estado === "done").map((c) => c.orden)).size,
    [correccionesIA],
  )

  useEffect(() => {
    if (yaCalificada || !hayCorreccionTerminada) return
    if (propuestaAutoDe.current === entrega.id) return
    if (feedbackRef.current.trim()) return
    propuestaAutoDe.current = entrega.id
    pedirPropuesta(false)
  }, [entrega.id, yaCalificada, hayCorreccionTerminada, pedirPropuesta])

  // Lo que la cola va sabiendo de esta entrega llega al resumen sin desplegar
  // ningun ejercicio (change corregir-todo-ia, D4). Se reemplaza por id, igual
  // que lo que avisa el panel de cada ejercicio.
  useEffect(() => {
    const deEsta = colaIA.trabajos
      .filter((t) => t.entregaId === entrega.id && t.correccion)
      .map((t) => t.correccion as CorreccionIA)
    if (deEsta.length === 0) return
    setCorreccionesIA((prev) => {
      const ids = new Set(deEsta.map((c) => c.id))
      const igual = deEsta.every((c) => prev.some((p) => p === c)) && prev.length >= deEsta.length
      return igual ? prev : [...prev.filter((p) => !ids.has(p.id)), ...deEsta]
    })
  }, [colaIA.trabajos, entrega.id])

  useEffect(() => {
    let cancelled = false
    tpEjerciciosApi
      .list(entrega.tarea_practica_id, getToken)
      .then((items) => {
        if (!cancelled) setTpEjercicios(items)
      })
      .catch((e) => {
        // Sin la composicion no resolvemos titulos → caemos al fallback
        // "Ejercicio {orden}". Es degradacion aceptable, pero la reportamos.
        if (!cancelled) setTpEjercicios([])
        console.error("[CorreccionesView] no se pudo cargar la composicion de la TP:", e)
      })
    return () => {
      cancelled = true
    }
  }, [entrega.tarea_practica_id, getToken])

  // Filas de rubrica a calificar (F4): se derivan de la composicion de la TP.
  // `useMemo` mantiene identidad estable entre renders para que el effect de
  // pre-llenado no se dispare en cada render.
  const rubricaRows = useMemo(() => buildRubricaRows(tpEjercicios), [tpEjercicios])
  const tieneRubrica = rubricaRows.length > 0

  // HU-075 (C04b): la propuesta de la IA queda cargada en cada criterio
  // (puntaje y comentario) sin que el docente toque nada. Lo que el docente
  // escribe va en `criterioScores`/`criterioComments` y gana sobre la
  // propuesta; un casillero que el docente vació queda vacío. Así "Completar
  // criterios" (HU-013) sigue contando lo que copia como antes.
  const propuestaScores = useMemo(
    () => sugerirPuntajesDesdeCorrecciones(rubricaRows, correccionesIA),
    [rubricaRows, correccionesIA],
  )
  const propuestaComments = useMemo(
    () => sugerirComentariosDesdeCorrecciones(rubricaRows, correccionesIA),
    [rubricaRows, correccionesIA],
  )
  const scoresEf = useMemo(
    () => ({ ...propuestaScores, ...criterioScores }),
    [propuestaScores, criterioScores],
  )
  const commentsEf = useMemo(
    () => ({ ...propuestaComments, ...criterioComments }),
    [propuestaComments, criterioComments],
  )
  const notaSugerida = tieneRubrica ? suggestNota(rubricaRows, scoresEf) : null

  // Tarjetas por ejercicio (F17): unifican el codigo del alumno + la rubrica de
  // cada ejercicio en un mismo bloque. La columna vertebral son los
  // `ejercicio_estados` de la entrega (siempre presentes en una entrega enviada);
  // a cada uno le colgamos sus filas de rubrica emparejando por identidad estable
  // (ejercicio_id, fallback orden) — la misma logica que resolveTituloEjercicio.
  // Los ejercicios de la TP con rubrica que no figuran en la entrega se agregan
  // como tarjetas solo-rubrica para no perder criterios calificables.
  const ejercicioGrupos = useMemo<EjercicioGrupo[]>(() => {
    const estados = (entrega.ejercicio_estados ?? []).slice().sort((a, b) => a.orden - b.orden)
    const rowsByKey = new Map<string, RubricaRow[]>()
    for (const row of rubricaRows) {
      const k = grupoKey(row.ejercicioId, row.orden)
      const arr = rowsByKey.get(k) ?? []
      arr.push(row)
      rowsByKey.set(k, arr)
    }

    const grupos: EjercicioGrupo[] = []
    const usedKeys = new Set<string>()
    for (const ej of estados) {
      // Empareja el estado con su ejercicio de la TP (mismo criterio de match que
      // el titulo): asi las filas de rubrica caen en la tarjeta correcta aun para
      // entregas legacy sin ejercicio_id.
      const tp = ej.ejercicio_id
        ? tpEjercicios.find((t) => t.ejercicio_id === ej.ejercicio_id)
        : tpEjercicios.find((t) => t.orden === ej.orden)
      const k = tp
        ? grupoKey(tp.ejercicio_id ?? null, tp.orden)
        : grupoKey(ej.ejercicio_id, ej.orden)
      usedKeys.add(k)
      grupos.push({
        id: String(ej.orden),
        orden: ej.orden,
        ejercicioId: ej.ejercicio_id ?? tp?.ejercicio_id ?? null,
        titulo: resolveTituloEjercicio(ej, tpEjercicios) ?? `Ejercicio ${ej.orden}`,
        completado: ej.completado,
        // Con el conteo de pruebas a la vista (pastilla aparte), la etiqueta
        // dice solo si lo completó; sin conteo, la de siempre (HU-063).
        etiquetaEstado: pruebasDeEjercicio(ej)
          ? ej.completado
            ? "Completado"
            : "Pendiente"
          : etiquetaEstadoEjercicio(ej),
        pruebas: pruebasDeEjercicio(ej),
        resolvedEpisodeId: resolvedEpisodeMap[ej.orden] ?? null,
        rows: rowsByKey.get(k) ?? [],
      })
    }

    for (const t of tpEjercicios.slice().sort((a, b) => a.orden - b.orden)) {
      const k = grupoKey(t.ejercicio_id ?? null, t.orden)
      if (usedKeys.has(k)) continue
      const rows = rowsByKey.get(k)
      if (!rows || rows.length === 0) continue
      usedKeys.add(k)
      grupos.push({
        id: `tp:${k}`,
        orden: t.orden,
        ejercicioId: t.ejercicio_id ?? null,
        titulo: t.ejercicio.titulo || `Ejercicio ${t.orden}`,
        completado: false,
        etiquetaEstado: "Pendiente",
        pruebas: null,
        resolvedEpisodeId: null,
        rows,
      })
    }

    return grupos.sort((a, b) => a.orden - b.orden)
  }, [entrega.ejercicio_estados, rubricaRows, tpEjercicios, resolvedEpisodeMap])

  // Progreso: ejercicios calificables (con rubrica) con TODOS sus criterios
  // puntuados sobre el total de calificables.
  const gruposCalificables = ejercicioGrupos.filter((g) => g.rows.length > 0)
  const totalCalificables = gruposCalificables.length
  const gruposCorregidos = gruposCalificables.filter(
    (g) => subtotalDe(g.rows, scoresEf).corregido,
  ).length
  // HU-022 (F27): "Aplicar" la nota sugerida solo con TODO corregido. Con un
  // ejercicio sin revisar, un clic le ponia nota a la entrega entera. La
  // sugerencia se sigue mostrando como referencia (HU-016 R02).
  const todoCorregido = totalCalificables > 0 && gruposCorregidos === totalCalificables

  // Colapso: por default la primera tarjeta abierta, el resto colapsado; el
  // click del docente sobreescribe.
  const isGrupoOpen = (id: string, idx: number) => openGrupos[id] ?? idx === 0
  const toggleGrupo = (id: string, idx: number) =>
    setOpenGrupos((prev) => ({ ...prev, [id]: !(prev[id] ?? idx === 0) }))
  const editable = !(yaCalificada && !reediting)
  // Cartel "X la está corrigiendo": se avisa solo mientras el formulario se puede
  // editar; mirar una entrega ya calificada no es corregirla.
  const otrosCorrigiendo = usePresenciaCorreccion(entrega.id, getToken, editable)

  // HU-075 (C04b): en qué paso está la corrección. Los ejercicios a revisar
  // son los que tienen rúbrica (o todos, si el TP no tiene rúbrica).
  const gruposARevisar = gruposCalificables.length > 0 ? gruposCalificables : ejercicioGrupos
  const totalARevisar = gruposARevisar.length
  const nRevisados = gruposARevisar.filter((g) => revisados.has(g.id)).length
  const tienePropuesta = (g: EjercicioGrupo) => g.rows.some((r) => r.key in propuestaScores)
  const hayPropuesta = gruposARevisar.some(tienePropuesta)
  const pasoActual: 0 | 1 | 2 =
    totalARevisar > 0 && nRevisados === totalARevisar ? 2 : hayPropuesta || nRevisados > 0 ? 1 : 0

  // Aceptar un ejercicio: congela la propuesta en lo que escribió el docente
  // (solo casilleros vacíos), lo marca revisado y abre el siguiente sin revisar.
  function aceptarEjercicio(grupo: EjercicioGrupo) {
    setCriterioScores((prev) => {
      const next = { ...prev }
      for (const r of grupo.rows) {
        if (next[r.key] === undefined && propuestaScores[r.key] !== undefined)
          next[r.key] = propuestaScores[r.key] as string
      }
      return next
    })
    setCriterioComments((prev) => {
      const next = { ...prev }
      for (const r of grupo.rows) {
        if (next[r.key] === undefined && propuestaComments[r.key] !== undefined)
          next[r.key] = propuestaComments[r.key] as string
      }
      return next
    })
    const nuevos = new Set(revisados)
    nuevos.add(grupo.id)
    setRevisados(nuevos)
    const siguiente = gruposARevisar.find((g) => !nuevos.has(g.id))
    setOpenGrupos((prev) => ({
      ...prev,
      [grupo.id]: false,
      ...(siguiente ? { [siguiente.id]: true } : {}),
    }))
  }

  function volverARevisar(grupo: EjercicioGrupo) {
    setRevisados((prev) => {
      const next = new Set(prev)
      next.delete(grupo.id)
      return next
    })
    setOpenGrupos((prev) => ({ ...prev, [grupo.id]: true }))
  }

  const veredictoDeGrupo = (g: EjercicioGrupo): Veredicto | null => {
    const ep = g.resolvedEpisodeId ? episodiosAlumno[g.resolvedEpisodeId] : undefined
    if (!ep) return null
    return veredictoDe(ep.appropriation ? ep : null)
  }
  const desanimoDeGrupo = (g: EjercicioGrupo): string[] => {
    const ep = g.resolvedEpisodeId ? episodiosAlumno[g.resolvedEpisodeId] : undefined
    return ep?.desanimo ?? []
  }

  // Veredicto y desánimo por ejercicio: una sola consulta por entrega
  // (`GET /analytics/student/{s}/episodes`, que ya existía). Best-effort: sin
  // ella las tarjetas no muestran esas marcas.
  useEffect(() => {
    let cancelled = false
    getStudentEpisodes(entrega.student_pseudonym, entrega.comision_id, getToken)
      .then((payload) => {
        if (cancelled) return
        const map: Record<string, StudentEpisode> = {}
        for (const ep of payload.episodes ?? []) map[ep.episode_id] = ep
        setEpisodiosAlumno(map)
      })
      .catch(() => {})
    return () => {
      cancelled = true
    }
  }, [entrega.student_pseudonym, entrega.comision_id, getToken])

  // Pre-llena los inputs de criterios desde la calificacion guardada una vez que
  // la rubrica y el detalle guardado estan disponibles. Para una entrega aun no
  // calificada, `savedCriterios` es `[]` → inputs vacios.
  //
  // HU-022: en una re-entrega (`submitted`) los criterios vienen de la
  // calificacion anterior, salvo los de los ejercicios que el docente pidio
  // rehacer (`reabierto_por_docente`): esos arrancan vacios, porque el codigo
  // cambio y la nota vieja no lo describe. Asi "Aplicar" no aparece hasta que
  // se corrige lo pedido. Se pasa como string para no re-disparar el effect
  // (y borrar lo tipeado) cada vez que `ejercicioGrupos` cambia de identidad.
  const clavesARehacer = useMemo(() => {
    if (entrega.estado !== "submitted") return ""
    const pedidos = new Set(
      (entrega.ejercicio_estados ?? []).filter((e) => e.reabierto_por_docente).map((e) => e.orden),
    )
    return ejercicioGrupos
      .filter((g) => pedidos.has(g.orden))
      .flatMap((g) => g.rows.map((r) => r.key))
      .sort()
      .join("\n")
  }, [entrega.estado, entrega.ejercicio_estados, ejercicioGrupos])
  // Layout effect, no effect: corre en el mismo commit que pinta los casilleros.
  // Con `useEffect` habia una ventana entre que el casillero aparece y que se
  // pre-llena, y lo tipeado en esa ventana se borraba (rojo intermitente de
  // Hu016 bajo carga).
  useLayoutEffect(() => {
    const excluir = new Set(clavesARehacer === "" ? [] : clavesARehacer.split("\n"))
    const filas = rubricaRows.filter((r) => !excluir.has(r.key))
    const { scores, comments } = mapSavedToInputs(filas, savedCriterios)
    setCriterioScores(scores)
    setCriterioComments(comments)
  }, [rubricaRows, savedCriterios, clavesARehacer])

  useEffect(() => {
    const estados = entrega.ejercicio_estados ?? []
    setEpisodeResolveError(null)
    const allHaveEpisodeId = estados.every((e) => e.episode_id)
    if (allHaveEpisodeId && estados.length > 0) {
      const map: Record<number, string> = {}
      for (const e of estados) {
        if (e.episode_id) map[e.orden] = e.episode_id
      }
      setResolvedEpisodeMap(map)
      return
    }

    if (!tarea) return
    getStudentEpisodes(entrega.student_pseudonym, entrega.comision_id, getToken)
      .then((payload) => {
        const tpEpisodes = (payload.episodes ?? [])
          .filter(
            (ep: StudentEpisode) => ep.problema_id === entrega.tarea_practica_id && ep.closed_at,
          )
          .sort(
            (a: StudentEpisode, b: StudentEpisode) =>
              new Date(a.opened_at ?? 0).getTime() - new Date(b.opened_at ?? 0).getTime(),
          )

        const map: Record<number, string> = {}
        for (const e of estados) {
          if (e.episode_id) {
            map[e.orden] = e.episode_id
          }
        }
        // Fill missing from temporal order
        let epIdx = 0
        for (const e of estados.slice().sort((a, b) => a.orden - b.orden)) {
          if (!map[e.orden] && epIdx < tpEpisodes.length) {
            const ep = tpEpisodes[epIdx]
            if (ep) map[e.orden] = ep.episode_id
            epIdx++
          }
        }
        setResolvedEpisodeMap(map)
      })
      .catch((e) => {
        // Fallback: mapear al menos los episode_id que ya venian en los estados,
        // asi no perdemos los enlaces que si teniamos. Y avisamos al docente que
        // la resolucion quedo incompleta en vez de tragar el error.
        const fallback: Record<number, string> = {}
        for (const est of estados) {
          if (est.episode_id) fallback[est.orden] = est.episode_id
        }
        setResolvedEpisodeMap(fallback)
        setEpisodeResolveError(
          "No pudimos resolver todos los episodios de esta entrega; algunos ejercicios pueden aparecer sin enlace al detalle.",
        )
        console.error("[CorreccionesView] no se pudieron resolver los episodios:", e)
      })
  }, [
    entrega.ejercicio_estados,
    entrega.student_pseudonym,
    entrega.comision_id,
    entrega.tarea_practica_id,
    tarea,
    getToken,
  ])

  useEffect(() => {
    let cancelled = false
    setArtefactoListo(false)
    setArtefactos([])
    entregasDocenteApi
      .getArtefacto(entrega.id, getToken)
      .then((art) => {
        if (!cancelled) setArtefactos(art?.artefactos ?? [])
      })
      .catch(() => {
        // Sin artefacto legible: se muestra lo reconstruido de los eventos.
      })
      .finally(() => {
        if (!cancelled) setArtefactoListo(true)
      })
    return () => {
      cancelled = true
    }
  }, [entrega.id, getToken])

  // Cargar calificacion existente si la hay
  useEffect(() => {
    if (!yaCalificada) return
    let cancelled = false
    setLoadingCalificacion(true)
    setCalificacionError(null)
    entregasDocenteApi
      .getCalificacion(entrega.id, getToken)
      .then((c) => {
        if (cancelled) return
        if (!c) {
          // La entrega figura como calificada pero no vino la calificacion:
          // NO dejar el form vacio en silencio (bug NB-21).
          setCalificacionError(
            "Esta entrega figura como calificada pero no pudimos recuperar la nota y el feedback guardados. Recargá la página o volvé a intentar.",
          )
          return
        }
        setCalificacion(c)
        setNota(String(c.nota_final))
        setFeedback(c.feedback_general)
        // Detalle por criterio (F4): `CalificacionCriterio` de `lib/api.ts`
        // ahora matchea el contrato real (HALLAZGO-B) — sin cast.
        setSavedCriterios(c.detalle_criterios ?? [])
      })
      .catch((e) => {
        if (!cancelled) setCalificacionError(String(e))
      })
      .finally(() => {
        if (!cancelled) setLoadingCalificacion(false)
      })
    return () => {
      cancelled = true
    }
  }, [entrega.id, yaCalificada, getToken])

  // Sondeo de calificacion previa en entregas `submitted` (re-entrega). Best-effort:
  // si falla, se trata como primera entrega y el 409 del POST trae la nota vigente.
  useEffect(() => {
    setCalificacionPrevia(null)
    if (entrega.estado !== "submitted") return
    let cancelled = false
    entregasDocenteApi
      .getCalificacion(entrega.id, getToken)
      .then((c) => {
        if (cancelled || !c || typeof c.nota_final !== "number") return
        setCalificacionPrevia(c)
        // HU-022 (F29): los criterios de la calificacion anterior arrancan
        // precargados en los casilleros (el effect de pre-llenado los toma de
        // `savedCriterios`). Antes arrancaban vacios y el docente los perdia
        // al re-calificar. Los puede cambiar antes de publicar.
        setSavedCriterios(c.detalle_criterios ?? [])
      })
      .catch(() => {
        /* sin sondeo: el 409 del POST trae la nota y `publicarConfirmado` decide */
      })
    return () => {
      cancelled = true
    }
  }, [entrega.id, entrega.estado, getToken])

  /**
   * Descarga el código entregado como un .txt con un ejercicio por bloque.
   *
   * Un archivo y no N descargas: el navegador bloquea las descargas múltiples
   * seguidas, y el docente quiere leer la entrega, no juntar archivos sueltos.
   * Va el sha256 de cada bloque en la cabecera para que el archivo sirva como
   * constancia de qué se corrigió.
   */
  async function handleDescargarEntrega() {
    setDescargando(true)
    setDescargaError(null)
    try {
      const art = await entregasDocenteApi.getArtefacto(entrega.id, getToken)
      if (!art || art.artefactos.length === 0) {
        setDescargaError(
          entrega.legacy
            ? "Esta entrega es anterior a que se guardara el código. No hay artefacto que descargar."
            : "Esta entrega no tiene código guardado.",
        )
        return
      }
      const header = [
        `# Entrega ${art.entrega_id}`,
        `# Alumno ${art.student_pseudonym}`,
        `# Entregada ${art.submitted_at ?? "(sin fecha)"}`,
        `# sha256 del conjunto: ${art.artefacto_sha256 ?? "(sin hash)"}`,
        "",
      ].join("\n")
      const cuerpo = art.artefactos
        .map((a) =>
          [
            `${"=".repeat(70)}`,
            `Ejercicio ${a.orden} (${a.language})`,
            `sha256: ${a.sha256}`,
            `${"=".repeat(70)}`,
            "",
            a.codigo,
            "",
          ].join("\n"),
        )
        .join("\n")

      const blob = new Blob([header + cuerpo], { type: "text/plain;charset=utf-8" })
      const url = URL.createObjectURL(blob)
      const a = document.createElement("a")
      a.href = url
      a.download = `entrega_${entrega.id.slice(0, 8)}.txt`
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(url)
    } catch (e) {
      setDescargaError(String(e))
    } finally {
      setDescargando(false)
    }
  }

  async function handleCalificar() {
    const notaNum = Number.parseFloat(nota)
    if (Number.isNaN(notaNum) || notaNum < 0 || notaNum > 10) {
      setSubmitError("La nota debe ser un número entre 0 y 10.")
      return
    }
    if (!feedback.trim()) {
      setSubmitError("La devolución para el alumno es obligatoria.")
      return
    }
    if (tieneRubrica) {
      const critError = validateCriterios(rubricaRows, scoresEf, commentsEf)
      if (critError) {
        setSubmitError(critError)
        return
      }
    }
    setSubmitError(null)
    // HU-075 (C04): validado, se muestra lo que verá el alumno y recién al
    // confirmar se publica.
    setConfirmarOpen(true)
  }

  async function publicarConfirmado() {
    const notaNum = Number.parseFloat(nota)
    setConfirmarOpen(false)
    setSubmitting(true)
    setSubmitError(null)
    try {
      const detalle = tieneRubrica
        ? serializeCriterios(rubricaRows, scoresEf, commentsEf)
        : undefined
      const body: CalificacionBody = {
        nota_final: notaNum,
        feedback_general: feedback.trim(),
        // `CalificacionCriterio` de api.ts ahora matchea el contrato real
        // (HALLAZGO-B) — `DetalleCriterioPayload` es asignable sin cast.
        ...(detalle ? { detalle_criterios: detalle } : {}),
      }
      if (calificacionPrevia) {
        // Re-entrega: se actualiza la calificacion existente (el PATCH deja
        // `graded`), con la version que se vio al abrir.
        const guardado = await guardarSinPisar(body, calificacionPrevia.version)
        if (!guardado) return
      } else {
        try {
          await entregasDocenteApi.calificar(entrega.id, body, getToken)
        } catch (e) {
          // 409: la entrega ya tenia nota. Antes se reintentaba con PATCH sin
          // mirar, y eso pisaba la nota de otro docente (D4). Ahora se mira de
          // cuando es: anterior a la ultima entrega del alumno es la nota vieja
          // de una re-entrega (se actualiza sin preguntar); posterior, otro
          // docente corrigio ESTA version y decide el docente.
          const c = choqueDe(e)
          if (!c) throw e
          // Un back viejo responde el 409 sin la nota: se la busca.
          const vigente = c.calificacion ?? (await vigenteDesdeGet())
          if (!vigente) throw e
          if (!esNotaViejaDeReentrega(vigente, entrega.submitted_at)) {
            setChoque({ vigente, body })
            return
          }
          const guardado = await guardarSinPisar(body, vigente.version)
          if (!guardado) return
        }
      }
      // Refetch entrega para tener estado=graded actualizado
      const updated = await entregasDocenteApi.get(entrega.id, getToken)
      // BUG-12: si el docente llego a calificar con `reediting=true` (ej. via
      // "Usar como base" de la sugerencia de IA, que activa reediting ANTES de
      // calificar), dejar reediting prendido esconde "Devolver al estudiante"
      // hasta que se aprieta "Cancelar" — que se lee como descartar lo que
      // recien se guardo. Ya se guardo: salir de reediting es lo que el
      // docente espera, igual que hace `handleRecalificar`.
      setReediting(false)
      onUpdated(updated)
    } catch (e) {
      setSubmitError(String(e))
    } finally {
      setSubmitting(false)
    }
  }

  // PATCH con la version que vio el docente. Si otro la cambio en el medio,
  // abre el aviso de choque y devuelve false: no se guardo nada.
  async function guardarSinPisar(body: CalificacionBody, version?: number): Promise<boolean> {
    try {
      await entregasDocenteApi.recalificar(
        entrega.id,
        { ...body, ...(version !== undefined ? { expected_version: version } : {}) },
        getToken,
      )
      return true
    } catch (e) {
      const c = choqueDe(e)
      const vigente = c ? (c.calificacion ?? (await vigenteDesdeGet())) : null
      if (!vigente) throw e
      setChoque({ vigente, body })
      return false
    }
  }

  async function vigenteDesdeGet(): Promise<CalificacionVigente | null> {
    const c = await entregasDocenteApi.getCalificacion(entrega.id, getToken).catch(() => null)
    if (!c) return null
    return {
      nota_final: c.nota_final,
      version: c.version ?? 1,
      graded_by_email: c.graded_by_email ?? null,
      graded_at: c.graded_at,
      updated_at: c.updated_at ?? null,
      feedback_general: c.feedback_general,
    }
  }

  async function reemplazarConMiNota() {
    if (!choque) return
    setResolviendoChoque(true)
    setSubmitError(null)
    try {
      const { body, vigente } = choque
      setChoque(null)
      // Si en el medio cambio otra vez, `guardarSinPisar` vuelve a abrir el aviso.
      const guardado = await guardarSinPisar(body, vigente.version)
      if (!guardado) return
      const updated = await entregasDocenteApi.get(entrega.id, getToken)
      setReediting(false)
      onUpdated(updated)
    } catch (e) {
      setSubmitError(String(e))
    } finally {
      setResolviendoChoque(false)
    }
  }

  async function dejarSuNota() {
    setChoque(null)
    setSubmitError(null)
    // Se descarta lo cargado y se muestra la nota vigente.
    try {
      const updated = await entregasDocenteApi.get(entrega.id, getToken)
      setReediting(false)
      onUpdated(updated)
    } catch (e) {
      setSubmitError(String(e))
    }
  }

  async function handlePedirCorreccion() {
    if (seleccionPedido.size === 0) return
    setDevolviendo(true)
    setSubmitError(null)
    try {
      const ordenes = [...seleccionPedido].sort((a, b) => a - b)
      const updated = await entregasDocenteApi.devolver(entrega.id, ordenes, getToken)
      setPedirOpen(false)
      onUpdated(updated)
    } catch (e) {
      setSubmitError(String(e))
    } finally {
      setDevolviendo(false)
    }
  }

  // Guardar una re-calificacion (PATCH in-place, NB-4). Mismo criterio de
  // validacion que `handleCalificar` + guard anti doble-submit por `submitting`.
  // El docente sigue gobernando la nota: solo se llega aca desde el web-teacher
  // y el backend exige permiso calificacion:update.
  async function handleRecalificar() {
    if (submitting) return
    const notaNum = Number.parseFloat(nota)
    if (Number.isNaN(notaNum) || notaNum < 0 || notaNum > 10) {
      setSubmitError("La nota debe ser un número entre 0 y 10.")
      return
    }
    if (!feedback.trim()) {
      setSubmitError("La devolución para el alumno es obligatoria.")
      return
    }
    if (tieneRubrica) {
      const critError = validateCriterios(rubricaRows, scoresEf, commentsEf)
      if (critError) {
        setSubmitError(critError)
        return
      }
    }
    setSubmitting(true)
    setSubmitError(null)
    try {
      const detalle = tieneRubrica
        ? serializeCriterios(rubricaRows, scoresEf, commentsEf)
        : undefined
      const guardado = await guardarSinPisar(
        {
          nota_final: notaNum,
          feedback_general: feedback.trim(),
          ...(detalle ? { detalle_criterios: detalle } : {}),
        },
        calificacion?.version,
      )
      if (!guardado) return
      // Refetch para reflejar la nota vigente y normalizar estado a 'graded'.
      const updated = await entregasDocenteApi.get(entrega.id, getToken)
      setReediting(false)
      onUpdated(updated)
    } catch (e) {
      setSubmitError(String(e))
    } finally {
      setSubmitting(false)
    }
  }

  // Cancelar la reapertura: restaura los campos a la calificacion cargada y
  // vuelve a modo solo-lectura sin persistir nada.
  function handleCancelReedit() {
    setReediting(false)
    setSubmitError(null)
    if (calificacion) {
      setNota(String(calificacion.nota_final))
      setFeedback(calificacion.feedback_general)
    }
    // Restaura los criterios a lo guardado (F4).
    const { scores, comments } = mapSavedToInputs(rubricaRows, savedCriterios)
    setCriterioScores(scores)
    setCriterioComments(comments)
  }

  return (
    <div className="space-y-6" data-testid="grading-form-view">
      {/* En modo cola el back lo provee el header de la cola (Salir de la cola). */}
      {!queueMode && (
        <button
          type="button"
          onClick={onBack}
          className="press-shrink text-xs text-muted hover:text-ink inline-flex items-center gap-1.5 transition-colors"
        >
          <ChevronLeft className="h-3.5 w-3.5" />
          Volver a entregas
        </button>
      )}

      {/* Cabecera de la entrega */}
      <div className="rounded-2xl border border-border bg-surface p-6 shadow-[0_1px_3px_0_rgba(15,23,42,0.04)] animate-fade-in-up">
        <div className="flex items-start justify-between gap-4 flex-wrap">
          <div className="min-w-0">
            {tarea && (
              <p className="text-xs text-muted mb-1">
                <span className="font-mono">{tarea.codigo}</span> · {tarea.titulo}
              </p>
            )}
            <h3 className="text-lg font-semibold text-ink" title={entrega.student_pseudonym}>
              {studentShortLabel(entrega.student_pseudonym, profilesMap)}
            </h3>
            {entrega.submitted_at && (
              <p className="text-xs text-muted mt-0.5">
                Entregó el{" "}
                {new Date(entrega.submitted_at).toLocaleString("es-AR", {
                  day: "2-digit",
                  month: "2-digit",
                  hour: "2-digit",
                  minute: "2-digit",
                })}
              </p>
            )}
          </div>
          <span
            data-testid="estado-entrega-detalle"
            className={`rounded-full px-3 py-1 text-xs font-semibold ${estadoEntrega(entrega).clases}`}
          >
            {estadoEntrega(entrega).nombre}
          </span>
        </div>
      </div>

      <AvisoPresencia otros={otrosCorrigiendo} />

      {/* HU-075 (C04b): los tres pasos, siempre a la vista. */}
      {entrega.estado === "submitted" && (
        <nav
          aria-label="Pasos de la corrección"
          className="rounded-2xl border border-border bg-surface p-4"
        >
          <ol className="grid grid-cols-3 gap-2">
            {PASOS.map((nombre, i) => {
              const actual = pasoActual === i
              const hecho = pasoActual > i
              return (
                <li
                  key={nombre}
                  aria-current={actual ? "step" : undefined}
                  className={`flex items-center gap-2 rounded-xl px-3 py-2 text-sm transition-colors ${
                    actual
                      ? "bg-accent-brand-soft text-accent-brand-deep font-semibold ring-1 ring-accent-brand/30"
                      : hecho
                        ? "text-success"
                        : "text-muted"
                  }`}
                >
                  <span
                    aria-hidden="true"
                    className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold ${
                      actual
                        ? "bg-accent-brand text-white"
                        : hecho
                          ? "bg-success text-white"
                          : "bg-surface-alt text-muted"
                    }`}
                  >
                    {hecho ? "✓" : i + 1}
                  </span>
                  {nombre}
                </li>
              )
            })}
          </ol>
          <div className="mt-3 flex items-center gap-3">
            <div
              aria-hidden="true"
              className="h-1.5 flex-1 overflow-hidden rounded-full bg-surface-alt"
            >
              <div
                className="h-full rounded-full bg-accent-brand transition-[width] duration-300"
                style={{
                  width: `${totalARevisar > 0 ? Math.round((nRevisados / totalARevisar) * 100) : 0}%`,
                }}
              />
            </div>
            <span className="text-xs text-muted tabular-nums" data-testid="revision-progreso">
              Revisaste {nRevisados} de {totalARevisar}
            </span>
          </div>
        </nav>
      )}

      {/* LEGACY: la entrega es anterior a que se guardara el código. Lo que
          se muestre de código es una reconstrucción leyendo el CTR, y eso no
          es lo que el alumno entregó: es lo último que el editor alcanzó a
          reportar. Sin el aviso, el código reconstruido se lee con la misma
          autoridad que el entregado, y no la tiene.

          Va ACÁ y no dentro del bloque de ejercicios: una TP monolítica tiene
          `ejercicio_estados` vacío, así que `ejercicioGrupos` queda vacío y el
          aviso no renderizaba justo en las entregas más viejas — las que
          siempre son legacy. */}
      {entrega.legacy && (
        <div
          className="rounded-lg border border-warning/30 bg-warning-soft p-3 text-xs text-warning"
          data-testid="entrega-legacy-banner"
        >
          <span className="font-semibold">Entrega antigua:</span> es anterior a que la plataforma
          guardara el código al entregar. No hay archivo entregado que descargar; el código que se
          ve está reconstruido del registro de actividad y puede faltarle lo último que el alumno
          escribió.
        </div>
      )}

      {/* ═══ Paso 1 · La IA corrige ═══ */}
      <h2 className="flex items-center gap-3 pt-2 text-lg font-semibold tracking-tight text-ink">
        <span
          aria-hidden="true"
          className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-accent-brand-soft text-sm font-semibold text-accent-brand-deep"
        >
          1
        </span>
        La IA corrige
        <Sparkles className="h-4 w-4 text-accent-brand" aria-hidden="true" />
      </h2>
      {/* "Corregir todo con IA" (change corregir-todo-ia): un clic, una vista
          previa con el costo y el estado de cada ejercicio a la vista. */}
      <CorregirTodoIA
        entregaId={entrega.id}
        ordenes={entrega.ejercicio_estados.map((e) => e.orden)}
        tituloDe={(orden) => {
          const ej = entrega.ejercicio_estados.find((e) => e.orden === orden)
          return ej ? resolveTituloEjercicio(ej, tpEjercicios) : null
        }}
        correcciones={correccionesIA}
        cola={colaIA}
        getToken={getToken}
      />

      {/* Sugerencia de la IA: el cálculo ponderado, plegado. La nota
          sugerida es UNA sola (HU-075 C04) y vive en el paso 3; esto muestra
          de dónde sale lo que propuso la IA y no escribe la nota. */}
      {correccionesIA.some((c) => c.estado === "done") && (
        <details className="rounded-2xl border border-border bg-surface px-4 py-3">
          <summary className="cursor-pointer text-xs font-medium text-muted hover:text-ink">
            Ver cómo calculó la IA
          </summary>
          <div className="mt-3">
            <ResumenCorreccionIA
              // Los pesos salen de `tpEjercicios`, que es quien los tiene
              // (`peso_en_tp`). `ejercicioGrupos` es la vista de la entrega y no
              // los lleva — ponderar con un 1 por defecto daria un promedio simple
              // disfrazado de ponderado.
              ejercicios={ejerciciosParaResumen(tpEjercicios)}
              correcciones={correccionesIA}
              onUsarComoBase={(nota10) => {
                // Rellena y deja el foco en el campo. NO guarda: el docente aprieta
                // Calificar como siempre, y puede cambiar el numero antes.
                setNota(String(nota10))
                // RUBRICA-AUTOCOMPLETE (Mejora 3): ademas de la nota final, se
                // autocompletan los puntajes por criterio con el desglose de la
                // correccion vigente de cada ejercicio. Sin esto, el docente
                // calificaba con la nota sugerida pero los inputs de criterio
                // quedaban vacios — y eso es lo que se guardaba como puntaje 0 en
                // la devolucion que ve el alumno (BUG-19).
                // HU-013: sin pisar lo que el docente ya escribio.
                if (tieneRubrica) {
                  setCriterioScores((prev) => ({
                    ...prev,
                    ...sugerirPuntajesDesdeCorrecciones(rubricaRows, correccionesIA, prev),
                  }))
                }
                if (yaCalificada) setReediting(true)
                window.requestAnimationFrame(() => {
                  document.getElementById("nota-final")?.focus()
                })
              }}
              // HU-013: completa los criterios de los ejercicios ya corregidos aunque
              // falten otros. No toca la nota final ni guarda: eso es "Calificar".
              onCompletarCriterios={
                tieneRubrica
                  ? () => {
                      const r = completarCriteriosDesdeCorrecciones(
                        rubricaRows,
                        correccionesIA,
                        criterioScores,
                      )
                      setCriterioScores((prev) => ({ ...prev, ...r.sugeridos }))
                      // Solo una entrega ya calificada necesita el modo
                      // re-calificacion para que los casilleros sean editables. En
                      // una sin calificar, el boton sigue siendo "Calificar".
                      if (yaCalificada) setReediting(true)
                      return r
                    }
                  : undefined
              }
            />
          </div>
        </details>
      )}

      {/* Ejercicios (F17): una tarjeta colapsable por ejercicio, con el codigo
          del alumno + la rubrica de ESE ejercicio + su subtotal, juntos. */}
      {ejercicioGrupos.length > 0 && (
        <div className="space-y-3">
          <h2 className="flex items-center gap-3 pt-2 text-lg font-semibold tracking-tight text-ink">
            <span
              aria-hidden="true"
              className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-accent-brand-soft text-sm font-semibold text-accent-brand-deep"
            >
              2
            </span>
            Vos revisás, ejercicio por ejercicio
          </h2>
          {episodeResolveError && (
            <div
              className="rounded-lg border border-warning/30 bg-warning-soft p-3 text-xs text-warning"
              data-testid="episode-resolve-error"
            >
              {episodeResolveError}
            </div>
          )}
          <div className="space-y-3" data-testid="ejercicios-estados-list">
            {ejercicioGrupos.map((grupo, idx) => {
              const open = isGrupoOpen(grupo.id, idx)
              const st = subtotalDe(grupo.rows, scoresEf)
              const tieneRub = grupo.rows.length > 0
              const panelId = `ej-panel-${grupo.orden}`
              const revisado = revisados.has(grupo.id)
              const conPropuesta = tienePropuesta(grupo)
              const veredicto = veredictoDeGrupo(grupo)
              const desanimo = desanimoDeGrupo(grupo)
              return (
                <div
                  key={grupo.id}
                  data-testid={`ej-estado-${grupo.orden}`}
                  className={`rounded-2xl border bg-surface shadow-[0_1px_2px_0_rgba(0,0,0,0.04)] overflow-hidden transition-colors ${
                    revisado ? "border-success/40" : "border-border"
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => toggleGrupo(grupo.id, idx)}
                    aria-expanded={open}
                    aria-controls={panelId}
                    className="w-full flex items-center gap-3 px-5 py-4 text-left hover:bg-surface-alt transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent-brand"
                  >
                    <span
                      className={`flex-shrink-0 w-7 h-7 rounded-full flex items-center justify-center text-xs font-semibold ${
                        revisado
                          ? "bg-success text-white"
                          : "bg-surface-alt text-muted border border-border-soft"
                      }`}
                    >
                      {revisado ? "✓" : grupo.orden}
                    </span>
                    <span className="flex-1 min-w-0">
                      <span className="block text-sm font-semibold text-ink truncate">
                        {grupo.titulo}
                      </span>
                      <span className="mt-1 flex flex-wrap items-center gap-1.5">
                        <span
                          data-testid={`ej-estado-etiqueta-${grupo.orden}`}
                          className="text-[11px] text-muted"
                        >
                          {grupo.etiquetaEstado}
                        </span>
                        {grupo.pruebas && <PastillaDePruebas p={grupo.pruebas.pastilla} />}
                        {veredicto && <ChipVeredicto v={veredicto} tamano="sm" />}
                        {desanimo.length > 0 && (
                          <span
                            className="rounded-full bg-warning-soft px-2 py-0.5 text-[11px] font-medium text-warning"
                            title={`«${desanimo[0]}»`}
                          >
                            Señal de desánimo
                          </span>
                        )}
                      </span>
                    </span>
                    {tieneRub && (
                      <span className="text-sm font-mono tabular-nums text-ink shrink-0">
                        {st.filled > 0 ? st.sumP : "—"}
                        <span className="text-muted-soft">/{st.sumMax}</span>
                      </span>
                    )}
                    <ChevronDown
                      aria-hidden="true"
                      className={`h-4 w-4 text-muted shrink-0 transition-transform ${
                        open ? "rotate-180" : ""
                      }`}
                    />
                  </button>

                  {open && (
                    <div
                      id={panelId}
                      // HU-075 C14: en pantallas anchas, dos columnas. A la
                      // izquierda lo que hizo el alumno (código y cómo
                      // trabajó); a la derecha la propuesta de la IA, la
                      // rúbrica y el «Aceptar». En pantallas chicas, apilado.
                      className="grid gap-5 border-t border-border-soft px-5 py-5 lg:grid-cols-2 lg:gap-6"
                    >
                      <div className="min-w-0 space-y-4">
                        {grupo.pruebas && <RecuadroPruebas d={grupo.pruebas.detalle} />}
                        {desanimo.length > 0 && (
                          <p className="rounded-xl border border-warning/30 bg-warning-soft/60 px-3 py-2 text-xs text-ink">
                            <span className="font-semibold text-warning">Desánimo: </span>
                            escribió «{desanimo[0]}». Conviene arrancar la devolución por lo que le
                            salió bien.
                          </p>
                        )}
                        <EjercicioCodigo
                          resolvedEpisodeId={grupo.resolvedEpisodeId}
                          orden={grupo.orden}
                          active={open}
                          getToken={getToken}
                          codigoEntregado={buscarArtefacto(artefactos, grupo)?.codigo ?? null}
                          artefactoListo={artefactoListo}
                        />
                      </div>

                      <div className="min-w-0 space-y-4 lg:border-l lg:border-border-soft lg:pl-6">
                        {/* Correccion asistida de ESTE ejercicio. Va por
                          ejercicio y no por entrega porque cada uno se corrige
                          contra su propia rubrica: una sola nota para el TP
                          entero permitiria que una pieza del ejercicio 3
                          cuente como cumplimiento de un criterio del 1. */}
                        <CorreccionIAPanel
                          enRevision={entrega.estado === "submitted"}
                          entregaId={entrega.id}
                          orden={grupo.orden}
                          getToken={getToken}
                          onCambio={(c) => {
                            // Se reemplaza la del mismo ejercicio en vez de
                            // apilar: si no, la card veria dos correcciones del
                            // mismo `orden` y el promedio dependeria de cual
                            // gana el desempate.
                            setCorreccionesIA((prev) => [...prev.filter((p) => p.id !== c.id), c])
                          }}
                        />

                        {tieneRub && (
                          <div>
                            <p className="text-[10px] font-mono uppercase tracking-wider text-muted-soft mb-1">
                              {conPropuesta ? "Rúbrica · propuesta de la IA" : "Rúbrica"}
                            </p>
                            <div className="divide-y divide-border-soft">
                              {grupo.rows.map((row) => {
                                const inputId = `crit-${row.key.replace(/[^a-zA-Z0-9_-]/g, "-")}`
                                return (
                                  <div
                                    key={row.key}
                                    data-testid={`criterio-row-${row.key}`}
                                    className="py-2.5 first:pt-0"
                                  >
                                    <div className="flex items-start justify-between gap-3">
                                      <div className="min-w-0 flex-1">
                                        <label htmlFor={inputId} className="block text-sm text-ink">
                                          {row.nombre}
                                        </label>
                                        {row.descripcion && (
                                          <p className="text-xs text-muted mt-0.5 leading-relaxed">
                                            {row.descripcion}
                                          </p>
                                        )}
                                      </div>
                                      <div className="flex items-center gap-1.5 shrink-0">
                                        <input
                                          id={inputId}
                                          type="number"
                                          min="0"
                                          max={row.puntajeMax}
                                          step="0.5"
                                          value={scoresEf[row.key] ?? ""}
                                          onChange={(e) =>
                                            setCriterioScores((prev) => ({
                                              ...prev,
                                              [row.key]: e.target.value,
                                            }))
                                          }
                                          disabled={!editable}
                                          data-testid={`criterio-puntaje-${row.key}`}
                                          className="w-16 border border-border rounded px-2 py-1.5 text-sm text-ink bg-surface focus:outline-none focus:ring-1 focus:ring-ink disabled:bg-surface-alt disabled:text-muted tabular-nums"
                                          placeholder="0"
                                        />
                                        <span className="text-xs text-muted font-mono tabular-nums">
                                          / {row.puntajeMax}
                                        </span>
                                      </div>
                                    </div>
                                    <input
                                      type="text"
                                      value={commentsEf[row.key] ?? ""}
                                      onChange={(e) =>
                                        setCriterioComments((prev) => ({
                                          ...prev,
                                          [row.key]: e.target.value,
                                        }))
                                      }
                                      disabled={!editable}
                                      data-testid={`criterio-comentario-${row.key}`}
                                      aria-label={`Comentario de ${row.nombre}`}
                                      className="mt-2 w-full border border-border rounded px-2.5 py-1.5 text-xs text-ink bg-surface focus:outline-none focus:ring-1 focus:ring-ink disabled:bg-surface-alt disabled:text-muted"
                                      placeholder="Comentario para el alumno (opcional)"
                                    />
                                  </div>
                                )
                              })}
                            </div>
                            <div className="flex items-center justify-end gap-2 pt-2.5 text-sm">
                              <span className="text-muted">Subtotal</span>
                              <span className="font-mono tabular-nums text-ink">
                                {st.filled > 0 ? st.sumP : "—"}
                                <span className="text-muted-soft"> / {st.sumMax}</span>
                              </span>
                            </div>
                          </div>
                        )}

                        {/* HU-075 (C04b): el ejercicio cuenta como revisado solo
                          cuando el docente lo acepta. Cambiar un puntaje no. */}
                        {entrega.estado === "submitted" && (
                          <div className="flex flex-wrap items-center justify-end gap-3 border-t border-border-soft pt-3">
                            {revisado ? (
                              <>
                                <span className="inline-flex items-center gap-1.5 text-sm font-medium text-success">
                                  <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                                  Revisado
                                </span>
                                <button
                                  type="button"
                                  onClick={() => volverARevisar(grupo)}
                                  className="press-shrink text-xs text-muted hover:text-ink hover:underline"
                                >
                                  Volver a revisarlo
                                </button>
                              </>
                            ) : (
                              <>
                                <span className="text-xs text-muted">
                                  {conPropuesta
                                    ? "Si estás de acuerdo con la IA, aceptala; si no, cambiá lo que haga falta y aceptá."
                                    : "Cuando termines de revisarlo, marcalo."}
                                </span>
                                <button
                                  type="button"
                                  onClick={() => aceptarEjercicio(grupo)}
                                  data-testid={`aceptar-ej-${grupo.orden}`}
                                  className="press-shrink inline-flex items-center gap-1.5 rounded-lg bg-accent-brand px-3.5 py-2 text-sm font-medium text-white hover:bg-accent-brand-deep transition-colors"
                                >
                                  <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                                  {conPropuesta ? "Aceptar la propuesta" : "Aceptar: ya lo revisé"}
                                </button>
                              </>
                            )}
                          </div>
                        )}
                      </div>
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        </div>
      )}

      {/* Formulario de calificacion (paso 3 · Publicás) */}
      <div className="rounded-2xl border border-border bg-surface p-6 shadow-[0_1px_3px_0_rgba(15,23,42,0.04)]">
        <h2 className="mb-5 flex items-center gap-3 text-lg font-semibold tracking-tight text-ink">
          {!reediting && !(yaCalificada && !loadingCalificacion) && (
            <span
              aria-hidden="true"
              className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-accent-brand-soft text-sm font-semibold text-accent-brand-deep"
            >
              3
            </span>
          )}
          {reediting
            ? "Volver a calificar"
            : yaCalificada && !loadingCalificacion
              ? "Calificación"
              : "Publicás la nota"}
        </h2>

        {loadingCalificacion && (
          <div className="flex items-center justify-center py-6">
            <div
              className="inline-block w-5 h-5 border-2 border-t-transparent rounded-full motion-safe:animate-spin"
              style={{ borderColor: "var(--color-accent-brand)", borderTopColor: "transparent" }}
            />
          </div>
        )}

        {!loadingCalificacion && calificacionError && (
          <div
            className="mb-4 rounded-lg border border-danger/30 bg-danger-soft p-3 text-xs text-danger"
            data-testid="calificacion-load-error"
          >
            {calificacionError}
          </div>
        )}

        {!loadingCalificacion && calificacionPrevia && entrega.estado === "submitted" && (
          <div
            className="mb-4 rounded-lg border border-warning/30 bg-warning-soft p-3 text-xs text-warning space-y-1"
            data-testid="reentrega-aviso"
          >
            <p className="font-medium">
              Re-entrega — nota anterior: {calificacionPrevia.nota_final}
            </p>
            <p className="whitespace-pre-wrap">
              Feedback anterior: {calificacionPrevia.feedback_general}
            </p>
            <p>El alumno volvió a entregar: calificá esta versión; reemplaza la nota anterior.</p>
          </div>
        )}

        {!loadingCalificacion && (
          <div className="space-y-4">
            {/* Nota final */}
            <div>
              <label htmlFor="nota-final" className="block text-sm font-medium text-ink mb-1.5">
                Nota final <span className="font-normal text-muted">(0 a 10)</span>
              </label>
              {/* La única nota sugerida de la pantalla (HU-075 C04): sale de
                  los criterios de la rúbrica, con la propuesta de la IA
                  incluida. El docente decide; «Aplicar» solo copia el número. */}
              {notaSugerida !== null && editable && (
                <div className="flex items-center gap-2 mb-2">
                  <span className="text-xs text-muted">
                    Nota sugerida:{" "}
                    <span className="font-mono tabular-nums text-ink">
                      {notaSugerida.toFixed(1)}
                    </span>
                  </span>
                  {todoCorregido ? (
                    <button
                      type="button"
                      onClick={() => setNota(String(notaSugerida))}
                      data-testid="aplicar-nota-sugerida-btn"
                      className="press-shrink px-2.5 py-1 rounded-md text-xs font-medium border border-border bg-surface text-ink hover:bg-surface-alt transition-colors"
                    >
                      Aplicar
                    </button>
                  ) : (
                    <span className="text-xs text-muted" data-testid="nota-sugerida-falta-corregir">
                      · se aplica con todos los ejercicios puntuados
                    </span>
                  )}
                </div>
              )}
              <input
                id="nota-final"
                type="number"
                min="0"
                max="10"
                step="0.5"
                value={nota}
                onChange={(e) => setNota(e.target.value)}
                disabled={yaCalificada && !reediting}
                data-testid="nota-final-input"
                className="w-28 border border-border rounded px-3 py-2 text-sm text-ink bg-surface focus:outline-none focus:ring-1 focus:ring-ink disabled:bg-surface-alt disabled:text-muted"
                placeholder="ej. 7.5"
              />
            </div>

            {/* Feedback general */}
            <div>
              <label htmlFor="feedback" className="block text-sm font-medium text-ink mb-1.5">
                Devolución para el alumno
              </label>
              <textarea
                id="feedback"
                rows={5}
                value={feedback}
                onChange={(e) => setFeedback(e.target.value)}
                disabled={yaCalificada && !reediting}
                data-testid="feedback-input"
                className="w-full border border-border rounded px-3 py-2 text-sm text-ink bg-surface focus:outline-none focus:ring-1 focus:ring-ink disabled:bg-surface-alt disabled:text-muted resize-none"
                placeholder="Qué le salió bien y qué tiene que mejorar..."
              />
              {hayCorreccionTerminada && (!yaCalificada || reediting) && (
                <div
                  className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted"
                  data-testid="devolucion-propuesta"
                >
                  {propuesta === "cargando" && <span>Pidiendo una propuesta de la IA...</span>}
                  {propuesta === "lista" && (
                    <span>Propuesta de la IA: revisala antes de calificar.</span>
                  )}
                  {propuesta === "error" && (
                    <span className="text-danger">
                      No se pudo pedir la propuesta de la IA. Podés escribirla vos.
                    </span>
                  )}
                  {tpEjercicios.length > 0 && ejerciciosCorregidosIA < tpEjercicios.length && (
                    <span data-testid="propuesta-cobertura">
                      La IA corrigió {ejerciciosCorregidosIA} de {tpEjercicios.length} ejercicios:
                      la propuesta habla solo de esos.
                    </span>
                  )}
                  <button
                    type="button"
                    onClick={() => void proponerConCuidado()}
                    disabled={propuesta === "cargando"}
                    data-testid="volver-a-proponer-btn"
                    className="underline hover:text-ink disabled:opacity-50"
                  >
                    {propuesta === "lista" ? "Volver a proponer" : "Proponer con la IA"}
                  </button>
                </div>
              )}
            </div>

            {/* La rubrica por criterio (F4) vive ahora agrupada por ejercicio en
                las tarjetas de arriba (F17): codigo + criterios + subtotal juntos.
                El payload al backend (`detalle_criterios`) no cambia — sigue
                serializandose desde `rubricaRows` + `criterioScores/Comments`. */}

            {calificacion && (
              <p className="text-xs text-muted font-mono">
                Calificado el{" "}
                {new Date(calificacion.graded_at).toLocaleString("es-AR", {
                  day: "2-digit",
                  month: "2-digit",
                  year: "2-digit",
                  hour: "2-digit",
                  minute: "2-digit",
                })}
              </p>
            )}

            {submitError && (
              <div className="rounded-lg border border-danger/30 bg-danger-soft p-3 text-xs text-danger">
                {submitError}
              </div>
            )}

            {descargaError && (
              <div className="rounded-lg border border-warning/30 bg-warning-soft p-3 text-xs text-warning">
                {descargaError}
              </div>
            )}

            {/* Acciones */}
            <div className="flex items-center gap-3 pt-2 flex-wrap">
              {/* Descargar lo que el alumno entregó. Deshabilitado en las
                  entregas LEGACY: no tienen artefacto y nunca lo van a tener. */}
              <button
                type="button"
                onClick={() => void handleDescargarEntrega()}
                disabled={descargando || entrega.legacy}
                data-testid="descargar-entrega-btn"
                title={
                  entrega.legacy
                    ? "Entrega anterior a que se guardara el código"
                    : "Descargar el código que entregó el alumno"
                }
                className="px-4 py-2 rounded text-sm font-medium border border-subtle text-secondary hover:bg-surface-hover disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {descargando ? "Descargando..." : "Descargar entrega"}
              </button>

              {/* Boton Calificar — solo si aun no fue calificada */}
              {entrega.estado === "submitted" && (
                <button
                  type="button"
                  onClick={() => void handleCalificar()}
                  disabled={submitting}
                  data-testid="calificar-btn"
                  className="px-4 py-2 rounded text-sm font-medium text-white disabled:opacity-60"
                  style={{ backgroundColor: "var(--color-accent-brand)" }}
                  onMouseEnter={(e) => {
                    if (!submitting)
                      e.currentTarget.style.backgroundColor = "var(--color-accent-brand-deep)"
                  }}
                  onMouseLeave={(e) => {
                    e.currentTarget.style.backgroundColor = "var(--color-accent-brand)"
                  }}
                >
                  {submitting
                    ? "Guardando..."
                    : queueMode
                      ? "Publicar y siguiente"
                      : "Publicar nota"}
                </button>
              )}

              {/* Boton Re-calificar — reabre el form de una entrega ya
                  calificada con la nota/feedback actuales (BUG-3 / NB-4) */}
              {yaCalificada && !reediting && (
                <button
                  type="button"
                  onClick={() => {
                    setReediting(true)
                    setSubmitError(null)
                  }}
                  data-testid="reeditar-btn"
                  className="press-shrink px-4 py-2 rounded-md text-sm font-medium border border-border bg-surface text-ink hover:bg-surface-alt transition-colors"
                >
                  Re-calificar
                </button>
              )}

              {/* Modo re-calificacion: guardar (PATCH) + cancelar */}
              {reediting && (
                <>
                  <button
                    type="button"
                    onClick={() => void handleRecalificar()}
                    disabled={submitting}
                    data-testid="guardar-recalificacion-btn"
                    className="px-4 py-2 rounded text-sm font-medium text-white disabled:opacity-60"
                    style={{ backgroundColor: "var(--color-accent-brand)" }}
                    onMouseEnter={(e) => {
                      if (!submitting)
                        e.currentTarget.style.backgroundColor = "var(--color-accent-brand-deep)"
                    }}
                    onMouseLeave={(e) => {
                      e.currentTarget.style.backgroundColor = "var(--color-accent-brand)"
                    }}
                  >
                    {submitting
                      ? "Guardando..."
                      : queueMode
                        ? "Guardar y siguiente"
                        : "Guardar cambios"}
                  </button>
                  <button
                    type="button"
                    onClick={handleCancelReedit}
                    disabled={submitting}
                    data-testid="cancelar-recalificacion-btn"
                    className="press-shrink px-4 py-2 rounded-md text-sm font-medium border border-border bg-surface text-ink hover:bg-surface-alt disabled:opacity-60 transition-colors"
                  >
                    Cancelar
                  </button>
                </>
              )}

              {/* Boton Devolver — solo si ya fue calificada (graded) y no se
                  esta re-calificando (evita acciones ambiguas mid-edit). En modo
                  cola se oculta: devolver es una acción aparte del flujo de
                  avance; el docente la hace desde la lista una vez cerrada la cola. */}
              {entrega.estado === "graded" && !reediting && !queueMode && (
                <button
                  type="button"
                  onClick={() => {
                    setSeleccionPedido(new Set())
                    setSubmitError(null)
                    setPedirOpen(true)
                  }}
                  disabled={devolviendo}
                  data-testid="devolver-btn"
                  className="press-shrink px-4 py-2 rounded-md text-sm font-medium border border-border bg-surface text-ink hover:bg-surface-alt disabled:opacity-60 transition-colors"
                >
                  Pedir corrección
                </button>
              )}

              {/* Choque con otro docente (mockup aprobado 14/12/2026). */}
              {choque && (
                <Modal
                  isOpen={true}
                  onClose={() => void dejarSuNota()}
                  title="Esta entrega ya tiene nota"
                  size="sm"
                >
                  <div
                    role="alertdialog"
                    aria-label="Esta entrega ya tiene nota"
                    data-testid="choque-calificacion"
                    className="space-y-3 text-sm"
                  >
                    <p className="flex items-start gap-2 text-body">
                      <AlertTriangle
                        className="mt-0.5 h-4 w-4 shrink-0 text-warning"
                        aria-hidden="true"
                      />
                      <span>
                        <strong className="text-ink [overflow-wrap:anywhere]">
                          {quienCalifico(choque.vigente)}
                        </strong>{" "}
                        la publicó{" "}
                        {haceCuanto(choque.vigente.updated_at ?? choque.vigente.graded_at)},
                        mientras vos la corregías.
                      </span>
                    </p>
                    <div className="grid grid-cols-2 gap-2">
                      <div className="rounded-lg border border-border-soft bg-surface-alt px-3 py-2">
                        <div className="text-xs uppercase tracking-wider text-muted">Su nota</div>
                        <div
                          className="text-2xl font-semibold tabular-nums text-ink"
                          data-testid="choque-su-nota"
                        >
                          {choque.vigente.nota_final}
                        </div>
                        <div className="text-xs text-muted">publicada</div>
                      </div>
                      <div className="rounded-lg bg-accent-brand-soft px-3 py-2">
                        <div className="text-xs uppercase tracking-wider text-accent-brand-deep">
                          Tu nota
                        </div>
                        <div
                          className="text-2xl font-semibold tabular-nums text-accent-brand-deep"
                          data-testid="choque-tu-nota"
                        >
                          {choque.body.nota_final}
                        </div>
                        <div className="text-xs text-muted">sin publicar</div>
                      </div>
                    </div>
                    {choque.vigente.feedback_general && (
                      <p className="border-l-[3px] border-border pl-2.5 text-xs text-body whitespace-pre-wrap">
                        «{choque.vigente.feedback_general}»
                      </p>
                    )}
                    <p className="text-xs text-muted">
                      Si dejás su nota, se descarta lo que cargaste. Si la reemplazás, el alumno ve
                      la tuya.
                    </p>
                    <div className="flex flex-col-reverse gap-2 pt-1 sm:flex-row sm:justify-end">
                      <button
                        type="button"
                        onClick={() => void dejarSuNota()}
                        disabled={resolviendoChoque}
                        data-testid="choque-dejar-btn"
                        className="press-shrink px-4 py-2 rounded-md text-sm font-medium border border-border bg-surface text-ink hover:bg-surface-alt transition-colors disabled:opacity-60"
                      >
                        Dejar su nota
                      </button>
                      <button
                        type="button"
                        onClick={() => void reemplazarConMiNota()}
                        disabled={resolviendoChoque}
                        data-testid="choque-reemplazar-btn"
                        className="press-shrink px-4 py-2 rounded-md text-sm font-medium text-white bg-accent-brand hover:bg-accent-brand-deep transition-colors disabled:opacity-60"
                      >
                        Reemplazar con mi nota
                      </button>
                    </div>
                  </div>
                </Modal>
              )}

              {/* HU-075 (C04): lo que va a ver el alumno, antes de publicar. */}
              {confirmarOpen && (
                <Modal
                  isOpen={true}
                  onClose={() => setConfirmarOpen(false)}
                  title="¿Publicar la nota?"
                  size="sm"
                >
                  <div data-testid="confirmar-publicar-modal" className="space-y-4 text-sm">
                    <p className="text-body">
                      Esto es lo que va a ver{" "}
                      <strong className="text-ink">
                        {studentShortLabel(entrega.student_pseudonym, profilesMap)}
                      </strong>
                      :
                    </p>
                    <div className="rounded-xl border border-border bg-canvas p-4 space-y-3">
                      <p className="flex items-baseline gap-2">
                        <span className="text-xs uppercase tracking-wider text-muted">Nota:</span>{" "}
                        <span className="font-mono text-2xl font-semibold text-ink">{nota}</span>{" "}
                        <span className="text-muted">/ 10</span>
                      </p>
                      <div>
                        <span className="text-xs uppercase tracking-wider text-muted">
                          Tu devolución
                        </span>
                        <p className="mt-1 whitespace-pre-wrap text-ink">{feedback.trim()}</p>
                      </div>
                      {tieneRubrica && (
                        <p className="text-xs text-muted">
                          Y los puntajes y comentarios de cada criterio de la rúbrica.
                        </p>
                      )}
                    </div>
                    {entrega.estado === "submitted" &&
                      totalARevisar > 0 &&
                      nRevisados < totalARevisar && (
                        <p className="flex items-start gap-2 rounded-lg bg-warning-soft px-3 py-2 text-xs text-body">
                          <AlertTriangle
                            className="mt-0.5 h-3.5 w-3.5 shrink-0 text-warning"
                            aria-hidden="true"
                          />
                          Te falta revisar {totalARevisar - nRevisados} de {totalARevisar}{" "}
                          ejercicios. Podés publicar igual: la nota la decidís vos.
                        </p>
                      )}
                    <div className="flex justify-end gap-2 pt-1">
                      <button
                        type="button"
                        onClick={() => setConfirmarOpen(false)}
                        className="press-shrink px-4 py-2 rounded-md text-sm font-medium border border-border bg-surface text-ink hover:bg-surface-alt transition-colors"
                      >
                        Volver
                      </button>
                      <button
                        type="button"
                        onClick={() => void publicarConfirmado()}
                        data-testid="confirmar-publicar-btn"
                        className="press-shrink px-4 py-2 rounded-md text-sm font-medium text-white bg-accent-brand hover:bg-accent-brand-deep transition-colors"
                      >
                        {queueMode ? "Publicar y seguir" : "Publicar"}
                      </button>
                    </div>
                  </div>
                </Modal>
              )}

              {pedirOpen && (
                <Modal
                  isOpen={true}
                  onClose={() => setPedirOpen(false)}
                  title="Pedir corrección"
                  size="sm"
                >
                  <div data-testid="pedir-correccion-modal" className="space-y-3">
                    {/* Aviso, no bloqueo (change aviso-devolver-aprobada): con
                        nota aprobada, devolver suele ser un error de clic. Se
                        puede igual; el backend no lo impide a proposito. */}
                    {aprobada && notaVigente !== null && (
                      <p
                        data-testid="pedir-correccion-aviso-aprobada"
                        className="flex items-start gap-2 rounded-md bg-warning-soft px-3 py-2.5 text-sm text-body"
                      >
                        <AlertTriangle
                          className="mt-0.5 h-4 w-4 shrink-0 text-warning"
                          aria-hidden="true"
                        />
                        <span>
                          <strong className="font-semibold text-ink">
                            Este trabajo está aprobado (nota {notaVigente.toLocaleString("es-AR")}).
                          </strong>{" "}
                          Pedir corrección lo vuelve a dejar pendiente para el alumno.
                        </span>
                      </p>
                    )}
                    <p className="text-sm text-body">
                      Elegí qué ejercicios tiene que rehacer el alumno. Los demás quedan como están,
                      con el código que entregó.
                    </p>
                    <ul className="space-y-2">
                      {entrega.ejercicio_estados.map((ej) => {
                        const titulo = resolveTituloEjercicio(ej, tpEjercicios)
                        return (
                          <li key={ej.orden}>
                            <label className="flex items-center gap-2 text-sm text-ink">
                              <input
                                type="checkbox"
                                data-testid={`pedir-correccion-ej-${ej.orden}`}
                                checked={seleccionPedido.has(ej.orden)}
                                onChange={(e) => {
                                  const next = new Set(seleccionPedido)
                                  if (e.target.checked) next.add(ej.orden)
                                  else next.delete(ej.orden)
                                  setSeleccionPedido(next)
                                }}
                              />
                              Ejercicio {ej.orden}
                              {titulo ? `: ${titulo}` : ""}
                            </label>
                          </li>
                        )
                      })}
                    </ul>
                    <div className="flex justify-end gap-2 pt-2">
                      <button
                        type="button"
                        onClick={() => setPedirOpen(false)}
                        disabled={devolviendo}
                        className="press-shrink px-4 py-2 rounded-md text-sm font-medium border border-border bg-surface text-ink hover:bg-surface-alt disabled:opacity-60 transition-colors"
                      >
                        Cancelar
                      </button>
                      <button
                        type="button"
                        onClick={() => void handlePedirCorreccion()}
                        disabled={devolviendo || seleccionPedido.size === 0}
                        data-testid="pedir-correccion-confirmar-btn"
                        className="px-4 py-2 rounded text-sm font-medium text-white disabled:opacity-60"
                        style={{ backgroundColor: "var(--color-accent-brand)" }}
                      >
                        {devolviendo
                          ? "Pidiendo..."
                          : aprobada
                            ? "Pedir corrección igual"
                            : "Confirmar"}
                      </button>
                    </div>
                  </div>
                </Modal>
              )}

              {entrega.estado === "returned" && (
                <p className="text-sm text-muted" data-testid="pedidos-correccion">
                  Corrección pedida: {textoPedidos(entrega.ejercicio_estados)}
                </p>
              )}

              {/* Controles de la cola (F5): saltar esta entrega sin calificar y
                  salir de la cola. El auto-avance tras guardar lo dispara
                  `onUpdated` (lo maneja `BatchGradingView`). */}
              {queueControls && (
                <>
                  <button
                    type="button"
                    onClick={queueControls.onSkip}
                    disabled={submitting}
                    data-testid="saltar-entrega-btn"
                    className="press-shrink inline-flex items-center gap-1.5 px-4 py-2 rounded-md text-sm font-medium border border-border bg-surface text-ink hover:bg-surface-alt disabled:opacity-60 transition-colors"
                  >
                    <SkipForward className="h-3.5 w-3.5" aria-hidden="true" />
                    Saltar
                  </button>
                  <button
                    type="button"
                    onClick={queueControls.onExit}
                    data-testid="salir-cola-btn"
                    className="press-shrink ml-auto px-4 py-2 rounded-md text-sm font-medium text-muted hover:text-ink hover:bg-surface-alt transition-colors"
                  >
                    Salir de la cola
                  </button>
                </>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
