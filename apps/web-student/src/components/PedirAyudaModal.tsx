/**
 * "Errores de la plataforma" (change alumno-pide-ayuda-al-docente, HU-076).
 *
 * Canal alumno -> docente SOLO para reportar errores de la plataforma: las
 * dudas del ejercicio van al tutor. Siempre se manda con categoria
 * `error_plataforma` al endpoint de siempre (`/api/v1/pedidos-ayuda`); el
 * alumno no elige motivo. El reporte le llega a los docentes de la
 * comision con el ejercicio y el episodio adjuntos. NO emite nada al CTR y NO
 * toca el episodio: abrir el modal es una superposicion, el alumno sigue en el
 * ejercicio (no se pausa, no se cierra, no se abandona).
 *
 * Exporta dos piezas:
 *   - `PedirAyudaModal`: el modal controlado.
 *   - `PedirAyudaBoton`: el boton secundario + su modal, para pegar en un header.
 */
import { Modal } from "@platform/ui"
import { LifeBuoy } from "lucide-react"
import { useCallback, useEffect, useState } from "react"
import {
  type PedidoAyuda,
  type PedidoAyudaCategoria,
  type PedidoAyudaCreate,
  PedidoAyudaError,
  type TokenGetter,
  crearPedidoAyuda,
  listarMisPedidosAyuda,
} from "../lib/api"

export type PantallaPedido = "episodio" | "episodio_error" | "lista_ejercicios"

/** Los reportes nuevos van siempre con esta categoria (HU-076). */
const CATEGORIA_REPORTE: PedidoAyudaCategoria = "error_plataforma"

/** Etiquetas de todas las categorias: los pedidos viejos se siguen listando con su motivo. */
const CATEGORIA_LABEL: Record<PedidoAyudaCategoria, string> = {
  no_puedo_avanzar: "No puedo avanzar",
  error_plataforma: "Error de la plataforma",
  duda_consigna: "Duda sobre la consigna",
  otro: "Otro",
}

const MAX_MENSAJE = 1000

export interface PedirAyudaContexto {
  tareaPracticaId: string
  pantalla: PantallaPedido
  ejercicioOrden?: number | undefined
  episodeId?: string | undefined
  entregaId?: string | undefined
  /** Texto de error que el alumno tenia en pantalla (se manda como diagnostico). */
  errorVisible?: string | undefined
  /** Ejercicios de la TP: si se pasan y no hay `ejercicioOrden`, se ofrece elegir uno. */
  ejercicios?: { orden: number; titulo: string }[] | undefined
  getToken?: TokenGetter | undefined
}

interface PedirAyudaModalProps extends PedirAyudaContexto {
  isOpen: boolean
  onClose: () => void
}

/** Frase para el alumno a partir del rechazo del servidor. */
function motivoDelRechazo(e: unknown): string {
  if (e instanceof PedidoAyudaError) {
    if (e.detail) return e.detail
    if (e.status === 403) {
      return "No estás inscripto en la comisión de este trabajo. Hablá con tu docente."
    }
    if (e.status === 429) return "Esperá un momento antes de mandar otro reporte."
    if (e.status === 409) return "Ya tenés reportes sin responder en este trabajo."
  }
  return "No pudimos enviar tu reporte. Probá de nuevo en unos segundos."
}

function cuando(iso: string): string {
  const d = new Date(iso)
  return Number.isNaN(d.getTime())
    ? ""
    : d.toLocaleString("es-AR", { dateStyle: "short", timeStyle: "short" })
}

