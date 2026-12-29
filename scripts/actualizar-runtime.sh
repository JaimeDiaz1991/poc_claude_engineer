#!/usr/bin/env bash
# ARQ-164: actualiza el runtime del despachador (worktree detached en el último tag vX.Y.Z)
# solo si ese tag pasa los tests y `despachador.py --simular` con el Python del runtime.
# ARQ-284: con el runtime en el último tag, actualiza también la copia instalada de la Oficina.
# Compatible con bash 3.2 (macOS). Siempre sale con 0: el plist sigue con el despachador.
# Variables: DESPACHADOR_RUNTIME (def. ~/agentes-lab-runtime), DESPACHADOR_LOGS (def. <repo>/logs),
#            DESPACHADOR_PYTHON (def. python3),
#            OFICINA_DESTINO (def. ~/Library/Application Support/Oficina de agentes).
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
RUNTIME="${DESPACHADOR_RUNTIME:-$HOME/agentes-lab-runtime}"
LOGS="${DESPACHADOR_LOGS:-$REPO/logs}"
PY="${DESPACHADOR_PYTHON:-python3}"
OFICINA="${OFICINA_DESTINO:-$HOME/Library/Application Support/Oficina de agentes}"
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
# Copia scripts, config y oficina del tag (ya verificado) sobre la copia instalada y reinicia su
# servicio. No instala ni borra. VERSION se escribe al final: si algo falla, la siguiente pasada reintenta.
oficina_fallo() {
  log "oficina no actualizada a $ULTIMO ($1); se reintentará en la siguiente pasada"
}

actualizar_oficina() {
  [ -d "$OFICINA" ] || return 0
  # ARQ-373: el tag verificado es el checkout revisado más reciente que la Oficina compara con su copia
  COMMIT="$(git -C "$REPO" rev-parse "$ULTIMO^{commit}")"
  # Solo avanza: no pisa una anotación de la misma versión o posterior (p. ej. «oficina-control.py revisar»).
  PREVIA="$(sed -n 's/.*"version": *"\([0-9.]*\)".*/\1/p' "$LOGS/oficina-revisado.json" 2>/dev/null || true)"
  if [ "$PREVIA" != "${ULTIMO#v}" ] && \
     [ "$(printf '%s\n%s\n' "$PREVIA" "${ULTIMO#v}" | sort -t. -k1,1n -k2,2n -k3,3n | tail -n 1)" = "${ULTIMO#v}" ]; then
    { printf '{"commit":"%s","version":"%s","revisado":"%s"}\n' "$COMMIT" "${ULTIMO#v}" "$(date '+%Y-%m-%dT%H:%M:%S%z')" \
      > "$LOGS/oficina-revisado.json"; } 2>>"$LOG" || log "aviso: no se pudo anotar el checkout revisado"
  fi
  [ -e "$OFICINA/FIJADA" ] && return 0   # copia puesta a mano (oficina-control.py actualizar o revertir)
  [ "$(cat "$OFICINA/VERSION" 2>/dev/null || true)" = "$ULTIMO" ] && return 0
  mkdir "$TMP/oficina" 2>>"$LOG" || { oficina_fallo "no se pudo preparar la copia"; return 0; }
  { git -C "$REPO" archive "$ULTIMO" scripts config oficina | tar -xf - -C "$TMP/oficina"; } 2>>"$LOG" \
    || { oficina_fallo "no se pudieron extraer los ficheros del tag"; return 0; }
  cp -R "$TMP/oficina/." "$OFICINA/" 2>>"$LOG" || { oficina_fallo "falla la copia"; return 0; }
  launchctl kickstart -k "gui/$(id -u)/dev.agentes-lab.oficina" >>"$LOG" 2>&1 \
    || { oficina_fallo "falla el reinicio del servicio"; return 0; }
  echo "$ULTIMO" 2>>"$LOG" > "$OFICINA/VERSION" || { oficina_fallo "no se pudo escribir VERSION"; return 0; }
  { printf '{"commit":"%s","version":"%s","instalada":"%s"}\n' "$COMMIT" "${ULTIMO#v}" "$(date '+%Y-%m-%dT%H:%M:%S%z')" \
    > "$OFICINA/instalada.json"; } 2>>"$LOG" || log "aviso: no se pudo escribir instalada.json"
  rm -rf "$OFICINA/.anterior"   # la copia de reversión quedó atrás: que «revertir» no vuelva a algo viejo
  log "oficina actualizada a $ULTIMO"
}

if [ "$ACTUAL" = "$ULTIMO" ]; then
  actualizar_oficina
  exit 0
fi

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
actualizar_oficina
exit 0
