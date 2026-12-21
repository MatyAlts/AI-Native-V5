/**
 * «Ver lo que hiciste»: un episodio cerrado propio, en solo lectura (change
 * `alumno-ve-entrega-solo-lectura`, P5 de la revisión de la comisión Test del
 * Pre; mockup aprobado el 07/12/2026).
 *
 * SOLO LEE. Hace `GET /api/v1/episodes/{id}` (el tutor-service lo devuelve al
 * dueño aunque esté cerrado, sin emitir eventos) y la consigna del ejercicio.
 * No importa `EpisodeView` ni sus hooks a propósito: ahí viven el
 * `beforeunload` que emite `episodio_abandonado`, los latidos de lectura y el
 * editor, y cualquiera de esos escribiría en el CTR. Acá no hay nada que apagar.
 *
 * Sin notas personales, clasificación N1–N4 ni veredicto: no son del alumno.
 */
import { MarkdownRenderer } from "@platform/ui"
import { useQuery } from "@tanstack/react-query"
import { useEffect } from "react"
import {
  EpisodeStateError,
  type TokenGetter,
  getEpisodeState,
  getTareaById,
  listEjerciciosTp,
} from "../lib/api"
import { limpiarEtiquetasTutor } from "../lib/etiquetasTutor"

export interface EpisodioLecturaProps {
  episodeId: string
  /** Todos los intentos del ejercicio, del primero al último (incluye `episodeId`). */
  intentos: string[]
  getToken?: TokenGetter
  onElegirIntento: (episodeId: string) => void
  onVolver: () => void
  /** El episodio sigue abierto: se lo manda al episodio en curso. */
  onEpisodioAbierto: (episodeId: string) => void
}

function fechaHora(iso: string | null): string | null {
  if (!iso) return null
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return null
  const fecha = d.toLocaleDateString("es-AR", { day: "2-digit", month: "2-digit", year: "numeric" })
  const hora = d.toLocaleTimeString("es-AR", { hour: "2-digit", minute: "2-digit" })
  return `${fecha} a las ${hora}`
}

