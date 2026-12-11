#!/bin/zsh
# ARQ-164: mantiene ~/agentes-lab-runtime en el último tag vX.Y.Z que pase pytest y --simular.
# Si algo falla, el runtime no se toca y se anota una línea en el log.
set -euo pipefail
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
COPIA="$(cd "$(dirname "$0")/.." && pwd)"
RUNTIME="${RUNTIME:-$HOME/agentes-lab-runtime}"
LOGS="${DESPACHADOR_LOGS:-$HOME/agentes-lab/logs}"
PYTHON="${DESPACHADOR_PYTHON:-python3}"
mkdir -p "$LOGS"

anotar() { print -r -- "$(date '+%Y-%m-%d %H:%M:%S') actualizar-runtime: $*" >> "$LOGS/despachador.log"; }

git -C "$COPIA" fetch --tags --quiet 2>/dev/null || true
NUEVO="$(git -C "$COPIA" tag --list 'v[0-9]*' | sort -V | tail -n 1)"
[[ -n "$NUEVO" ]] || exit 0
ACTUAL="$(git -C "$RUNTIME" describe --tags --exact-match 2>/dev/null || true)"
[[ "$NUEVO" != "$ACTUAL" ]] || exit 0
# Tag que ya falló: no repetir pytest hasta que haya un tag distinto
[[ "$(cat "$LOGS/runtime-fallido" 2>/dev/null || true)" != "$NUEVO" ]] || exit 0

# Comando de verificación: inyectable para los tests
if [[ -z "${ACTUALIZAR_VERIFICAR:-}" ]]; then
  if ! "$PYTHON" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
    anotar "Python >= 3.11 requerido (DESPACHADOR_PYTHON); no se actualiza a $NUEVO"
    exit 0
  fi
  ACTUALIZAR_VERIFICAR='"$PYTHON" -m pytest -q && DESPACHADOR_LOGS="$TMP/logs" "$PYTHON" scripts/despachador.py --simular'
fi

TMP="$(mktemp -d)"
trap 'git -C "$COPIA" worktree remove --force "$TMP/wt" 2>/dev/null || true; rm -rf "$TMP"' EXIT
mkdir -p "$TMP/logs"
git -C "$COPIA" worktree add --detach --quiet "$TMP/wt" "$NUEVO"
if ! (cd "$TMP/wt" && eval "$ACTUALIZAR_VERIFICAR") >> "$LOGS/despachador.log" 2>&1; then
  print -r -- "$NUEVO" > "$LOGS/runtime-fallido"
  anotar "$NUEVO no pasa la verificación; el runtime sigue en ${ACTUAL:-ninguno}"
  exit 0
fi

if [[ -d "$RUNTIME" ]]; then
  git -C "$RUNTIME" checkout --detach --quiet "$NUEVO"
else
  git -C "$COPIA" worktree add --detach --quiet "$RUNTIME" "$NUEVO"
fi
rm -f "$LOGS/runtime-fallido"
anotar "runtime actualizado a $NUEVO"
