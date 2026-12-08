/**
 * Footer de auditabilidad fijo (compartido por web-student y web-teacher).
 *
 * Status bar de IDE: muestra version del prompt, hash del classifier y
 * estado de la cadena CTR. Renderiza igual en TODOS los estados del flujo
 * (welcome, opening, episode activo, post-cierre). Cumple PRODUCT.md
 * Design Principle 2 ("Auditabilidad visible, no oculta") y la
 * "Auditable Hex Rule" del DESIGN.md.
 *
 * Honestidad tecnica:
 *  - prompt_version es el VIGENTE en runtime para el tutor-service. La
 *    fuente declarativa esta en `ai-native-prompts/manifest.yaml`
 *    (expuesta via GET /api/v1/active_configs); por ahora es hardcoded
 *    aca con TODO de conectarlo cuando ese endpoint este en el ROUTE_MAP
 *    del api-gateway.
 *  - classifier_config_hash truncado primer-4 + ultimos-4. Si hay
 *    classification reciente en sessionStorage, lo usa; sino "pendiente".
 *  - n_eventos cadena: poll cada 30s al verify del episodio activo. Sin
 *    episodio activo cae al ultimo conocido + label "ultima verificacion:
 *    hace X". NO live counter falso.
 *
 * Tambien muestra la version del labeler (`LABELER_VERSION`, abajo).
 */
import { useEffect, useState } from "react"

const LS_AUDIT_HASH_KEY = "audit-classifier-hash"
const LS_AUDIT_CHAIN_KEY = "audit-chain-state"

// ⚠️ Al bumpear el prompt del tutor, esto se mueve en el MISMO commit que
// `ai-native-prompts/manifest.yaml` y `tutor-service/config.py`. Si divergen,
// el pie de auditoria le informa al usuario una version que no es la que la
// trazabilidad esta registrando.
//
// BUG-05 (QA 2026-09-23): divergio. El manifest y config.py corren v1.5.0 y
// esta constante seguia en v1.3.0 desde los bumps v1.4.0/v1.5.0 — el pie mentia
// la version en prod. Bump de emergencia a v1.5.0.
//
// HU-010 (2026-11-22): volvio a divergir (el pie decia v1.5.0 con el tutor en
// v1.11.0). Ahora esta en v1.11.0 y lo ata una prueba:
// `apps/web-student/tests/Hu010Pie.test.tsx` lee `default_prompt_version` de
// `apps/tutor-service/src/tutor_service/config.py` y exige que el pie muestre
// esa misma version. Un bump del prompt que no mueva esta constante pone ese
// test en rojo. Leer `GET /api/v1/active_configs` sigue siendo la alternativa
// para no depender de un literal, pero no hace falta mientras el test lo ate.
// HU-054 (2026-11-29): se mueve a v1.12.0 junto con config.py.
// HU-064 (2026-11-30): se mueve a v1.12.1 junto con config.py.
// HU-069 (2026-11-30): se mueve a v1.12.2 junto con config.py.
// HU-074 (2026-12-01): se mueve a v1.13.0 junto con config.py.
const PROMPT_VERSION = "tutor/v1.13.0"
// NO es el prompt: es el etiquetador N1-N4 (ADR-020). Se bumpea por sus propias
// reglas y cambiarlo re-etiqueta historicos. No tocar en bumps de prompt.
// HU-018 (F04): el pie decia 1.2.0 con el labeler en 1.3.0. Tiene que ser el
// `LABELER_VERSION` de `apps/classifier-service/.../services/event_labeler.py`,
// y lo vigila `apps/classifier-service/tests/unit/test_hu018_version_labeler_en_pie.py`:
// un bump del labeler que no mueva esta constante pone ese test en rojo.
const LABELER_VERSION = "1.3.0"

interface ChainState {
  events: number
  lastVerifiedAt: number | null
  episodeId: string | null
}

interface VerifyResponse {
  episode_id: string
  events_count: number
  is_intact: boolean
  reason: string | null
}

function truncateHash(hash: string | null): string {
  if (!hash || hash.length < 10) return "pendiente"
  return `${hash.slice(0, 4)}...${hash.slice(-4)}`
}

function relativeAgo(ts: number | null): string {
  if (ts === null) return "nunca"
  const seconds = Math.floor((Date.now() - ts) / 1000)
  if (seconds < 5) return "ahora"
  if (seconds < 60) return `hace ${seconds}s`
  if (seconds < 3600) return `hace ${Math.floor(seconds / 60)}m`
  return `hace ${Math.floor(seconds / 3600)}h`
}

