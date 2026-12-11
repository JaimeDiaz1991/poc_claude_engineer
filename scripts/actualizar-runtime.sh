#!/usr/bin/env bash
# ARQ-164: actualiza el runtime del despachador (worktree detached en el último tag vX.Y.Z)
# solo si ese tag pasa los tests y `despachador.py --simular` con el Python del runtime.
# Compatible con bash 3.2 (macOS). Siempre sale con 0: el plist sigue con el despachador.
# Variables: DESPACHADOR_RUNTIME (def. ~/agentes-lab-runtime), DESPACHADOR_LOGS (def. <repo>/logs),
#            DESPACHADOR_PYTHON (def. python3).
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
RUNTIME="${DESPACHADOR_RUNTIME:-$HOME/agentes-lab-runtime}"
LOGS="${DESPACHADOR_LOGS:-$REPO/logs}"
PY="${DESPACHADOR_PYTHON:-python3}"
mkdir -p "$LOGS"
LOGS="$(cd "$LOGS" && pwd)"   # ruta absoluta: el log no depende del directorio de trabajo
LOG="$LOGS/despachador.log"
FALLIDOS="$LOGS/runtime-fallido"

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') [runtime] $*" >> "$LOG"; }

TMP="$(mktemp -d "${TMPDIR:-/tmp}/runtime-verif.XXXXXX")"
limpiar() {
  git -C "$REPO" worktree remove --force "$TMP/wt" >/dev/null 2>&1 || true
  rm -rf "$TMP"
}
trap limpiar EXIT

# Tags remotos al día (si no hay red se sigue con los que ya hay)
git -C "$REPO" fetch --tags --quiet >/dev/null 2>&1 || log "aviso: git fetch --tags falló; uso los tags locales"

# Último tag vX.Y.Z (comparación numérica; sin sort -V, que no está en bash 3.2/BSD antiguo)
ULTIMO="$(git -C "$REPO" tag -l 'v*' | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' \
  | sort -t. -k1.2,1n -k2,2n -k3,3n | tail -n 1 || true)"
if [ -z "$ULTIMO" ]; then
  log "sin tags vX.Y.Z: no hay nada que actualizar"
  exit 0
fi

ACTUAL=""
if [ -e "$RUNTIME/.git" ]; then
  ACTUAL="$(git -C "$RUNTIME" describe --tags --exact-match 2>/dev/null || true)"
fi
[ "$ACTUAL" = "$ULTIMO" ] && exit 0

if [ -f "$FALLIDOS" ] && grep -qx "$ULTIMO" "$FALLIDOS"; then
  exit 0   # ya falló: no se reintenta hasta que se borre la línea o salga otro tag
fi

fallo() {
  log "no actualizo a $ULTIMO ($1); el runtime sigue en ${ACTUAL:-ninguno}."
  cp "$TMP/salida.txt" "$LOGS/runtime-verificacion.txt" 2>/dev/null || true  # salida de la última verificación fallida
  echo "$ULTIMO" >> "$FALLIDOS"
  exit 0
}

# Verificación en un worktree temporal del tag
if ! git -C "$REPO" worktree add --detach "$TMP/wt" "$ULTIMO" >"$TMP/salida.txt" 2>&1; then
  fallo "no se pudo crear el worktree temporal"
fi
mkdir -p "$TMP/logs"
if ! ( cd "$TMP/wt" && "$PY" -m pytest -q ) >>"$TMP/salida.txt" 2>&1; then
  fallo "fallan los tests con $PY (¿tiene pytest instalado?)"
fi
if ! ( cd "$TMP/wt" && DESPACHADOR_LOGS="$TMP/logs" "$PY" scripts/despachador.py --simular ) >>"$TMP/salida.txt" 2>&1; then
  fallo "falla despachador.py --simular"
fi

# Todo en verde: mover (o crear) el runtime
if [ -e "$RUNTIME/.git" ]; then
  git -C "$RUNTIME" checkout --detach --quiet "$ULTIMO" || fallo "no se pudo mover el runtime"
else
  git -C "$REPO" worktree add --detach "$RUNTIME" "$ULTIMO" >/dev/null 2>&1 || fallo "no se pudo crear el runtime"
fi
log "runtime actualizado a $ULTIMO (antes: ${ACTUAL:-ninguno})"
exit 0
