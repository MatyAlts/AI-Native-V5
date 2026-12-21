#!/bin/sh
# Chequeo de build de VITE_CLERK_PUBLISHABLE_KEY (POSIX sh: corre en node:alpine).
#
# Esa variable se compila en el JS publico de los frontends, asi que solo puede
# llevar una clave publicable (pk_...). Vacia se permite: sin ella los frontends
# arrancan sin pantalla de login. Cualquier otra cosa (en particular una secret
# key sk_...) hace fallar el build. El mensaje NUNCA imprime el valor, solo sus
# 3 primeros caracteres.
clave="${VITE_CLERK_PUBLISHABLE_KEY:-}"

if [ -z "$clave" ]; then
  echo "[OK] VITE_CLERK_PUBLISHABLE_KEY vacia: los frontends arrancan sin login."
  exit 0
fi

case "$clave" in
  pk_test_*)
    echo "[AVISO] VITE_CLERK_PUBLISHABLE_KEY es de una instancia de DESARROLLO de Clerk (pk_test_). No es apta para produccion definitiva."
    exit 0
    ;;
  pk_*)
    echo "[OK] VITE_CLERK_PUBLISHABLE_KEY es una clave publicable (pk_)."
    exit 0
    ;;
esac

prefijo=$(printf '%s' "$clave" | cut -c1-3)
echo "[FAIL] VITE_CLERK_PUBLISHABLE_KEY no empieza con pk_ (empieza con '$prefijo'). Esa variable se compila en el JS publico: use la clave publicable de Clerk, nunca una secret key." >&2
exit 1
