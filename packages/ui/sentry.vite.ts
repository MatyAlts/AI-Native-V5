import { sentryVitePlugin } from "@sentry/vite-plugin"

/**
 * Config de build para Sentry, compartida por los 4 `vite.config.ts`.
 *
 * Con `SENTRY_AUTH_TOKEN`, `SENTRY_ORG` y `SENTRY_PROJECT`: genera sourcemaps,
 * los sube y los borra de `dist/`. Sin ellos no genera sourcemaps, asi nunca
 * quedan publicos en nginx. El token es secreto: nunca con prefijo `VITE_`.
 */
export function sentryBuild(env: Record<string, string | undefined> = process.env): {
  sourcemap: false | "hidden"
  plugins: ReturnType<typeof sentryVitePlugin>[]
} {
  const authToken = env.SENTRY_AUTH_TOKEN
  const org = env.SENTRY_ORG
  const project = env.SENTRY_PROJECT
  const release = env.VITE_SENTRY_RELEASE

  if (!authToken || !org || !project) return { sourcemap: false, plugins: [] }

  return {
    // "hidden": sin el comentario `sourceMappingURL` en el bundle.
    sourcemap: "hidden",
    plugins: [
      sentryVitePlugin({
        authToken,
        org,
        project,
        telemetry: false,
        ...(release ? { release: { name: release } } : {}),
        sourcemaps: { filesToDeleteAfterUpload: ["./dist/**/*.map"] },
      }),
    ],
  }
}
