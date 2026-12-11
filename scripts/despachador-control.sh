#!/bin/zsh
# Enciende, apaga o consulta el despachador automático de tickets de Jira.
# Uso: ./scripts/despachador-control.sh encender | apagar | estado | log | consumo | pausar <horas> | reanudar
set -euo pipefail
ETIQUETA="dev.agentes-lab.despachador"
DESTINO="$HOME/Library/LaunchAgents/$ETIQUETA.plist"
cd "$(dirname "$0")/.."
mkdir -p logs
RUNTIME="${DESPACHADOR_RUNTIME:-$HOME/agentes-lab-runtime}"

# ARQ-164: Python >= 3.11 para el despachador (nunca el /usr/bin/python3 del sistema)
resolver_python() {
  local c ruta
  for c in "${DESPACHADOR_PYTHON:-}" python3.12 python3.11 python3.13 python3; do
    [ -n "$c" ] || continue
    ruta="$(command -v "$c" 2>/dev/null)" || continue
    [ "$ruta" = "/usr/bin/python3" ] && continue
    if "$ruta" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
      echo "$ruta"; return 0
    fi
  done
  return 1
}
case "${1:-estado}" in
  encender)
    PYTHON_RUNTIME="$(resolver_python)" || { echo "Hace falta Python >= 3.11 (define DESPACHADOR_PYTHON); /usr/bin/python3 no sirve." >&2; exit 1; }
    # Genera el plist desde la plantilla (sin rutas personales en el repo)
    sed -e "s|__HOME__|$HOME|g" -e "s|__PYTHON__|$PYTHON_RUNTIME|g" scripts/despachador.plist > "$DESTINO"
    # Crea (o actualiza) el runtime aislado antes del primer arranque
    DESPACHADOR_PYTHON="$PYTHON_RUNTIME" bash scripts/actualizar-runtime.sh
    echo "Python del runtime: $PYTHON_RUNTIME (necesita pytest: $PYTHON_RUNTIME -m pip install pytest)"
    launchctl bootout "gui/$(id -u)/$ETIQUETA" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$DESTINO"
    echo "Despachador encendido: revisa Jira cada 10 minutos." ;;
  apagar)
    launchctl bootout "gui/$(id -u)/$ETIQUETA" 2>/dev/null || true
    rm -f "$DESTINO"
    echo "Despachador apagado." ;;
  estado)
    if launchctl print "gui/$(id -u)/$ETIQUETA" >/dev/null 2>&1; then echo "Encendido"; else echo "Apagado"; fi
    echo "Runtime: $(git -C "$RUNTIME" describe --tags 2>/dev/null || echo "sin runtime")"
    python3 scripts/despachador.py --estado ;;
  pausar)
    python3 scripts/despachador.py --pausar "${2:-}" ;;
  reanudar)
    python3 scripts/despachador.py --reanudar ;;
  consumo)
    python3 scripts/despachador.py --consumo ;;
  log)
    tail -n 40 logs/despachador.log ;;
  *) echo "Uso: $0 encender | apagar | estado | log | consumo | pausar <horas> | reanudar"; exit 1 ;;
esac
