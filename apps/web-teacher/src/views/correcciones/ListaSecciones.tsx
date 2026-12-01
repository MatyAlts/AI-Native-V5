/**
 * Lista de Correcciones en cuatro secciones (change `correcciones-lista-secciones`).
 *
 * Criterio de aceptacion visual: el mockup aprobado en
 * `openspec/changes/correcciones-lista-secciones/mockups/lista-secciones.html`.
 *
 * Datos (design.md D1-D4):
 *   - Los TOTALES salen de `GET /entregas/conteos`, nunca de contar filas: el
 *     servidor comparte el alcance con el listado, asi que coinciden.
 *   - Una consulta por seccion, con su `estado` fijo. Las secciones cerradas
 *     (Corregido y En proceso arrancan asi) no piden nada hasta abrirse.
 *   - Pendientes pide hasta 200 por pagina y ordena en el cliente por
 *     `submitted_at` DESCENDENTE (HU-075 C03: la más nueva primero; antes era
 *     ascendente): el listado ordena por `id`, no por fecha. Con
 *     mas de 200 pendientes el orden vale dentro de lo cargado (Risks).
 *   - Cada seccion filtra ADEMAS por estado en el cliente. No es redundante del
 *     todo: si el servidor (o un mock) devolviera de mas, una entrega no puede
 *     aparecer en dos secciones a la vez.
 */
import { Input } from "@platform/ui"
import { useInfiniteQuery, useQuery } from "@tanstack/react-query"
import {
  ArrowRight,
  Check,
  ChevronDown,
  Inbox,
  Layers,
  type LucideIcon,
  Pencil,
  Search,
  Undo2,
  X,
} from "lucide-react"
import { type ReactNode, useEffect, useMemo, useRef, useState } from "react"
import { useStudentProfiles } from "../../hooks/useStudentProfiles"
import {
  type EntregaDocente,
  type EntregaEstado,
  type TareaPractica,
  entregasDocenteApi,
  tareasPracticasApi,
} from "../../lib/api"
import { useTutorialDeVista } from "../../tour/useTutorialDeVista"
import { correccionesTour } from "../../tour/vistas"
import { studentShortLabel } from "../../utils/docenteLabels"
import { estadoEntrega } from "../../utils/estadoEntrega"
import { textoPedidosReentrega } from "../../utils/pedidosCorreccion"

// Un item de la cola de correccion en lote (F5): la entrega + su TP ya resuelta.
export interface QueueItem {
  entrega: EntregaDocente
  tarea: TareaPractica | null
}

type SeccionKey = "pendientes" | "devueltas" | "corregidos" | "proceso"

interface Seccion {
  key: SeccionKey
  estado: EntregaEstado
  titulo: string
  /** Rotulo corto del resumen de arriba. */
  corto: string
  ayuda: ReactNode
  Icono: LucideIcon
  /**
   * Clases de color, copiadas del CSS del mockup: `icono` es el circulo y la
   * pastilla del total, `cabecera` el tinte del encabezado de la seccion y
   * `resumen` el borde de su acceso arriba.
   */
  tono: { icono: string; cabecera: string; resumen: string }
  abiertaAlInicio: boolean
  /** Filas por pagina pedidas al servidor. */
  limite: number
}