export function PedirAyudaModal({
  isOpen,
  onClose,
  tareaPracticaId,
  pantalla,
  ejercicioOrden,
  episodeId,
  entregaId,
  errorVisible,
  ejercicios,
  getToken,
}: PedirAyudaModalProps) {
  const [mensaje, setMensaje] = useState("")
  const [ordenElegido, setOrdenElegido] = useState<string>("")
  const [enviando, setEnviando] = useState(false)
  const [enviado, setEnviado] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [mios, setMios] = useState<PedidoAyuda[]>([])

  const cargarMios = useCallback(async () => {
    setMios(await listarMisPedidosAyuda(tareaPracticaId, getToken))
  }, [tareaPracticaId, getToken])

  useEffect(() => {
    if (!isOpen) return
    // Al reabrir arranca limpio: el reporte anterior ya salio.
    setMensaje("")
    setOrdenElegido("")
    setEnviado(false)
    setError(null)
    void cargarMios()
  }, [isOpen, cargarMios])

  const ofreceSelector = ejercicioOrden === undefined && (ejercicios?.length ?? 0) > 0

  async function enviar() {
    const texto = mensaje.trim()
    if (!texto || enviando || enviado) return
    setEnviando(true)
    setError(null)
    const orden = ejercicioOrden ?? (ordenElegido ? Number(ordenElegido) : undefined)
    const payload: PedidoAyudaCreate = {
      tarea_practica_id: tareaPracticaId,
      categoria: CATEGORIA_REPORTE,
      contexto: {
        pantalla,
        ...(errorVisible ? { error_visible: errorVisible.slice(0, 300) } : {}),
        ...(typeof navigator !== "undefined" && navigator.userAgent
          ? { user_agent: navigator.userAgent.slice(0, 300) }
          : {}),
      },
      mensaje: texto,
      ...(orden !== undefined ? { ejercicio_orden: orden } : {}),
      ...(episodeId ? { episode_id: episodeId } : {}),
      ...(entregaId ? { entrega_id: entregaId } : {}),
    }
    try {
      await crearPedidoAyuda(payload, getToken)
      setEnviado(true)
      void cargarMios()
    } catch (e) {
      setError(motivoDelRechazo(e))
    } finally {
      setEnviando(false)
    }
  }

  return (
    <Modal isOpen={isOpen} onClose={onClose} title="Errores de la plataforma" size="sm">
      <div className="space-y-4" data-testid="pedir-ayuda-modal">
        <p className="text-xs text-muted leading-relaxed">
          Este mensaje les llega a los desarrolladores de la plataforma, con el ejercicio y el
          episodio adjuntos. Sirve para avisar de los errores que encuentres, así la plataforma
          sigue mejorando. Las dudas sobre el ejercicio preguntáselas al tutor.
        </p>

        {enviado ? (
          <>
            <output className="block rounded-md border border-success/40 bg-success-soft px-3 py-2 text-sm text-success">
              ¡Gracias! Tu reporte llegó a los desarrolladores de la plataforma.
            </output>
            {/* HU-080: cerrar con un boton visible, no solo con la cruz o Escape. */}
            <button
              type="button"
              onClick={onClose}
              className="w-full rounded px-4 py-2 text-sm font-medium text-white"
              style={{ backgroundColor: "var(--color-accent-brand)" }}
            >
              Cerrar
            </button>
          </>
        ) : (
          <>
            {ofreceSelector && (
              <div>
                <label htmlFor="pedido-ayuda-ejercicio" className="block text-sm text-ink mb-1">
                  ¿En qué ejercicio? (opcional)
                </label>
                <select
                  id="pedido-ayuda-ejercicio"
                  value={ordenElegido}
                  onChange={(e) => setOrdenElegido(e.target.value)}
                  className="w-full rounded border border-border bg-surface px-2 py-1.5 text-sm"
                >
                  <option value="">Ninguno en particular</option>
                  {ejercicios?.map((e) => (
                    <option key={e.orden} value={e.orden}>
                      {e.orden}. {e.titulo}
                    </option>
                  ))}
                </select>
              </div>
            )}

            <div>
              <label htmlFor="pedido-ayuda-mensaje" className="block text-sm text-ink mb-1">
                ¿Qué falló?
              </label>
              <textarea
                id="pedido-ayuda-mensaje"
                value={mensaje}
                maxLength={MAX_MENSAJE}
                rows={4}
                placeholder="Por ejemplo: apreté Probar y no pasó nada."
                onChange={(e) => setMensaje(e.target.value)}
                className="w-full rounded border border-border bg-surface px-2 py-1.5 text-sm"
              />
              <p className="mt-0.5 text-right text-xs font-mono text-muted">
                {mensaje.length}/{MAX_MENSAJE}
              </p>
            </div>

            {error && (
              <p role="alert" className="text-sm text-danger">
                {error}
              </p>
            )}

            <button
              type="button"
              onClick={() => void enviar()}
              disabled={!mensaje.trim() || enviando}
              className="w-full rounded px-4 py-2 text-sm font-medium text-white disabled:opacity-50 disabled:cursor-not-allowed"
              style={{ backgroundColor: "var(--color-accent-brand)" }}
            >
              {enviando ? "Enviando…" : "Enviar"}
            </button>
          </>
        )}

        {mios.length > 0 && (
          <section
            aria-label="Tus reportes en este trabajo"
            className="border-t border-border-soft pt-3"
          >
            <h3 className="text-sm font-medium text-ink mb-2">Tus reportes en este trabajo</h3>
            <ul className="space-y-1.5">
              {mios.map((p) => (
                <li key={p.id} className="flex items-start justify-between gap-2 text-xs text-body">
                  <span>
                    {CATEGORIA_LABEL[p.categoria] ?? p.categoria}
                    {p.ejercicio_orden ? ` · ejercicio ${p.ejercicio_orden}` : ""}
                    <span className="block text-muted">{cuando(p.created_at)}</span>
                  </span>
                  <span
                    className={
                      p.estado === "resuelto"
                        ? "shrink-0 rounded bg-success-soft px-1.5 py-0.5 text-success"
                        : "shrink-0 rounded bg-surface-alt px-1.5 py-0.5 text-muted"
                    }
                  >
                    {p.estado === "resuelto" ? "Resuelto" : "Pendiente"}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </Modal>
  )
}

/** Boton secundario (no compite con el tutor) que abre el modal. */
export function PedirAyudaBoton(props: PedirAyudaContexto & { className?: string }) {
  const [abierto, setAbierto] = useState(false)
  const { className, ...contexto } = props
  return (
    <>
      <button
        type="button"
        onClick={() => setAbierto(true)}
        data-testid="pedir-ayuda-button"
        data-tour="pedir-ayuda"
        className={
          className ??
          "inline-flex items-center gap-1.5 rounded-md border border-border px-2.5 py-1 text-xs font-medium text-body hover:bg-surface-alt"
        }
      >
        <LifeBuoy className="h-3.5 w-3.5" aria-hidden="true" />
        Errores de la plataforma
      </button>
      <PedirAyudaModal isOpen={abierto} onClose={() => setAbierto(false)} {...contexto} />
    </>
  )
}
