import * as Sentry from "@sentry/react"

/** Variables de build que usa Sentry. Cada app pasa `import.meta.env`. */
export interface SentryEnv {
  VITE_SENTRY_DSN?: string
  VITE_SENTRY_ENVIRONMENT?: string
  VITE_SENTRY_RELEASE?: string
}

export type SentryApp = "web-admin" | "web-landing" | "web-student" | "web-teacher"

const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/gi

/** Saca query y hash (tokens, studentId) y los ids que vayan en el path. */
export function limpiarUrl(url: string): string {
  return (url.split(/[?#]/)[0] ?? "").replace(UUID, ":id")
}

/** Ultimo filtro antes de enviar: sin usuario, sin headers y con URLs limpias. */
export function limpiarEvento(event: Sentry.ErrorEvent): Sentry.ErrorEvent {
  // biome-ignore lint/performance/noDelete: la clave no debe viajar, ni vacia
  delete event.user
  if (event.request?.url) event.request = { url: limpiarUrl(event.request.url) }
  else {
    // biome-ignore lint/performance/noDelete: idem
    delete event.request
  }
  if (event.transaction) event.transaction = limpiarUrl(event.transaction)
  return event
}

/**
 * Inicializa Sentry para una app. Sin `VITE_SENTRY_DSN` no hace nada.
 *
 * Solo errores (incluye `window.onerror` y `unhandledrejection`, que trae el SDK
 * por defecto): sin traces, sin Session Replay y sin breadcrumbs. Las apps
 * muestran codigo y chat de estudiantes, por eso todo va cerrado (ADR-013).
 */
export function initSentry({ app, env: vars }: { app: SentryApp; env: object }): void {
  // `object` porque cada app tipa su propio `ImportMetaEnv`.
  const env = vars as SentryEnv
  const dsn = env.VITE_SENTRY_DSN
  if (!dsn) return

  Sentry.init({
    dsn,
    environment: env.VITE_SENTRY_ENVIRONMENT || "production",
    ...(env.VITE_SENTRY_RELEASE ? { release: env.VITE_SENTRY_RELEASE } : {}),
    initialScope: { tags: { app } },
    // En el SDK v11 lo que no se declara aca se recolecta.
    dataCollection: {
      userInfo: false,
      cookies: false,
      httpHeaders: false,
      httpBodies: [],
      urlQueryParams: false,
      genAI: { inputs: false, outputs: false },
      stackFrameVariables: false,
    },
    // Los pings de sesion no son errores.
    integrations: (integraciones) => integraciones.filter((i) => i.name !== "BrowserSession"),
    // Consola, clicks, navegacion y red pueden traer texto o ids del alumno.
    beforeBreadcrumb: () => null,
    beforeSend: limpiarEvento,
  })
}
