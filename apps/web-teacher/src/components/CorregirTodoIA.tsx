/**
 * "Corregir todo con IA" de UNA entrega (change corregir-todo-ia).
 *
 * Criterio de aceptacion visual: el mockup aprobado el 2026-12-01 en
 * `openspec/changes/corregir-todo-ia/mockups/corregir-todo-ia.html`,
 * pantallas 1 y 2.
 *
 * Lo que este componente garantiza:
 *
 * 1. **Nada se paga sin "Confirmar".** El boton pide la vista previa de cada
 *    ejercicio (`confirmado: false`, que no gasta) y arma UNA tarjeta con el
 *    costo sumado. Recien al confirmar se encolan los que se corrigen.
 * 2. **Los ya corregidos no se pagan de nuevo.** Si la vista previa dice
 *    `ya_corregido` y lo vigente no fallo, se muestra "se omite" y no se encola.
 * 3. **Los resultados se ven sin desplegar nada.** La lista de abajo mezcla la
 *    cola con las correcciones que ya tenia la entrega.
 * 4. **La IA no pone la nota.** Esta tarjeta muestra estados; la nota sugerida
 *    sigue en `ResumenCorreccionIA` y la decide el docente.
 */
import { Modal } from "@platform/ui"
import { AlertTriangle, CheckCircle2, Sparkles } from "lucide-react"
import { useState } from "react"
import {
  type ColaCorreccionIA,
  type TrabajoIA,
  mensajeDeError,
  sinTerminar,
  statusDeError,
} from "../hooks/useColaCorreccionIA"
import { type CorreccionIA, pedirCorreccionIA } from "../lib/api"

interface Props {
  entregaId: string
  ordenes: readonly number[]
  tituloDe: (orden: number) => string | null
  correcciones: readonly CorreccionIA[]
  cola: ColaCorreccionIA
  getToken: () => Promise<string | null>
}

/** Lo que dijo la vista previa de un ejercicio. */
export type FilaPrevia =
  | { orden: number; tipo: "corrige"; simulada: boolean }
  | { orden: number; tipo: "omite" }
  | { orden: number; tipo: "no_se_puede"; motivo: string }

interface Previa {
  filas: FilaPrevia[]
  /** Minimo informado por las vistas previas; `null` si ninguna respondio. */
  cuota: number | null
}

/** Cuantos se corrigen de verdad: los que se corrigen, hasta lo que da la cuota. */
export function aCorregir(previa: Previa): number[] {
  const ordenes = previa.filas.filter((f) => f.tipo === "corrige").map((f) => f.orden)
  return previa.cuota === null ? [] : ordenes.slice(0, Math.max(0, previa.cuota))
}

function masNueva(cs: readonly CorreccionIA[], orden: number): CorreccionIA | null {
  let mejor: CorreccionIA | null = null
  for (const c of cs) {
    if (c.orden !== orden) continue
    if (
      !mejor ||
      c.created_at > mejor.created_at ||
      (c.created_at === mejor.created_at && c.id > mejor.id)
    ) {
      mejor = c
    }
  }
  return mejor
}

function nota10(c: CorreccionIA | null): string | null {
  if (!c || c.nota_100 === null) return null
  return (c.nota_100 / 10).toLocaleString("es-AR", { maximumFractionDigits: 1 })
}

type Tono = "ok" | "run" | "cola" | "err" | "warn" | "omit"

const TONOS: Record<Tono, string> = {
  ok: "bg-success-soft text-success",
  run: "bg-accent-brand-soft text-accent-brand-deep",
  cola: "border border-border-soft bg-surface-alt text-neutral",
  err: "bg-danger-soft text-danger",
  warn: "bg-warning-soft text-warning",
  omit: "bg-surface-alt text-muted",
}

function Chip({ tono, children, testid }: { tono: Tono; children: string; testid?: string }) {
  return (
    <span
      data-testid={testid}
      className={`inline-flex shrink-0 items-center whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-medium ${TONOS[tono]}`}
    >
      {children}
    </span>
  )
}

