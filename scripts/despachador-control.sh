#!/bin/zsh
# Enciende, apaga o consulta el despachador automático de tickets de Jira.
# Uso: ./scripts/despachador-control.sh encender | apagar | estado | log | consumo
set -euo pipefail
ETIQUETA="dev.agentes-lab.despachador"
DESTINO="$HOME/Library/LaunchAgents/$ETIQUETA.plist"
cd "$(dirname "$0")/.."
mkdir -p logs
case "${1:-estado}" in
  encender)
    cp scripts/despachador.plist "$DESTINO"
    launchctl bootout "gui/$(id -u)/$ETIQUETA" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$DESTINO"
    echo "Despachador encendido: revisa Jira cada 10 minutos." ;;
  apagar)
    launchctl bootout "gui/$(id -u)/$ETIQUETA" 2>/dev/null || true
    rm -f "$DESTINO"
    echo "Despachador apagado." ;;
  estado)
    if launchctl print "gui/$(id -u)/$ETIQUETA" >/dev/null 2>&1; then echo "Encendido"; else echo "Apagado"; fi ;;
  consumo)
    python3 scripts/despachador.py --consumo ;;
  log)
    tail -n 40 logs/despachador.log ;;
  *) echo "Uso: $0 encender | apagar | estado | log | consumo"; exit 1 ;;
esac