export function EpisodioLectura({
  episodeId,
  intentos,
  getToken,
  onElegirIntento,
  onVolver,
  onEpisodioAbierto,
}: EpisodioLecturaProps) {
  const episodio = useQuery({
    queryKey: ["episodio-lectura", episodeId],
    queryFn: () => getEpisodeState(episodeId, getToken),
    retry: false,
  })
  const datos = episodio.data
  const consigna = useQuery({
    queryKey: ["episodio-lectura-consigna", datos?.tarea_practica_id, datos?.ejercicio_id],
    enabled: !!datos && datos.estado === "closed",
    retry: false,
    queryFn: async () => {
      if (!datos) return null
      if (datos.ejercicio_id) {
        const lista = await listEjerciciosTp(datos.tarea_practica_id, getToken)
        const tp = lista.find((e) => e.ejercicio_id === datos.ejercicio_id)
        return tp ? { titulo: tp.ejercicio.titulo, enunciado: tp.ejercicio.enunciado_md } : null
      }
      const tarea = await getTareaById(datos.tarea_practica_id, getToken)
      return tarea ? { titulo: tarea.titulo, enunciado: tarea.enunciado } : null
    },
  })

  const abierto = !!datos && datos.estado !== "closed"
  useEffect(() => {
    if (abierto) onEpisodioAbierto(episodeId)
  }, [abierto, episodeId, onEpisodioAbierto])

  if (episodio.isPending) {
    return (
      <p className="p-6 text-sm text-muted animate-pulse" data-testid="lectura-cargando">
        Cargando...
      </p>
    )
  }

  if (episodio.isError || !datos) {
    const status = episodio.error instanceof EpisodeStateError ? episodio.error.status : 0
    return (
      <div className="px-4 py-12 text-center" data-testid="lectura-no-encontrado">
        <h2 className="mb-1.5 text-lg font-semibold text-ink">
          {status === 403 || status === 404
            ? "No encontramos ese ejercicio"
            : "No pudimos cargar el ejercicio"}
        </h2>
        <p className="mb-4 text-sm text-muted">
          {status === 403 || status === 404
            ? "Puede que el link esté mal o que no sea tuyo."
            : "Probá de nuevo en un rato."}
        </p>
        <button
          type="button"
          onClick={onVolver}
          className="rounded border border-border bg-surface px-3 py-1.5 text-xs font-medium text-body hover:bg-surface-alt"
        >
          Volver
        </button>
      </div>
    )
  }

  if (abierto) return null

  const titulo = consigna.data?.titulo ?? "Ejercicio"
  const cerrado = fechaHora(datos.closed_at)
  const pestanas = intentos.length > 1 ? intentos : []

  // El layout raíz (`__root.tsx`) es `h-dvh overflow-hidden`: la página trae
  // su propio scroll, como ExerciseListView. Sin esto, con una consigna larga
  // «Tu código» quedaba debajo del borde de la pantalla y no había cómo bajar.
  return (
    <div className="flex-1 min-h-0 overflow-y-auto" data-testid="lectura-scroll">
      <div
        className="m-4 overflow-hidden rounded-lg border border-border bg-canvas"
        data-testid="episodio-lectura"
      >
        <div className="flex flex-wrap items-center gap-3 border-b border-border px-4 py-3">
          <button type="button" onClick={onVolver} className="text-xs text-muted hover:text-ink">
            ← Volver al TP
          </button>
          <h1 className="text-[15px] font-semibold text-ink">{titulo}</h1>
          <span className="rounded-full bg-surface-alt px-2 py-0.5 text-[11px] font-semibold text-muted">
            Solo lectura
          </span>
          {pestanas.length > 0 && (
            <div className="ml-auto flex gap-1" role="tablist" aria-label="Intentos">
              {pestanas.map((id, i) => (
                <button
                  key={id}
                  type="button"
                  role="tab"
                  aria-selected={id === episodeId}
                  data-testid={`lectura-intento-${i + 1}`}
                  onClick={() => onElegirIntento(id)}
                  className={
                    id === episodeId
                      ? "rounded-md border border-accent-brand bg-accent-brand-soft px-2.5 py-1 text-xs font-medium text-accent-brand-deep"
                      : "rounded-md border border-transparent px-2.5 py-1 text-xs text-body hover:bg-surface-alt"
                  }
                >
                  Intento {i + 1}
                </button>
              ))}
            </div>
          )}
        </div>

        {/* `min-w-0` + `grid-cols-1` (minmax(0, 1fr)): sin eso, un diagrama o un
          código ancho estira la columna izquierda y se pinta encima de la
          conversación. Lo ancho se scrollea dentro de su propia caja. */}
        <div className="grid md:grid-cols-2">
          <div className="grid min-w-0 grid-cols-1 content-start gap-3.5 p-4">
            <section>
              <p className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted">
                Consigna
              </p>
              {consigna.data ? (
                <div className="text-sm text-body" data-testid="lectura-consigna">
                  <MarkdownRenderer content={consigna.data.enunciado} />
                </div>
              ) : (
                <p className="text-sm text-muted">
                  {consigna.isPending ? "Cargando..." : "No pudimos cargar la consigna."}
                </p>
              )}
            </section>
            <section>
              <p className="mb-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted">
                Tu código
              </p>
              {datos.last_code_snapshot ? (
                <pre
                  className="overflow-x-auto rounded-md bg-ink p-3 font-mono text-[12.5px] leading-[19px] text-canvas"
                  data-testid="lectura-codigo"
                >
                  {datos.last_code_snapshot}
                </pre>
              ) : (
                <p className="text-sm text-muted">No escribiste código en este intento.</p>
              )}
            </section>
          </div>
          <div
            className="grid min-w-0 grid-cols-1 content-start gap-3.5 border-t border-border p-4 md:border-l md:border-t-0"
            data-testid="lectura-conversacion"
          >
            <p className="text-[11px] font-semibold uppercase tracking-wider text-muted">
              Tu conversación con el tutor
            </p>
            {datos.messages.length === 0 && (
              <p className="text-sm text-muted">No hablaste con el tutor en este intento.</p>
            )}
            {datos.messages.map((m, i) => (
              <div
                // biome-ignore lint/suspicious/noArrayIndexKey: la conversacion es fija, no se reordena
                key={i}
                data-testid={`lectura-mensaje-${m.role}`}
                className={
                  m.role === "user"
                    ? "max-w-[92%] justify-self-end rounded-md bg-accent-brand-soft px-3 py-2 text-sm text-ink"
                    : "max-w-[92%] rounded-md bg-surface-alt px-3 py-2 text-sm text-body"
                }
              >
                <div className="mb-0.5 text-[11px] text-muted">
                  {m.role === "user" ? "Vos" : "Tutor"}
                </div>
                {m.role === "user" ? (
                  <p className="whitespace-pre-wrap">{m.content}</p>
                ) : (
                  <MarkdownRenderer content={limpiarEtiquetasTutor(m.content)} />
                )}
              </div>
            ))}
          </div>
        </div>
        <p className="border-t border-border bg-surface-alt px-4 py-2.5 text-xs text-muted">
          {cerrado ? `Cerrado el ${cerrado}. ` : ""}Esto es un registro: no se puede modificar.
        </p>
      </div>
    </div>
  )
}
