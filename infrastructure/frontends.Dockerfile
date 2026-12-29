# Multi-stage build de los 4 frontends + Nginx que los sirve.
#
# Stage 1: instala pnpm + dependencies del monorepo, buildea los 4 frontends
# Vite. Output: apps/web-{admin,teacher,student,landing}/dist/.
#
# Stage 2: nginx:alpine sirviendo los 4 dist/ en paths separados, con proxy
# /api/ -> api-gateway:8000.
#
# Build context: root del repo (..). El compose pasa context: ../ para que
# el COPY pueda acceder al monorepo entero (workspace pnpm necesita lockfile
# y todos los packages/* compartidos).

# ─────────────────────────────────────────────────────────────────────
# Stage 1: builder
# ─────────────────────────────────────────────────────────────────────
FROM node:20-alpine AS builder

# URL base consumida por los bundles Vite en build-time.
# Si queda vacia, los frontends mantienen requests relativas `/api/*`
# (que nginx frontends proxea a api-gateway:8000).
ARG VITE_API_URL=
ENV VITE_API_URL=$VITE_API_URL

ARG VITE_CLERK_PUBLISHABLE_KEY=
ENV VITE_CLERK_PUBLISHABLE_KEY=$VITE_CLERK_PUBLISHABLE_KEY

# Sentry (opcional). Sin DSN los bundles no envian nada.
ARG VITE_SENTRY_DSN=
ENV VITE_SENTRY_DSN=$VITE_SENTRY_DSN
ARG VITE_SENTRY_ENVIRONMENT=production
ENV VITE_SENTRY_ENVIRONMENT=$VITE_SENTRY_ENVIRONMENT
# Hash del commit desplegado.
ARG VITE_SENTRY_RELEASE=
ENV VITE_SENTRY_RELEASE=$VITE_SENTRY_RELEASE
# Cuestionarios de investigacion del web-student (ADR-053): solo `true` los
# muestra; vacio o ausente los deja ocultos.
ARG VITE_INSTRUMENTOS_HABILITADOS=
ENV VITE_INSTRUMENTOS_HABILITADOS=$VITE_INSTRUMENTOS_HABILITADOS
# URL publica del web-student, para el link de instrumentos que arma el
# web-teacher. ARG sin ENV ni default: el web-teacher usa `??`, asi que un
# string vacio daria un link relativo al dominio del docente. El RUN del build
# la borra del entorno si llega vacia, y el bundle cae al fallback.
ARG VITE_STUDENT_APP_URL
# Subida de sourcemaps. ARG sin ENV: solo existen en la etapa builder.
ARG SENTRY_AUTH_TOKEN=
ARG SENTRY_ORG=
ARG SENTRY_PROJECT=

# pnpm via corepack (incluido en Node 20).
RUN corepack enable && corepack prepare pnpm@9.12.0 --activate

WORKDIR /repo

# Copia mínima para resolver dependencies (mejor cache layer).
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml turbo.json ./
COPY apps/web-admin/package.json   apps/web-admin/package.json
COPY apps/web-teacher/package.json apps/web-teacher/package.json
COPY apps/web-student/package.json apps/web-student/package.json
COPY apps/web-landing/package.json apps/web-landing/package.json
# Solo los packages que SON Node (tienen package.json). Los otros
# packages del workspace (observability, platform-ops, test-utils,
# contracts/src/python) son Python puro y no tienen package.json.
COPY packages/ui/package.json           packages/ui/package.json
COPY packages/auth-client/package.json  packages/auth-client/package.json
COPY packages/contracts/package.json    packages/contracts/package.json
COPY packages/ctr-client/package.json   packages/ctr-client/package.json
COPY packages/pseint/package.json       packages/pseint/package.json

# Instala todas las deps del workspace (frozen lockfile = reproducible).
RUN pnpm install --frozen-lockfile

# Cache-bust: en el deploy managed (EasyPanel) la cache de build a veces NO se
# invalida aunque el código source cambie, sirviendo un bundle viejo (gotcha
# 2026-06-16: el checkbox permite_pausa no aparecía en prod pese a estar en
# main). Bumpear este valor rompe la cache desde acá y fuerza recompilar los 3
# frontends con el código actual.
ARG FRONTEND_CACHEBUST=20260720-1
RUN echo "frontend cachebust: $FRONTEND_CACHEBUST"

