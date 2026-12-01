/**
 * Cola de correcciones con IA disparadas en grupo (change corregir-todo-ia).
 *
 * Cada trabajo es UN ejercicio de UNA entrega, y sale como el pedido de
 * siempre: `POST /entregas/{id}/correccion-ia` con `confirmado: true`. La cola
 * no decide gastar: lo decide el docente antes, en la vista previa consolidada
 * o en el interruptor del lote. Esta cola solo ordena la salida.
 *
 * Tres reglas, y ninguna es cosmetica:
 *
 * 1. **Como maximo 3 en vuelo** (D3). El servidor corrige 3 a la vez por
 *    proceso y cierra con error lo que espera mas de 360 s por un cupo. Si
 *    salieran 5 juntos, el quinto puede esperar dos correcciones completas y
 *    morir esperando.
 * 2. **Un 429 frena todo.** Es la cuota del dia agotada: lo que esperaba no
 *    sale, y lo que ya estaba en vuelo sigue.
 * 3. **Un seguimiento por entrega** (D4). Mientras haya trabajos `pending` o
 *    `running` se consulta `GET /correccion-ia` de esa entrega cada 3 s, con
 *    espera creciente al fallar, igual que el panel de un ejercicio. El que
 *    llama se entera por `onCorreccion` y asi el resumen se actualiza sin
 *    desplegar ningun ejercicio.
 */
import { useCallback, useEffect, useRef, useState } from "react"
import { type CorreccionIA, listarCorreccionesIA, pedirCorreccionIA } from "../lib/api"

export type EstadoTrabajoIA =
  /** Encolado, todavia no salio. */
  | "esperando"
  /** El POST esta en camino. */
  | "enviando"
  | "pending"
  | "running"
  | "done"
  | "error"
  /** El servidor no lo acepto (422: sin codigo, sin rubrica...). No se pago. */
  | "rechazado"
  /** No salio porque se termino la cuota del dia. */
  | "sin_cuota"

export interface TrabajoIA {
  entregaId: string
  orden: number
  estado: EstadoTrabajoIA
  correccion: CorreccionIA | null
  /** Por que no se corrigio, con el texto del servidor cuando lo hay. */
  motivo: string | null
}

export const MAX_EN_VUELO = 3
const POLL_MS = 3000

const EN_VUELO: ReadonlySet<EstadoTrabajoIA> = new Set(["enviando", "pending", "running"])
const SIN_TERMINAR: ReadonlySet<EstadoTrabajoIA> = new Set([
  "esperando",
  "enviando",
  "pending",
  "running",
])

export function sinTerminar(t: TrabajoIA): boolean {
  return SIN_TERMINAR.has(t.estado)
}

const clave = (entregaId: string, orden: number) => `${entregaId}:${orden}`

/** El status HTTP de un error de `throwIfNotOk`, si lo trae. */
export function statusDeError(e: unknown): number | undefined {
  const s = e && typeof e === "object" ? (e as { status?: unknown }).status : undefined
  return typeof s === "number" ? s : undefined
}

/** El texto que mando el servidor, sin el "422:" de adelante. */
export function mensajeDeError(e: unknown, porDefecto: string): string {
  if (e instanceof Error && /^\d{3}: /.test(e.message)) {
    const m = e.message.slice(5).trim()
    if (m && !m.startsWith("[") && !m.startsWith("{")) return m
  }
  return porDefecto
}

export const MENSAJE_SIN_CUOTA = "Se terminó tu cuota de correcciones de hoy."

export interface ColaCorreccionIA {
  trabajos: TrabajoIA[]
  /**
   * Encola los ejercicios de una entrega. Un ejercicio que ya esta en la cola
   * sin terminar no se duplica; uno terminado con error vuelve a encolarse.
   */
  encolar: (entregaId: string, ordenes: readonly number[]) => void
  /** Saca de la cola lo que todavia no salio, salvo de estas entregas. */
  descartarEsperando: (mantener: readonly string[]) => void
  /** `true` despues de un 429. Mientras siga asi no sale nada. */
  cuotaAgotada: boolean
  /** Vuelve a permitir salidas despues de un 429 (otro intento del docente). */
  reiniciarCuota: () => void
  /** Tres consultas seguidas fallaron: lo que se ve puede estar viejo. */
  sinContacto: boolean
}

interface Opciones {
  onCorreccion?: (c: CorreccionIA) => void
  /** Solo para tests. */
  pollMs?: number
}

