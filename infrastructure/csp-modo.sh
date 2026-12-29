#!/bin/sh
# Elige la politica de contenido al arrancar nginx, segun CSP_MODO:
#   reporte (por defecto)  avisa y no bloquea
#   bloqueo                bloquea y avisa
# Con otro valor queda en reporte: este servicio es la unica entrada y un error
# de tipeo no tiene que dejar a todos sin sitio.
set -eu

dir="${CSP_DIR:-/etc/nginx/csp}"
modo="${CSP_MODO:-reporte}"

case "$modo" in
  reporte | bloqueo) ;;
  *)
    echo "[ERROR] CSP_MODO tiene un valor desconocido: queda en reporte y NO bloquea. Valores: reporte, bloqueo" >&2
    modo=reporte
    ;;
esac

cp "$dir/modos/$modo.conf" "$dir/activa.conf"
echo "politica de contenido en modo $modo"