/** El estado visible de un ejercicio: primero la cola, si no lo que ya tenia. */
export function estadoVisible(
  trabajo: TrabajoIA | undefined,
  vigente: CorreccionIA | null,
): { tono: Tono; texto: string; motivo: string | null } {
  if (trabajo) {
    switch (trabajo.estado) {
      case "esperando":
      case "enviando":
      case "pending":
        return { tono: "cola", texto: "En cola", motivo: null }
      case "running":
        return { tono: "run", texto: "Corrigiendo", motivo: null }
      case "done": {
        const n = nota10(trabajo.correccion)
        return { tono: "ok", texto: n ? `Listo · ${n}/10` : "Listo", motivo: null }
      }
      case "error":
        return {
          tono: "err",
          texto: "Falló",
          motivo: trabajo.correccion?.error_detail ?? trabajo.motivo,
        }
      case "rechazado":
        return { tono: "err", texto: "No se puede", motivo: trabajo.motivo }
      case "sin_cuota":
        return { tono: "warn", texto: "Sin cuota", motivo: null }
    }
  }
  if (vigente) {
    if (vigente.estado === "done") {
      const n = nota10(vigente)
      return { tono: "ok", texto: n ? `Listo · ${n}/10` : "Listo", motivo: null }
    }
    if (vigente.estado === "error") {
      return { tono: "err", texto: "Falló", motivo: vigente.error_detail }
    }
    if (vigente.estado === "running") return { tono: "run", texto: "Corrigiendo", motivo: null }
    return { tono: "cola", texto: "En cola", motivo: null }
  }
  return { tono: "omit", texto: "Sin corregir", motivo: null }
}