export function useColaCorreccionIA(
  getToken: () => Promise<string | null>,
  opciones: Opciones = {},
): ColaCorreccionIA {
  const [trabajos, setTrabajos] = useState<TrabajoIA[]>([])
  const [cuotaAgotada, setCuotaAgotada] = useState(false)
  const [fallos, setFallos] = useState(0)
  // Lo que ya se mando a enviar. El effect que despacha puede correr dos veces
  // con el mismo estado (StrictMode, o dos renders antes de que el
  // `setTrabajos` aplique), y cada envio de mas es una correccion pagada.
  const enviadosRef = useRef(new Set<string>())
  const montadoRef = useRef(true)
  // Por ref y no en las deps: el padre la define inline (ver el gotcha de
  // `useEffect` del repo, el loop infinito con 429).
  const onCorreccionRef = useRef(opciones.onCorreccion)
  onCorreccionRef.current = opciones.onCorreccion
  const pollMs = opciones.pollMs ?? POLL_MS

  useEffect(() => {
    montadoRef.current = true
    return () => {
      montadoRef.current = false
    }
  }, [])

  const actualizar = useCallback((entregaId: string, orden: number, cambio: Partial<TrabajoIA>) => {
    if (!montadoRef.current) return
    setTrabajos((prev) =>
      prev.map((t) => (t.entregaId === entregaId && t.orden === orden ? { ...t, ...cambio } : t)),
    )
  }, [])

  const enviar = useCallback(
    async (t: TrabajoIA) => {
      try {
        const r = await pedirCorreccionIA(t.entregaId, t.orden, true, getToken)
        if (!("estado" in r)) {
          // Con `confirmado: true` el servidor devuelve la correccion. Si
          // vuelve una vista previa, algo no cierra: no se finge que salio.
          actualizar(t.entregaId, t.orden, {
            estado: "error",
            motivo: "El servidor no confirmó la corrección.",
          })
          return
        }
        actualizar(t.entregaId, t.orden, { estado: r.estado, correccion: r, motivo: null })
        onCorreccionRef.current?.(r)
      } catch (e) {
        const status = statusDeError(e)
        if (status === 429) {
          if (!montadoRef.current) return
          setCuotaAgotada(true)
          // Lo que esperaba tampoco va a salir: se dice, en vez de dejarlo
          // "en cola" para siempre.
          setTrabajos((prev) =>
            prev.map((x) =>
              (x.entregaId === t.entregaId && x.orden === t.orden) || x.estado === "esperando"
                ? { ...x, estado: "sin_cuota", motivo: MENSAJE_SIN_CUOTA }
                : x,
            ),
          )
          return
        }
        actualizar(t.entregaId, t.orden, {
          estado: status === 422 ? "rechazado" : "error",
          motivo: mensajeDeError(e, "No se pudo pedir la corrección."),
        })
      }
    },
    [actualizar, getToken],
  )

  // Despacho: completa hasta MAX_EN_VUELO con lo que espera, en orden.
  useEffect(() => {
    if (cuotaAgotada) return
    const enVuelo = trabajos.filter((t) => EN_VUELO.has(t.estado)).length
    const libres = MAX_EN_VUELO - enVuelo
    if (libres <= 0) return
    const aEnviar = trabajos
      .filter(
        (t) => t.estado === "esperando" && !enviadosRef.current.has(clave(t.entregaId, t.orden)),
      )
      .slice(0, libres)
    if (aEnviar.length === 0) return
    const claves = new Set(aEnviar.map((t) => clave(t.entregaId, t.orden)))
    for (const k of claves) enviadosRef.current.add(k)
    setTrabajos((prev) =>
      prev.map((t) =>
        t.estado === "esperando" && claves.has(clave(t.entregaId, t.orden))
          ? { ...t, estado: "enviando" }
          : t,
      ),
    )
    for (const t of aEnviar) void enviar(t)
  }, [trabajos, cuotaAgotada, enviar])

  // Seguimiento: una consulta por entrega con algo pending/running.
  useEffect(() => {
    const entregas = [
      ...new Set(
        trabajos
          .filter((t) => (t.estado === "pending" || t.estado === "running") && t.correccion)
          .map((t) => t.entregaId),
      ),
    ]
    if (entregas.length === 0) return
    // Misma espera creciente que el panel: 3 s, 6 s, 9 s y de ahi 12 s.
    const espera = pollMs * (1 + Math.min(fallos, 3))
    const timer = window.setTimeout(async () => {
      try {
        const frescas = (
          await Promise.all(entregas.map((e) => listarCorreccionesIA(e, getToken)))
        ).flat()
        if (!montadoRef.current) return
        setFallos(0)
        const porId = new Map(frescas.map((c) => [c.id, c]))
        setTrabajos((prev) =>
          prev.map((t) => {
            const f = t.correccion ? porId.get(t.correccion.id) : undefined
            return f ? { ...t, estado: f.estado, correccion: f } : t
          }),
        )
        for (const t of trabajos) {
          const f = t.correccion ? porId.get(t.correccion.id) : undefined
          if (f) onCorreccionRef.current?.(f)
        }
      } catch {
        // No se sigue en silencio: se cuenta, y `fallos` en las deps es lo
        // unico que reagenda la consulta cuando falla (el mismo mecanismo que
        // documenta CorreccionIAPanel).
        if (montadoRef.current) setFallos((n) => n + 1)
      }
    }, espera)
    return () => window.clearTimeout(timer)
  }, [trabajos, fallos, getToken, pollMs])

  const encolar = useCallback((entregaId: string, ordenes: readonly number[]) => {
    setTrabajos((prev) => {
      const siguen = prev.filter(
        (t) => !(t.entregaId === entregaId && ordenes.includes(t.orden) && !sinTerminar(t)),
      )
      const nuevos: TrabajoIA[] = []
      for (const orden of ordenes) {
        const k = clave(entregaId, orden)
        if (siguen.some((t) => t.entregaId === entregaId && t.orden === orden)) continue
        // Un reintento tiene que poder salir de nuevo.
        enviadosRef.current.delete(k)
        nuevos.push({ entregaId, orden, estado: "esperando", correccion: null, motivo: null })
      }
      return nuevos.length === 0 && siguen.length === prev.length ? prev : [...siguen, ...nuevos]
    })
  }, [])

  const descartarEsperando = useCallback((mantener: readonly string[]) => {
    setTrabajos((prev) => {
      const quedan = prev.filter((t) => t.estado !== "esperando" || mantener.includes(t.entregaId))
      return quedan.length === prev.length ? prev : quedan
    })
  }, [])

  const reiniciarCuota = useCallback(() => setCuotaAgotada(false), [])

  return {
    trabajos,
    encolar,
    descartarEsperando,
    cuotaAgotada,
    reiniciarCuota,
    sinContacto: fallos >= 3,
  }
}