# Ahora sí copia el código source de apps y packages necesarios.
COPY packages/ packages/
COPY apps/web-admin/   apps/web-admin/
COPY apps/web-teacher/ apps/web-teacher/
COPY apps/web-student/ apps/web-student/
COPY apps/web-landing/ apps/web-landing/
# La tabla de paridad del corrector de salida. NO es opcional para el build:
# `tsc -b` typechequea tambien los `tests/`, y tres de ellos la importan por
# ruta relativa (`../../../tests/fixtures/paridad-salida.json`). Sin esta linea
# el build muere con TS2307 — y el CI no lo ve, porque ahi el repo esta entero
# y acá se copia solo lo que se pide. Fue exactamente lo que rompio el deploy
# del 2026-08-28.
#
# No engorda la imagen final: esto es la etapa `builder`, y el runtime solo
# copia los `dist/`.
COPY tests/fixtures/ tests/fixtures/

# Chequeo de la clave publicable de Clerk (falla si no empieza con pk_; vacia
# se permite). La logica vive en scripts/check-clerk-key.sh para poder probarla
# sin Docker (tests/scripts/test_check_clerk_key.sh).
COPY scripts/check-clerk-key.sh scripts/check-clerk-key.sh
RUN sh scripts/check-clerk-key.sh

COPY scripts/generar-csp.sh scripts/generar-csp.sh
RUN mkdir -p /csp/modos \
 && sh scripts/generar-csp.sh reporte > /csp/modos/reporte.conf \
 && sh scripts/generar-csp.sh bloqueo > /csp/modos/bloqueo.conf \
 && cp /csp/modos/reporte.conf /csp/activa.conf

# Version para Sentry: si no se cargo VITE_SENTRY_RELEASE, el commit que pasa
# EasyPanel. Va aca y no arriba para no invalidar la cache del pnpm install.
ARG GIT_SHA=
ENV VITE_SENTRY_RELEASE=${VITE_SENTRY_RELEASE:-$GIT_SHA}

# Build de los 4 frontends. Cada uno produce apps/<name>/dist/.
RUN if [ -z "${VITE_STUDENT_APP_URL:-}" ]; then unset VITE_STUDENT_APP_URL; else export VITE_STUDENT_APP_URL; fi \
 && pnpm --filter @platform/web-admin   build \
 && pnpm --filter @platform/web-teacher build \
 && pnpm --filter @platform/web-student build \
 && pnpm --filter @platform/web-landing build

# Pyodide sale del paquete npm fijado en el lockfile (hash verificado al
# instalar). Solo el nucleo: no se cargan paquetes adicionales.
RUN mkdir /pyodide-dist && cd packages/ui/node_modules/pyodide \
 && cp pyodide.js pyodide.asm.js pyodide.asm.wasm python_stdlib.zip pyodide-lock.json /pyodide-dist/

# ─────────────────────────────────────────────────────────────────────
# Stage 2: runtime nginx
# ─────────────────────────────────────────────────────────────────────
FROM nginx:alpine

# Cache-bust del stage runtime. BuildKit cacheaba los `COPY --from=builder
# dist/` de abajo AUNQUE el builder recompilara (bug multi-stage 2026-06-16:
# el `pnpm build` corría 87s pero el COPY del dist salía CACHED → servía el
# bundle viejo). Re-declarar el ARG acá invalida el stage 2 y fuerza re-copiar
# los `dist/` recién compilados. Bumpear el valor en un rebuild futuro.
ARG FRONTEND_CACHEBUST=20260720-1
RUN echo "stage2 cachebust: $FRONTEND_CACHEBUST"

# Quita config default y mete la nuestra.
RUN rm -f /etc/nginx/conf.d/default.conf
COPY infrastructure/nginx-frontends.conf /etc/nginx/conf.d/frontends.conf
COPY --from=builder /csp/ /etc/nginx/csp/
# CSP_MODO, al arrancar. El permiso va aca: nginx saltea un script sin el.
COPY --chmod=755 infrastructure/csp-modo.sh /docker-entrypoint.d/40-csp-modo.sh
# Basic Auth: montar /etc/nginx/.htpasswd en runtime, fuera de la imagen.

# Copia los 4 builds a paths separados dentro de /usr/share/nginx/html.
COPY --from=builder /repo/apps/web-admin/dist/   /usr/share/nginx/html/admin/
COPY --from=builder /repo/apps/web-teacher/dist/ /usr/share/nginx/html/teacher/
COPY --from=builder /repo/apps/web-student/dist/ /usr/share/nginx/html/student/
COPY --from=builder /repo/apps/web-landing/dist/ /usr/share/nginx/html/landing/
COPY packages/ui/aislado/                        /usr/share/nginx/html/aislado/
COPY --from=builder /pyodide-dist/ /usr/share/nginx/html/pyodide/v0.26.3/
# Red de seguridad: ningun sourcemap se sirve.
RUN find /usr/share/nginx/html -name '*.map' -delete


# nginx:alpine ya tiene CMD por default: nginx -g 'daemon off;'.