export function CorregirTodoIA({
  entregaId,
  ordenes,
  tituloDe,
  correcciones,
  cola,
  getToken,
}: Props) {
  const [previa, setPrevia] = useState<Previa | null>(null)
  const [calculando, setCalculando] = useState(false)
  const [errorPrevia, setErrorPrevia] = useState<string | null>(null)
  // Lo que la ultima vista previa dijo que no se puede corregir, con el motivo.
  // Sin esto, al confirmar ese ejercicio volvia a decir "Sin corregir" y el
  // docente perdia el por que.
  const [rechazos, setRechazos] = useState<Record<number, string>>({})

  const mios = cola.trabajos.filter((t) => t.entregaId === entregaId)
  const enCurso = mios.filter(sinTerminar)
  const listos = mios.filter((t) => !sinTerminar(t)).length
  const hayAlgo = mios.length > 0 || correcciones.length > 0 || Object.keys(rechazos).length > 0
  // HU-075: con todos los ejercicios ya corregidos por la IA, el botón
  // principal no invita a gastar cuota otra vez. Volver a corregir queda como
  // acción secundaria (la vista previa igual omite lo que no cambió).
  const todoCorregido =
    ordenes.length > 0 &&
    enCurso.length === 0 &&
    ordenes.every((o) => masNueva(correcciones, o)?.estado === "done")

  async function abrirPrevia() {
    setCalculando(true)
    setErrorPrevia(null)
    try {
      // Las vistas previas no gastan: se piden todas juntas.
      const respuestas = await Promise.all(
        ordenes.map(async (orden) => {
          try {
            return { orden, r: await pedirCorreccionIA(entregaId, orden, false, getToken) }
          } catch (e) {
            return { orden, e }
          }
        }),
      )
      // Un 503 es la correccion apagada o la cuota sin poder leerse: no hay
      // nada que confirmar, y se dice por que.
      const caida = respuestas.find((x) => "e" in x && statusDeError(x.e) === 503)
      if (caida && "e" in caida) {
        setErrorPrevia(mensajeDeError(caida.e, "La corrección con IA no está disponible ahora."))
        return
      }
      const filas: FilaPrevia[] = []
      let cuota: number | null = null
      for (const x of respuestas) {
        if ("e" in x) {
          filas.push({
            orden: x.orden,
            tipo: "no_se_puede",
            motivo: mensajeDeError(x.e, "No se pudo consultar este ejercicio."),
          })
          continue
        }
        if ("estado" in x.r) continue // con confirmado:false no deberia pasar
        cuota = cuota === null ? x.r.cuota_restante : Math.min(cuota, x.r.cuota_restante)
        const vigente = masNueva(correcciones, x.orden)
        // Ya corregido con este codigo y esta rubrica: confirmar devolveria la
        // existente sin pagar, asi que no tiene sentido mandarlo. Salvo que lo
        // vigente haya fallado: ahi confirmar es el reintento.
        if (x.r.ya_corregido && vigente?.estado !== "error") {
          filas.push({ orden: x.orden, tipo: "omite" })
        } else {
          filas.push({ orden: x.orden, tipo: "corrige", simulada: x.r.rubrica_simulada })
        }
      }
      setPrevia({ filas, cuota })
      setRechazos(
        Object.fromEntries(
          filas.flatMap((f) => (f.tipo === "no_se_puede" ? [[f.orden, f.motivo]] : [])),
        ),
      )
    } finally {
      setCalculando(false)
    }
  }

  function confirmar() {
    if (!previa) return
    const ordenesACorregir = aCorregir(previa)
    if (ordenesACorregir.length === 0) return
    cola.reiniciarCuota()
    cola.encolar(entregaId, ordenesACorregir)
    setPrevia(null)
  }

  const nCorrige = previa ? previa.filas.filter((f) => f.tipo === "corrige").length : 0
  const k = previa ? aCorregir(previa).length : 0
  const simuladas = previa
    ? previa.filas.filter((f) => f.tipo === "corrige" && f.simulada).map((f) => f.orden)
    : []

  return (
    <section
      className="overflow-hidden rounded-xl border border-border bg-surface shadow-[0_1px_2px_0_rgba(0,0,0,0.04)]"
      data-testid="corregir-todo-ia"
    >
      <div className="flex flex-wrap items-start justify-between gap-3 p-4">
        <div className="min-w-0">
          <h3 className="flex items-center gap-2 text-[15px] font-semibold text-ink">
            <Sparkles className="h-4 w-4 text-accent-brand" aria-hidden="true" />
            Corrección con IA
          </h3>
          {!hayAlgo && (
            <p className="mt-0.5 text-[13px] text-muted">
              Todavía no corregiste esta entrega con IA. La nota la ponés vos.
            </p>
          )}
        </div>
        {enCurso.length > 0 ? (
          <span
            className="inline-flex items-center gap-1.5 rounded-md bg-accent-brand-soft px-3 py-1.5 text-[13px] font-medium text-accent-brand-deep"
            data-testid="corregir-todo-progreso"
          >
            Corrigiendo… {listos} de {mios.length}
          </span>
        ) : todoCorregido ? (
          <span className="flex flex-col items-end gap-1">
            <button
              type="button"
              disabled
              data-testid="corregir-todo-btn"
              className="inline-flex items-center gap-1.5 rounded-md bg-success-soft px-3 py-1.5 text-[13px] font-medium text-success disabled:cursor-default"
            >
              <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
              Ya corregido con IA
            </button>
            <button
              type="button"
              onClick={() => void abrirPrevia()}
              disabled={calculando}
              data-testid="corregir-todo-de-nuevo-btn"
              className="text-xs text-muted hover:text-ink hover:underline disabled:opacity-60"
            >
              {calculando ? "Calculando…" : "Volver a corregir"}
            </button>
          </span>
        ) : (
          <button
            type="button"
            onClick={() => void abrirPrevia()}
            disabled={calculando || ordenes.length === 0}
            data-testid="corregir-todo-btn"
            className="press-shrink inline-flex items-center gap-1.5 rounded-md bg-accent-brand px-3 py-1.5 text-[13px] font-medium text-white hover:bg-accent-brand-deep disabled:opacity-60"
          >
            <Sparkles className="h-4 w-4" aria-hidden="true" />
            {calculando ? "Calculando…" : "Corregir todo con IA"}
          </button>
        )}
      </div>

      {mios.length > 0 && (
        <div
          aria-hidden="true"
          className="mx-4 mb-3 h-1.5 overflow-hidden rounded-full bg-surface-alt"
        >
          <div
            className="h-full rounded-full bg-accent-brand transition-[width] duration-300"
            style={{ width: `${Math.round((listos / mios.length) * 100)}%` }}
          />
        </div>
      )}

      {errorPrevia && (
        <p className="mx-4 mb-3 text-[13px] text-danger" data-testid="corregir-todo-error">
          {errorPrevia}
        </p>
      )}

      {hayAlgo && (
        <ul className="border-t border-border-soft" data-testid="corregir-todo-estados">
          {ordenes.map((orden) => {
            const t = mios.find((x) => x.orden === orden)
            const vigente = masNueva(correcciones, orden)
            const rechazo = !t && !vigente ? rechazos[orden] : undefined
            const e = rechazo
              ? { tono: "err" as const, texto: "No se puede", motivo: rechazo }
              : estadoVisible(t, vigente)
            const titulo = tituloDe(orden)
            return (
              <li
                key={orden}
                data-testid={`ia-estado-${orden}`}
                className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-0.5 border-b border-border-soft px-4 py-2 last:border-b-0"
              >
                <span className="truncate text-[13.5px] text-ink">
                  <span className="mr-1.5 font-mono text-[11px] text-muted">Ej {orden}</span>
                  {titulo ?? ""}
                </span>
                <Chip tono={e.tono}>{e.texto}</Chip>
                {e.motivo && <span className="col-span-2 text-xs text-muted">{e.motivo}</span>}
              </li>
            )
          })}
        </ul>
      )}

      {(cola.cuotaAgotada || cola.sinContacto) && (
        <p className="border-t border-border-soft bg-surface-alt px-4 py-2.5 text-[13px] text-muted">
          {cola.cuotaAgotada
            ? "Se terminó tu cuota de correcciones de hoy. Lo que ya estaba corrigiéndose sigue."
            : "No se pudo consultar el estado. Lo de arriba puede estar desactualizado."}
        </p>
      )}

      {previa && (
        <Modal isOpen={true} onClose={() => setPrevia(null)} title="Corregir todo con IA" size="sm">
          <div data-testid="corregir-todo-previa" className="space-y-3 text-sm">
            <p className="text-body">Cada ejercicio se corrige contra su propia rúbrica.</p>
            <ul className="rounded-md border border-border-soft">
              {previa.filas.map((f) => {
                const titulo = tituloDe(f.orden)
                const fueraDeCuota = f.tipo === "corrige" && !aCorregir(previa).includes(f.orden)
                return (
                  <li
                    key={f.orden}
                    data-testid={`previa-ej-${f.orden}`}
                    data-tipo={fueraDeCuota ? "sin_cuota" : f.tipo}
                    className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-0.5 border-b border-border-soft px-3 py-2 last:border-b-0"
                  >
                    <span className="truncate text-ink">
                      <span className="mr-1.5 font-mono text-[11px] text-muted">Ej {f.orden}</span>
                      {titulo ?? ""}
                    </span>
                    {f.tipo === "omite" ? (
                      <Chip tono="omit">Ya corregido · se omite</Chip>
                    ) : f.tipo === "no_se_puede" ? (
                      <Chip tono="err">No se puede</Chip>
                    ) : fueraDeCuota ? (
                      <Chip tono="cola">No alcanza la cuota</Chip>
                    ) : (
                      <Chip tono="run">Se corrige</Chip>
                    )}
                    {f.tipo === "no_se_puede" && (
                      <span className="col-span-2 text-xs text-muted">{f.motivo}</span>
                    )}
                  </li>
                )
              })}
            </ul>
            <dl className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-1 rounded-md bg-surface-alt px-3 py-2.5 text-[13px]">
              <dt>Correcciones que se gastan</dt>
              <dd
                className="text-right font-semibold tabular-nums text-ink"
                data-testid="previa-gasto"
              >
                {k === nCorrige ? k : `${k} de ${nCorrige}`}
              </dd>
              <dt>Te quedan hoy</dt>
              <dd
                className="text-right font-semibold tabular-nums text-ink"
                data-testid="previa-cuota"
              >
                {previa.cuota ?? "sin dato"}
              </dd>
            </dl>
            {k < nCorrige && (
              <p className="flex items-start gap-2 rounded-md bg-warning-soft px-3 py-2.5 text-[13px] text-body">
                <AlertTriangle
                  className="mt-0.5 h-4 w-4 shrink-0 text-warning"
                  aria-hidden="true"
                />
                Tu cuota alcanza para {k} de los {nCorrige} ejercicios. Los demás quedan sin
                corregir; la cuota se libera a medida que pasan las 24 horas.
              </p>
            )}
            {simuladas.length > 0 && (
              <p className="text-[13px] text-warning" data-testid="previa-simulada">
                La rúbrica de {simuladas.map((o) => `Ej ${o}`).join(", ")} es SIMULADA: no existe en
                Active-IA. Ese resultado no va a servir.
              </p>
            )}
            <div className="flex flex-wrap justify-end gap-2 pt-1">
              <button
                type="button"
                onClick={() => setPrevia(null)}
                className="press-shrink rounded-md border border-border bg-surface px-4 py-2 text-sm font-medium text-ink hover:bg-surface-alt"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={confirmar}
                disabled={k === 0}
                data-testid="corregir-todo-confirmar"
                className="press-shrink rounded-md bg-accent-brand px-4 py-2 text-sm font-medium text-white hover:bg-accent-brand-deep disabled:opacity-60"
              >
                {nCorrige === 0
                  ? "No hay nada para corregir"
                  : k === 0
                    ? "Sin cuota hoy"
                    : k < nCorrige
                      ? `Corregir los primeros ${k}`
                      : `Corregir ${k} ${k === 1 ? "ejercicio" : "ejercicios"}`}
              </button>
            </div>
          </div>
        </Modal>
      )}
    </section>
  )
}