// Textos de ayuda: los del mockup aprobado (spec "Texto de ayuda por seccion").
export const SECCIONES: readonly [Seccion, Seccion, Seccion, Seccion] = [
  {
    key: "pendientes",
    estado: "submitted",
    titulo: "Pendiente a corregir",
    corto: "Pendiente a corregir",
    ayuda:
      "El alumno ya entregó y espera tu nota. Las re-entregas aparecen marcadas y te dicen qué ejercicio rehízo. Están ordenadas de la más nueva a la más vieja.",
    Icono: Inbox,
    tono: {
      icono: "bg-accent-brand-soft text-accent-brand-deep",
      cabecera: "bg-[color-mix(in_oklch,var(--color-accent-brand-soft)_35%,var(--color-surface))]",
      resumen: "border-[color-mix(in_oklch,var(--color-accent-brand)_35%,var(--color-border))]",
    },
    abiertaAlInicio: true,
    limite: 200,
  },
  {
    key: "devueltas",
    estado: "returned",
    titulo: "Correcciones devueltas para mejoras",
    corto: "Devueltas para mejoras",
    ayuda: (
      <>
        Le pediste al alumno que rehaga algún ejercicio. No tenés que hacer nada: cuando lo vuelva a
        entregar, pasa a <em>Pendiente a corregir</em> y vas a tener que corregirlo de nuevo.
      </>
    ),
    Icono: Undo2,
    tono: {
      icono: "bg-warning-soft text-warning",
      cabecera: "bg-[color-mix(in_oklch,var(--color-warning-soft)_55%,var(--color-surface))]",
      resumen: "border-border",
    },
    abiertaAlInicio: true,
    limite: 50,
  },
  {
    key: "corregidos",
    estado: "graded",
    titulo: "Corregido",
    corto: "Corregido",
    ayuda: "El alumno ya ve la nota. No tenés nada pendiente acá.",
    Icono: Check,
    tono: {
      icono: "bg-success-soft text-success",
      cabecera: "bg-[color-mix(in_oklch,var(--color-success-soft)_55%,var(--color-surface))]",
      resumen: "border-border",
    },
    abiertaAlInicio: false,
    limite: 50,
  },
  {
    key: "proceso",
    estado: "draft",
    titulo: "Trabajos en proceso",
    corto: "Trabajos en proceso",
    ayuda:
      "El alumno abrió el TP pero todavía no lo entregó. Es para que veas quién está trabajando: no hay nada que corregir.",
    Icono: Pencil,
    tono: {
      icono: "border border-border-soft bg-surface-alt text-neutral",
      cabecera: "bg-surface",
      resumen: "border-border",
    },
    abiertaAlInicio: false,
    limite: 50,
  },
]

/** Filas que muestra cada seccion antes de "Ver las N restantes" (D3). */
export const FILAS_INICIALES = 5
/** Tope de filas cargadas por seccion mientras hay una busqueda activa (Risks). */
const TOPE_BUSQUEDA = 200

interface Props {
  comisionId: string
  getToken: () => Promise<string | null>
  onSelectEntrega: (entrega: EntregaDocente, tarea: TareaPractica | null) => void
  onStartBatch: (queue: QueueItem[]) => void
}

