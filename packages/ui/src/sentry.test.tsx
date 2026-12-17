import * as Sentry from "@sentry/react"
import { render } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { sentryBuild } from "../sentry.vite"
import { ErrorBoundary } from "./components/ErrorBoundary"
import { initSentry, limpiarEvento, limpiarUrl } from "./sentry"

vi.mock("@sentry/react", () => ({ init: vi.fn(), captureException: vi.fn() }))
vi.mock("@sentry/vite-plugin", () => ({ sentryVitePlugin: vi.fn(() => ({ name: "sentry" })) }))

const ID = "b1b1b1b1-0001-0001-0001-000000000001"

beforeEach(() => vi.clearAllMocks())

describe("initSentry", () => {
  it("sin DSN no inicializa", () => {
    initSentry({ app: "web-student", env: {} })
    expect(Sentry.init).not.toHaveBeenCalled()
  })

  it("con DSN inicializa cerrado por defecto", () => {
    initSentry({
      app: "web-student",
      env: { VITE_SENTRY_DSN: "https://public@example.invalid/1", VITE_SENTRY_RELEASE: "abc123" },
    })
    const opciones = vi.mocked(Sentry.init).mock.calls[0]?.[0]
    expect(opciones?.release).toBe("abc123")
    expect(opciones?.initialScope).toEqual({ tags: { app: "web-student" } })
    expect(opciones?.dataCollection).toMatchObject({
      userInfo: false,
      cookies: false,
      httpHeaders: false,
      httpBodies: [],
      stackFrameVariables: false,
    })
    expect(opciones?.beforeBreadcrumb?.({ message: "texto del alumno" })).toBeNull()
    const integraciones = opciones?.integrations as (i: { name: string }[]) => { name: string }[]
    expect(integraciones([{ name: "BrowserSession" }, { name: "GlobalHandlers" }])).toEqual([
      { name: "GlobalHandlers" },
    ])
  })
})

describe("filtros", () => {
  it("limpia query, hash e ids de las URL", () => {
    expect(limpiarUrl(`https://x.test/episodio/${ID}?token=s#a`)).toBe(
      "https://x.test/episodio/:id",
    )
  })

  it("saca usuario y headers del evento", () => {
    const evento = limpiarEvento({
      type: undefined,
      user: { id: ID },
      request: { url: `https://x.test/?studentId=${ID}`, headers: { Referer: ID } },
    })
    expect(evento.user).toBeUndefined()
    expect(evento.request).toEqual({ url: "https://x.test/" })
  })
})

describe("ErrorBoundary", () => {
  it("manda a Sentry el error atrapado", () => {
    vi.spyOn(console, "error").mockImplementation(() => {})
    const Rompe = (): never => {
      throw new Error("boom")
    }
    render(
      <ErrorBoundary>
        <Rompe />
      </ErrorBoundary>,
    )
    expect(Sentry.captureException).toHaveBeenCalledWith(
      expect.objectContaining({ message: "boom" }),
      expect.anything(),
    )
    vi.restoreAllMocks()
  })
})

describe("sentryBuild", () => {
  it("sin credenciales no genera sourcemaps", () => {
    expect(sentryBuild({})).toEqual({ sourcemap: false, plugins: [] })
  })

  it("con credenciales los genera ocultos y agrega el plugin", () => {
    const build = sentryBuild({ SENTRY_AUTH_TOKEN: "t", SENTRY_ORG: "o", SENTRY_PROJECT: "p" })
    expect(build.sourcemap).toBe("hidden")
    expect(build.plugins).toHaveLength(1)
  })
})
