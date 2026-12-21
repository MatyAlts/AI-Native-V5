#!/usr/bin/env bash
# Prueba scripts/check-clerk-key.sh: una clave vacia o pk_ pasa; sk_ u otra cosa falla
# sin imprimir el valor. Uso: bash tests/scripts/test_check_clerk_key.sh
set -u
cd "$(dirname "$0")/../.."
S=scripts/check-clerk-key.sh
fallos=0

esperar() { # descripcion codigo_esperado valor
  local desc="$1" esperado="$2" valor="$3" salida codigo
  salida=$(VITE_CLERK_PUBLISHABLE_KEY="$valor" bash "$S" 2>&1); codigo=$?
  if [ "$codigo" -ne "$esperado" ]; then
    echo "[FAIL] $desc: salio $codigo, se esperaba $esperado"; fallos=$((fallos+1)); return
  fi
  if [ "$esperado" -ne 0 ] && echo "$salida" | grep -q "${valor:4}"; then
    echo "[FAIL] $desc: el mensaje imprime mas que el prefijo"; fallos=$((fallos+1)); return
  fi
  echo "[OK] $desc"
}

esperar "pk_test pasa" 0 "pk_test_x1y2z3"
esperar "pk_live pasa" 0 "pk_live_x1y2z3"
esperar "vacia pasa" 0 ""
esperar "sk_test falla" 1 "sk_test_secretoabcdef"
esperar "sk_live falla" 1 "sk_live_secretoabcdef"
esperar "valor arbitrario falla" 1 "cualquiercosa123"

# Variable sin definir (como cuando el ARG no llega): pasa.
env -u VITE_CLERK_PUBLISHABLE_KEY bash "$S" >/dev/null 2>&1 && echo "[OK] sin definir pasa" || { echo "[FAIL] sin definir"; fallos=$((fallos+1)); }

# pk_test avisa que es instancia de desarrollo.
VITE_CLERK_PUBLISHABLE_KEY=pk_test_x bash "$S" 2>&1 | grep -qi "desarrollo" && echo "[OK] pk_test avisa" || { echo "[FAIL] pk_test sin aviso"; fallos=$((fallos+1)); }

[ "$fallos" -eq 0 ] && echo "TODO OK" || { echo "$fallos fallo(s)"; exit 1; }
