#!/bin/zsh
# Enciende, apaga o consulta el despachador automático de tickets de Jira.
# Uso: ./scripts/despachador-control.sh encender | apagar | estado | log | consumo | pausar <horas> | reanudar
set -euo pipefail
ETIQUETA="dev.agentes-lab.despachador"
DESTINO="$HOME/Library/LaunchAgents/$ETIQUETA.plist"
cd "$(dirname "$0")/.."
LOGS="${DESPACHADOR_LOGS:-$HOME/agentes-lab/logs}"
mkdir -p "$LOGS"
# Python para los subcomandos de consulta: no exige 3.11 (solo `encender`)
PY="${DESPACHADOR_PYTHON:-python3}"
RUNTIME="$HOME/agentes-lab-runtime"

# Python >= 3.11: DESPACHADOR_PYTHON o autodetección (launchd no usa el python del sistema)
elegir_python() {
  local c
  for c in "${DESPACHADOR_PYTHON:-}" /opt/homebrew/bin/python3.13 /opt/homebrew/bin/python3.12 /opt/homebrew/bin/python3.11 /opt/homebrew/bin/python3 /usr/local/bin/python3; do
    [[ -n "$c" && -x "$c" ]] || continue
    if "$c" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then echo "$c"; return 0; fi
  done
  echo "No hay Python >= 3.11: instala uno (brew install python) o define DESPACHADOR_PYTHON." >&2
  return 1
}
case "${1:-estado}" in
  encender)
    PYTHON="$(elegir_python)"
    sed -e "s|__HOME__|$HOME|g" -e "s|__PYTHON__|$PYTHON|g" scripts/despachador.plist > "$DESTINO"
    launchctl bootout "gui/$(id -u)/$ETIQUETA" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$DESTINO"
    echo "Despachador encendido: revisa Jira cada 10 minutos." ;;
  apagar)
    launchctl bootout "gui/$(id -u)/$ETIQUETA" 2>/dev/null || true
    rm -f "$DESTINO"
    echo "Despachador apagado." ;;
  estado)
    if launchctl print "gui/$(id -u)/$ETIQUETA" >/dev/null 2>&1; then echo "Encendido"; else echo "Apagado"; fi
    echo "Runtime: $(git -C "$RUNTIME" describe --tags 2>/dev/null || echo 'sin runtime')"
    "$PY" scripts/despachador.py --estado ;;
  pausar)
    "$PY" scripts/despachador.py --pausar "${2:-}" ;;
  reanudar)
    "$PY" scripts/despachador.py --reanudar ;;
  consumo)
    "$PY" scripts/despachador.py --consumo ;;
  log)
    tail -n 40 "$LOGS/despachador.log" ;;
  *) echo "Uso: $0 encender | apagar | estado | log | consumo | pausar <horas> | reanudar"; exit 1 ;;
esac