interface AuditFooterProps {
  /** Episodio activo si lo hay; usado para poll del verify endpoint. */
  episodeId: string | null
  /** Hash del classifier de la classification mas reciente (si existe). */
  classifierHash?: string | null
  /** Suplemento opcional. Hoy lo usa la vista adversaria (guardrails_corpus). */
  extraLabel?: string
  /**
   * Plegado (revision de la comision Test del Pre, 07/12/2026, P6): una linea
   * chica "Datos de auditoria" que se abre con un clic. Lo usa la web del
   * alumno: los datos siguen a la vista (transparencia de auditoria, FIX-18)
   * pero dejan de competir con el contenido. Sin la prop, como siempre.
   */
  plegado?: boolean
}

export function AuditFooter({
  episodeId,
  classifierHash,
  extraLabel,
  plegado = false,
}: AuditFooterProps) {
  const [chain, setChain] = useState<ChainState>(() => {
    if (typeof window === "undefined") {
      return { events: 0, lastVerifiedAt: null, episodeId: null }
    }
    try {
      const raw = window.sessionStorage.getItem(LS_AUDIT_CHAIN_KEY)
      if (!raw) return { events: 0, lastVerifiedAt: null, episodeId: null }
      const parsed = JSON.parse(raw) as ChainState
      return parsed
    } catch {
      return { events: 0, lastVerifiedAt: null, episodeId: null }
    }
  })

  const [hash, setHash] = useState<string | null>(() => {
    if (classifierHash) return classifierHash
    if (typeof window === "undefined") return null
    return window.sessionStorage.getItem(LS_AUDIT_HASH_KEY)
  })

  // Cuando llega un classifierHash nuevo desde la page, lo persistimos.
  useEffect(() => {
    if (classifierHash && classifierHash.length >= 10) {
      setHash(classifierHash)
      try {
        window.sessionStorage.setItem(LS_AUDIT_HASH_KEY, classifierHash)
      } catch {
        // ignore
      }
    }
  }, [classifierHash])

  // Poll cada 30s al verify del episodio activo. Sin episodio activo,
  // el footer queda con el ultimo valor conocido del session storage.
  useEffect(() => {
    if (!episodeId) return
    let cancelled = false

    async function verifyOnce() {
      try {
        const r = await fetch(`/api/v1/audit/episodes/${episodeId}/verify`, {
          method: "POST",
        })
        if (!r.ok) return
        const data = (await r.json()) as VerifyResponse
        if (cancelled) return
        const next: ChainState = {
          events: data.events_count,
          lastVerifiedAt: Date.now(),
          episodeId,
        }
        setChain(next)
        try {
          window.sessionStorage.setItem(LS_AUDIT_CHAIN_KEY, JSON.stringify(next))
        } catch {
          // ignore
        }
      } catch {
        // Best-effort. El footer mantiene el ultimo valor conocido.
      }
    }

    void verifyOnce()
    const interval = window.setInterval(verifyOnce, 30_000)
    return () => {
      cancelled = true
      window.clearInterval(interval)
    }
  }, [episodeId])

  const chainLabel = (() => {
    if (chain.events === 0 && chain.lastVerifiedAt === null) {
      return "cadena: sin verificación previa"
    }
    if (episodeId && chain.episodeId === episodeId) {
      return `cadena: ${chain.events} eventos verificados`
    }
    return `cadena: ${chain.events} eventos (última verificación: ${relativeAgo(chain.lastVerifiedAt)})`
  })()

  const datos = (
    <>
      <span>prompt: {PROMPT_VERSION}</span>
      <span aria-hidden="true">{"·"}</span>
      <span>
        classifier: <span data-testid="audit-classifier-hash">{truncateHash(hash)}</span>
      </span>
      <span aria-hidden="true">{"·"}</span>
      <span>labeler: {LABELER_VERSION}</span>
      <span aria-hidden="true">{"·"}</span>
      <span data-testid="audit-chain-label">{chainLabel}</span>
      {extraLabel && (
        <>
          <span aria-hidden="true">{"·"}</span>
          <span data-testid="audit-extra-label">{extraLabel}</span>
        </>
      )}
    </>
  )

  if (plegado) {
    return (
      <footer
        data-testid="audit-footer"
        aria-label="Trazabilidad y auditabilidad del piloto"
        className="border-t border-border-soft bg-canvas px-6 py-1 text-[11px] text-muted-soft"
      >
        <details data-testid="audit-footer-plegado">
          <summary className="cursor-pointer select-none py-0.5 w-fit">Datos de auditoría</summary>
          <p className="mt-1">
            Con estos datos se puede comprobar que tu trabajo quedó registrado sin cambios.
          </p>
          <div className="font-mono text-muted flex flex-wrap items-center gap-x-3 gap-y-1 pb-1.5">
            {datos}
          </div>
        </details>
      </footer>
    )
  }

  return (
    <footer
      data-testid="audit-footer"
      aria-label="Trazabilidad y auditabilidad del piloto"
      className="border-t border-border bg-surface-alt px-6 py-2 font-mono text-xs text-muted flex flex-wrap items-center gap-x-3 gap-y-1"
    >
      {datos}
    </footer>
  )
}
