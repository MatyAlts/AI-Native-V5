#!/bin/sh
# Imprime la politica de contenido de los frontends para nginx.
# Uso: generar-csp.sh [reporte|bloqueo]. Las reglas son las mismas; cambia el
# encabezado: `reporte` (por defecto) avisa, `bloqueo` ademas bloquea. El build
# genera los dos e infrastructure/csp-modo.sh elige al arrancar.
# POSIX sh: corre en node:alpine durante el build.
#
# Los origenes de Clerk y Sentry salen de las mismas variables que usan los
# bundles. Con DSN de Sentry, los avisos van al api-gateway, que les saca los
# datos del alumno y los reenvia; sin DSN solo se ven en la consola del navegador.
# No mandarlos directo a Sentry: llevan la direccion completa de la pagina.
set -eu

case "${1:-reporte}" in
  reporte) encabezado="Content-Security-Policy-Report-Only" ;;
  bloqueo) encabezado="Content-Security-Policy" ;;
  *) echo "uso: $0 [reporte|bloqueo]" >&2; exit 2 ;;
esac

clerk=""
clave="${VITE_CLERK_PUBLISHABLE_KEY:-}"
case "$clave" in
  pk_test_* | pk_live_*)
    b64="${clave#pk_*_}"
    while [ $(( ${#b64} % 4 )) -ne 0 ]; do b64="$b64="; done
    host=$(printf '%s' "$b64" | base64 -d 2>/dev/null | tr -d '$') || host=""
    case "$host" in
      "" | *[!A-Za-z0-9.-]*) echo "[AVISO] no se pudo leer el dominio de Clerk de la clave publicable" >&2 ;;
      *) clerk=" https://$host" ;;
    esac
    ;;
esac

sentry=""
reporte=""
dsn="${VITE_SENTRY_DSN:-}"
if printf '%s' "$dsn" | grep -Eq '^https://[A-Za-z0-9]+@[A-Za-z0-9.-]+/[0-9]+$'; then
  resto="${dsn#https://}"
  resto="${resto#*@}"
  host="${resto%%/*}"
  sentry=" https://$host"
  reporte="; report-uri /api/v1/avisos-csp"
elif [ -n "$dsn" ]; then
  echo "[AVISO] VITE_SENTRY_DSN no tiene el formato esperado: la politica queda sin destino de reportes" >&2
fi

# Con VITE_API_URL el navegador llama a la API en otro origen.
api=""
if printf '%s' "${VITE_API_URL:-}" | grep -Eq '^https?://[A-Za-z0-9.-]+(:[0-9]+)?(/[A-Za-z0-9._/-]*)?$'; then
  resto="${VITE_API_URL#*://}"
  api=" ${VITE_API_URL%%://*}://${resto%%/*}"
elif [ -n "${VITE_API_URL:-}" ]; then
  echo "[AVISO] VITE_API_URL no es una URL completa: no se agrega a la politica" >&2
fi

politica="default-src 'self'"
politica="$politica; script-src 'self' 'wasm-unsafe-eval'$clerk https://challenges.cloudflare.com"
politica="$politica; connect-src 'self'$api$clerk$sentry https://clerk-telemetry.com"
politica="$politica; img-src 'self' data: blob: https://img.clerk.com"
politica="$politica; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com"
politica="$politica; font-src 'self' data: https://fonts.gstatic.com"
politica="$politica; worker-src 'self' blob:"
politica="$politica; frame-src 'self' https://challenges.cloudflare.com"
politica="$politica; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'$reporte"

printf 'add_header %s "%s" always;\n' "$encabezado" "$politica"