export function ListaSecciones({ comisionId, getToken, onSelectEntrega, onStartBatch }: Props) {
  // Filtro por TP (HU-012): se guarda junto a la comision en la que se eligio,
  // y cualquier cambio de comision lo descarta en el mismo render (ningun
  // pedido sale con la comision nueva y el TP viejo).
  const [tpSeleccion, setTpSeleccion] = useState<{ comisionId: string; tpId: string }>({
    comisionId,
    tpId: "",
  })
  if (tpSeleccion.comisionId !== comisionId) {
    setTpSeleccion({ comisionId, tpId: "" })
  }
  const tpFilter = tpSeleccion.comisionId === comisionId ? tpSeleccion.tpId : ""

  const [abiertas, setAbiertas] = useState<Record<SeccionKey, boolean>>(
    () =>
      Object.fromEntries(SECCIONES.map((s) => [s.key, s.abiertaAlInicio])) as Record<
        SeccionKey,
        boolean
      >,
  )
  // "Ver las N restantes" queda atado al filtro en el que se pidio: al cambiar
  // de TP o de comision, cada seccion vuelve a mostrar 5 filas.
  const claveFiltro = `${comisionId}|${tpFilter}`
  const [verTodasEstado, setVerTodasEstado] = useState<{
    clave: string
    mapa: Partial<Record<SeccionKey, boolean>>
  }>({ clave: claveFiltro, mapa: {} })
  const verTodas = verTodasEstado.clave === claveFiltro ? verTodasEstado.mapa : {}
  const mostrarTodas = (key: SeccionKey) =>
    setVerTodasEstado({ clave: claveFiltro, mapa: { ...verTodas, [key]: true } })
  const [studentQuery, setStudentQuery] = useState("")
  const profilesMap = useStudentProfiles(comisionId, getToken)
  const refs = useRef<Partial<Record<SeccionKey, HTMLElement | null>>>({})

  const conteosQuery = useQuery({
    queryKey: ["entregas-conteos", comisionId, tpFilter],
    queryFn: () =>
      entregasDocenteApi.conteos(
        { comision_id: comisionId, ...(tpFilter ? { tarea_practica_id: tpFilter } : {}) },
        getToken,
      ),
    enabled: !!comisionId,
  })

  // Una consulta por seccion. Los hooks van siempre en el mismo orden.
  const qPend = useSeccionQuery(SECCIONES[0], comisionId, tpFilter, abiertas.pendientes, getToken)
  const qDev = useSeccionQuery(SECCIONES[1], comisionId, tpFilter, abiertas.devueltas, getToken)
  const qOk = useSeccionQuery(SECCIONES[2], comisionId, tpFilter, abiertas.corregidos, getToken)
  const qProc = useSeccionQuery(SECCIONES[3], comisionId, tpFilter, abiertas.proceso, getToken)
  const queries = { pendientes: qPend, devueltas: qDev, corregidos: qOk, proceso: qProc }

  // TPs de la comision para el selector (200 es el tope del endpoint).
  const tpsQuery = useQuery({
    queryKey: ["tareas-practicas-comision", comisionId],
    queryFn: () => tareasPracticasApi.list({ comision_id: comisionId, limit: 200 }, getToken),
    enabled: !!comisionId,
  })
  const tpsComision = useMemo<TareaPractica[]>(
    () => [...(tpsQuery.data?.data ?? [])].sort((a, b) => a.codigo.localeCompare(b.codigo)),
    [tpsQuery.data],
  )
  const tareasByID = useMemo(
    () => Object.fromEntries(tpsComision.map((t) => [t.id, t])) as Record<string, TareaPractica>,
    [tpsComision],
  )
  const tpElegido = tpFilter ? tareasByID[tpFilter] : undefined

  const q = studentQuery.trim().toLowerCase()

  // Busqueda: mientras hay texto, las secciones ABIERTAS cargan sus paginas
  // (hasta TOPE_BUSQUEDA) para que la busqueda no se quede en las 5 primeras.
  useEffect(() => {
    if (!q) return
    for (const s of SECCIONES) {
      const query = queries[s.key]
      if (!abiertas[s.key] || !query.hasNextPage || query.isFetchingNextPage) continue
      if (query.filas.length >= TOPE_BUSQUEDA) continue
      void query.fetchNextPage()
    }
  })

  const coincide = (e: EntregaDocente) =>
    !q ||
    studentShortLabel(e.student_pseudonym, profilesMap).toLowerCase().includes(q) ||
    e.student_pseudonym.toLowerCase().includes(q)

  const filasDe = (s: Seccion): EntregaDocente[] => {
    const base = queries[s.key].filas.filter((e) => e.estado === s.estado && coincide(e))
    if (s.key !== "pendientes") return base
    return [...base].sort(
      (a, b) => new Date(b.submitted_at ?? 0).getTime() - new Date(a.submitted_at ?? 0).getTime(),
    )
  }

  const tareaDe = (e: EntregaDocente): TareaPractica | null =>
    tareasByID[e.tarea_practica_id] ?? null

  // Cola del lote: las pendientes cargadas que respetan TP (server-side) y busqueda.
  // La LISTA muestra la más nueva primero (HU-075 C03), pero el lote sigue
  // corrigiendo por orden de llegada: la que más espera va primero.
  const pendientes = [...filasDe(SECCIONES[0])].reverse()
  const cola: QueueItem[] = pendientes.map((e) => ({ entrega: e, tarea: tareaDe(e) }))

  const conteos = conteosQuery.data
  // Un total que no es numero (respuesta inesperada) se muestra como "sin dato",
  // nunca como 0: un cero falso es justo el defecto que este cambio corrige.
  const totalDe = (s: Seccion): number | null => {
    const v = conteos?.[s.estado]
    return typeof v === "number" ? v : null
  }

  const irASeccion = (key: SeccionKey) => {
    setAbiertas((prev) => ({ ...prev, [key]: true }))
    // Espera al render de la seccion abierta antes de desplazar.
    requestAnimationFrame(() => {
      refs.current[key]?.scrollIntoView?.({ behavior: "smooth", block: "start" })
    })
  }

  useTutorialDeVista(correccionesTour, !qPend.isLoading)

  return (
    <div className="space-y-5" data-testid="entregas-list-view">
      {/* Resumen: cuatro accesos con los totales reales de la comision. */}
      <nav
        aria-label="Resumen por sección"
        data-tour="correcciones:secciones"
        className="grid grid-cols-2 gap-2.5 lg:grid-cols-4"
      >
        {SECCIONES.map((s) => (
          <button
            key={s.key}
            type="button"
            onClick={() => irASeccion(s.key)}
            data-testid={`resumen-${s.key}`}
            className={`press-shrink flex items-center gap-3 rounded-xl border ${s.tono.resumen} bg-surface px-3.5 py-3 text-left shadow-[0_1px_2px_0_rgba(0,0,0,0.04)] transition-colors hover:bg-surface-alt`}
          >
            <span
              className={`inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full ${s.tono.icono}`}
            >
              <s.Icono className="h-4 w-4" aria-hidden="true" />
            </span>
            <span className="min-w-0">
              <span className="block font-mono text-xl font-semibold leading-none tabular-nums text-ink">
                <Total valor={totalDe(s)} />
              </span>
              <span className="mt-1 block text-xs text-muted">{s.corto}</span>
            </span>
          </button>
        ))}
      </nav>

      {conteosQuery.isError && (
        <p className="text-xs text-danger" role="alert">
          No pudimos cargar los totales. Las secciones muestran lo que se pudo cargar.
        </p>
      )}

      {/* Toolbar: TP + busqueda por alumno */}
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex w-full flex-col gap-1 sm:w-auto">
          <span className="text-[11px] font-medium uppercase tracking-wide text-muted">
            Trabajo práctico
          </span>
          <select
            // "Filtro por TP" es el contrato de aceptacion de HU-012; la etiqueta
            // visible ("Trabajo practico") es la del mockup.
            aria-label="Filtro por TP"
            value={tpFilter}
            onChange={(e) => setTpSeleccion({ comisionId, tpId: e.target.value })}
            data-testid="filtro-tp"
            className={`w-full rounded-lg border sm:w-auto sm:max-w-xs px-3 py-2 text-sm font-medium text-ink ${
              tpFilter ? "border-accent-brand bg-accent-brand-soft/40" : "border-border bg-surface"
            }`}
          >
            <option value="">Todos los TPs</option>
            {tpsComision.map((t) => (
              <option key={t.id} value={t.id}>
                {t.codigo} · {t.titulo}
              </option>
            ))}
          </select>
        </label>

        <div className="relative w-full sm:ml-auto sm:w-64">
          <Search
            aria-hidden="true"
            className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-soft"
          />
          <Input
            type="text"
            value={studentQuery}
            onChange={(e) => setStudentQuery(e.target.value)}
            placeholder="Buscar por alumno..."
            aria-label="Buscar entregas por alumno"
            data-testid="entregas-student-search"
            className="pl-9 pr-9"
          />
          {studentQuery && (
            <button
              type="button"
              onClick={() => setStudentQuery("")}
              aria-label="Limpiar busqueda"
              data-testid="entregas-student-search-clear"
              className="press-shrink absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-muted-soft transition-colors hover:bg-surface-alt hover:text-ink"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      {tpFilter && (
        <p className="text-sm text-muted" data-testid="filtro-tp-activo">
          Mostrando sólo <strong className="text-ink">{tpElegido?.codigo ?? "este TP"}</strong>: las
          cuatro secciones y sus números cuentan nada más ese TP.{" "}
          <button
            type="button"
            onClick={() => setTpSeleccion({ comisionId, tpId: "" })}
            className="font-medium text-accent-brand-deep underline underline-offset-2"
          >
            Ver todos los TPs
          </button>
        </p>
      )}

      {q && (
        <p className="text-xs text-muted-soft" data-testid="busqueda-alcance">
          La búsqueda recorre las secciones abiertas (hasta {TOPE_BUSQUEDA} trabajos por sección).
        </p>
      )}

      <div className="space-y-3" data-tour="correcciones:lista">
        {SECCIONES.map((s) => {
          const query = queries[s.key]
          const abierta = abiertas[s.key]
          const filas = filasDe(s)
          const total = totalDe(s)
          const expandida = !!verTodas[s.key] || !!q
          const visibles = expandida ? filas : filas.slice(0, FILAS_INICIALES)
          const cargadas = query.filas.filter((e) => e.estado === s.estado).length
          // Restantes sobre el TOTAL real (D3), no sobre lo cargado.
          const restantes = q ? 0 : Math.max(0, (total ?? cargadas) - visibles.length)
          const cuerpoId = `seccion-${s.key}-cuerpo`
          return (
            <section
              key={s.key}
              id={s.key}
              ref={(el) => {
                refs.current[s.key] = el
              }}
              data-testid={`seccion-${s.key}`}
              data-abierta={abierta}
              className="scroll-mt-4 overflow-hidden rounded-xl border border-border bg-surface shadow-[0_1px_2px_0_rgba(0,0,0,0.04)]"
            >
              <div className={`flex flex-wrap items-start gap-3 p-4 ${s.tono.cabecera}`}>
                <button
                  type="button"
                  aria-expanded={abierta}
                  aria-controls={cuerpoId}
                  onClick={() => setAbiertas((prev) => ({ ...prev, [s.key]: !prev[s.key] }))}
                  className="flex w-full min-w-0 items-start gap-3 text-left sm:w-auto sm:flex-1"
                >
                  <span
                    className={`inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full ${s.tono.icono}`}
                  >
                    <s.Icono className="h-[18px] w-[18px]" aria-hidden="true" />
                  </span>
                  <span className="min-w-0 flex-1">
                    <h2 className="flex items-center gap-2 text-[15px] font-semibold text-ink">
                      {s.titulo}
                      <span
                        className={`rounded-full px-2.5 py-0.5 text-xs font-semibold tabular-nums ${s.tono.icono}`}
                        data-testid={`total-${s.key}`}
                      >
                        <Total valor={total} />
                      </span>
                    </h2>
                    <span
                      className="mt-1 block text-[13px] leading-relaxed text-muted"
                      data-testid={`ayuda-${s.key}`}
                    >
                      {s.ayuda}
                    </span>
                  </span>
                  <ChevronDown
                    aria-hidden="true"
                    className={`mt-2 h-4 w-4 shrink-0 text-muted transition-transform ${abierta ? "rotate-180" : ""}`}
                  />
                </button>
                {s.key === "pendientes" && cola.length > 0 && (
                  <button
                    type="button"
                    onClick={() => onStartBatch(cola)}
                    data-testid="corregir-en-lote-btn"
                    data-tour="correcciones:lote"
                    className="press-shrink ml-11 inline-flex items-center gap-2 rounded-lg bg-accent-brand sm:ml-0 px-3.5 py-2 text-sm font-medium text-white transition-colors hover:bg-accent-brand-deep"
                  >
                    <Layers className="h-4 w-4" aria-hidden="true" />
                    Corregir en lote ·{" "}
                    <span className="font-mono tabular-nums" data-testid="lote-n">
                      {cola.length}
                    </span>
                  </button>
                )}
              </div>

              {abierta && (
                <div id={cuerpoId} className="border-t border-border-soft">
                  {query.isLoading && (
                    <div className="space-y-2 p-4" aria-busy="true">
                      {[0, 1].map((i) => (
                        <div key={i} className="skeleton h-11 rounded-lg" />
                      ))}
                    </div>
                  )}
                  {query.isError && (
                    <p className="p-4 text-sm text-danger" role="alert">
                      No pudimos cargar esta sección.{" "}
                      <span className="font-mono text-xs">{String(query.error)}</span>
                    </p>
                  )}
                  {!query.isLoading && !query.isError && filas.length === 0 && (
                    <p className="p-4 text-sm text-muted" data-testid={`vacio-${s.key}`}>
                      {q
                        ? "Ningún alumno coincide en esta sección."
                        : tpFilter
                          ? "No hay trabajos de este TP en esta sección"
                          : "No hay trabajos en esta sección."}
                    </p>
                  )}
                  {visibles.length > 0 && (
                    <ul className="divide-y divide-border-soft" data-testid="entregas-table">
                      {visibles.map((e) => (
                        <Fila
                          key={e.id}
                          entrega={e}
                          tarea={tareaDe(e)}
                          seccion={s.key}
                          alumno={studentShortLabel(e.student_pseudonym, profilesMap)}
                          onClick={() => onSelectEntrega(e, tareaDe(e))}
                        />
                      ))}
                    </ul>
                  )}
                  {restantes > 0 && !query.isLoading && (
                    <div className="border-t border-border-soft p-2.5 text-center">
                      <button
                        type="button"
                        disabled={query.isFetchingNextPage}
                        data-testid={`ver-restantes-${s.key}`}
                        onClick={() => {
                          mostrarTodas(s.key)
                          if (visibles.length >= cargadas && query.hasNextPage) {
                            void query.fetchNextPage()
                          }
                        }}
                        className="press-shrink rounded-md px-3 py-1.5 text-sm font-medium text-accent-brand-deep hover:bg-surface-alt disabled:opacity-60"
                      >
                        {query.isFetchingNextPage
                          ? "Cargando…"
                          : restantes === 1
                            ? "Ver la restante"
                            : `Ver las ${restantes} restantes`}
                      </button>
                    </div>
                  )}
                </div>
              )}
            </section>
          )
        })}
      </div>
    </div>
  )
}

function Total({ valor }: { valor: number | null }) {
  return valor === null ? <span aria-label="sin dato">—</span> : <>{valor}</>
}

// ─── Datos de una seccion ─────────────────────────────────────────────

function useSeccionQuery(
  seccion: Seccion,
  comisionId: string,
  tpFilter: string,
  abierta: boolean,
  getToken: () => Promise<string | null>,
) {
  const query = useInfiniteQuery({
    queryKey: ["entregas-docente", comisionId, seccion.estado, tpFilter],
    queryFn: ({ pageParam }) =>
      entregasDocenteApi.list(
        {
          comision_id: comisionId,
          estado: seccion.estado,
          limit: seccion.limite,
          ...(tpFilter ? { tarea_practica_id: tpFilter } : {}),
          ...(pageParam ? { cursor: pageParam } : {}),
        },
        getToken,
      ),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (lastPage) => lastPage.meta.cursor_next ?? undefined,
    // D2: una seccion cerrada no pide nada hasta que el docente la abre.
    enabled: !!comisionId && abierta,
  })
  const filas = useMemo<EntregaDocente[]>(
    () => query.data?.pages.flatMap((p) => p.data) ?? [],
    [query.data],
  )
  return { ...query, filas }
}

// ─── Una fila ─────────────────────────────────────────────────────────

const FMT_FECHA: Intl.DateTimeFormatOptions = { day: "2-digit", month: "2-digit" }

function fecha(iso: string, opts: Intl.DateTimeFormatOptions): string {
  return new Date(iso).toLocaleString("es-AR", opts)
}

/** "26/11 18:40", en 24 horas como el mockup (es-AR solo daria "26/11, 06:40 p. m."). */
function fechaHora(iso: string): string {
  const hora = new Date(iso).toLocaleTimeString("es-AR", {
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  })
  return `${fecha(iso, FMT_FECHA)} ${hora}`
}

/** "hoy", "ayer" o "hace N días", por dias calendario locales. */
export function haceCuanto(iso: string, ahora: Date = new Date()): string {
  const d = new Date(iso)
  const dia = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime()
  const dias = Math.round((dia(ahora) - dia(d)) / 86_400_000)
  if (dias <= 0) return "hoy"
  if (dias === 1) return "ayer"
  return `hace ${dias} días`
}

function nota(n: number): string {
  return n.toLocaleString("es-AR", { maximumFractionDigits: 2 })
}

function Fila({
  entrega: e,
  tarea,
  seccion,
  alumno,
  onClick,
}: {
  entrega: EntregaDocente
  tarea: TareaPractica | null
  seccion: SeccionKey
  alumno: string
  onClick: () => void
}) {
  const codigo = e.tarea_codigo ?? tarea?.codigo
  const titulo = e.tarea_titulo ?? tarea?.titulo
  const pedidos = textoPedidosReentrega(e.ejercicio_estados)
  const esPendiente = seccion === "pendientes"
  const estado = estadoEntrega(e)

  let detalle: ReactNode = null
  if (seccion === "pendientes") {
    detalle = e.es_reentrega ? (
      <>
        <span
          className="mr-2 inline-block rounded bg-warning-soft px-1.5 py-0.5 text-[11px] font-semibold text-warning"
          data-testid="badge-reentrega"
        >
          Re-entrega{e.nota_final != null ? ` · antes ${nota(e.nota_final)}` : ""}
        </span>
        {pedidos && (
          <span data-testid="pedidos-reentrega">
            Rehízo {pedidos === "todos" ? "todos los ejercicios" : pedidos}
          </span>
        )}
      </>
    ) : e.submitted_at ? (
      <>
        <span className="font-medium text-ink">Entregó {fechaHora(e.submitted_at)}</span>
        {" · "}
        {haceCuanto(e.submitted_at)}
      </>
    ) : (
      "Sin fecha de entrega"
    )
  } else if (seccion === "devueltas") {
    detalle = (
      <>
        <span className="font-medium text-ink">
          Pediste rehacer{" "}
          {pedidos === null || pedidos === "todos" ? "todos los ejercicios" : pedidos}
        </span>
        {e.nota_final != null && ` · nota ${nota(e.nota_final)}`}
      </>
    )
  } else if (seccion === "corregidos") {
    detalle = (
      <>
        {e.nota_final != null ? (
          <span className="font-mono font-semibold text-ink" data-testid="nota-corregida">
            {nota(e.nota_final)} <small className="font-normal text-muted">/10</small>
          </span>
        ) : (
          "Sin nota"
        )}
        {e.graded_at && ` · corregida ${fecha(e.graded_at, FMT_FECHA)}`}
      </>
    )
  } else {
    const total = e.ejercicio_estados.length
    const hechos = e.ejercicio_estados.filter((x) => x.completado).length
    detalle =
      total === 0 ? (
        "Todavía sin ejercicios"
      ) : (
        <span className="inline-flex items-center gap-2" data-testid="avance-proceso">
          <span
            className="inline-block h-1.5 w-16 overflow-hidden rounded-full bg-surface-alt"
            aria-hidden="true"
          >
            <span
              className="block h-full rounded-full bg-neutral"
              style={{ width: `${Math.round((hechos / total) * 100)}%` }}
            />
          </span>
          {hechos} de {total} ejercicios hechos
        </span>
      )
  }

  return (
    <li data-testid="entrega-row" data-estado={e.estado}>
      <button
        type="button"
        data-testid="entrega-drill-btn"
        onClick={onClick}
        className="group grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1 px-4 py-3 text-left transition-colors hover:bg-surface-alt sm:grid-cols-[minmax(150px,1.1fr)_minmax(180px,1.6fr)_minmax(150px,1.2fr)_auto]"
      >
        <span className="flex min-w-0 flex-col items-start gap-1">
          <span
            className="max-w-full truncate text-sm font-semibold text-ink"
            title={e.student_pseudonym}
          >
            {alumno}
          </span>
          <span
            data-testid="estado-entrega"
            className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${estado.clases}`}
          >
            {estado.nombre}
          </span>
        </span>
        <span className="col-span-2 min-w-0 text-sm sm:col-span-1">
          {codigo ? (
            <>
              <span className="font-mono text-[11px] text-muted">{codigo}</span>
              {titulo && <span className="block truncate text-body">{titulo}</span>}
            </>
          ) : (
            <span className="font-mono text-xs text-muted">
              TP: {e.tarea_practica_id.slice(0, 8)}…
            </span>
          )}
        </span>
        <span className="col-span-2 min-w-0 text-[13px] text-muted sm:col-span-1">{detalle}</span>
        <span
          className={`col-start-2 row-start-1 inline-flex items-center gap-1 justify-self-end whitespace-nowrap sm:col-start-auto sm:row-start-auto rounded-md px-2.5 py-1.5 text-[12.5px] font-medium ${
            esPendiente
              ? "bg-accent-brand text-white group-hover:bg-accent-brand-deep"
              : "border border-border bg-surface text-muted group-hover:text-ink"
          }`}
        >
          {esPendiente ? "Corregir" : "Ver"}
          {esPendiente && (
            <ArrowRight
              className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5"
              aria-hidden="true"
            />
          )}
        </span>
      </button>
    </li>
  )
}
