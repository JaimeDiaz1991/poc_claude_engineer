#!/bin/zsh
# Enciende, apaga o consulta el despachador automático de tickets de Jira.
# Uso: ./scripts/despachador-control.sh encender | apagar | estado | log | consumo | pausar <horas> | reanudar | intervalo <min>
set -euo pipefail
ETIQUETA="dev.agentes-lab.despachador"
DESTINO="$HOME/Library/LaunchAgents/$ETIQUETA.plist"
cd "$(dirname "$0")/.."
mkdir -p logs
ARCHIVO_INTERVALO="logs/intervalo"   # último intervalo elegido, en minutos (por defecto 10, el del plist del repo)

# Copia el plist del repo a LaunchAgents con StartInterval = minutos * 60.
instalar_plist() {
  local minutos segundos
  minutos="$(cat "$ARCHIVO_INTERVALO" 2>/dev/null || echo 10)"
  segundos=$((minutos * 60))
  mkdir -p "$(dirname "$DESTINO")"
  sed -E 's#(<key>StartInterval</key><integer>)[0-9]+(</integer>)#\1'"$segundos"'\2#' \
    scripts/despachador.plist > "$DESTINO"
}
case "${1:-estado}" in
  encender)
    instalar_plist
    launchctl bootout "gui/$(id -u)/$ETIQUETA" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$DESTINO"
    echo "Despachador encendido: revisa Jira cada $(cat "$ARCHIVO_INTERVALO" 2>/dev/null || echo 10) minutos." ;;
  intervalo)
    minutos="${2:-}"
    if ! [[ "$minutos" =~ ^[0-9]+$ ]] || (( minutos < 1 )); then
      echo "Intervalo no válido «$minutos»: usa un entero de minutos >= 1, p. ej. «intervalo 15»."; exit 1
    fi
    echo "$minutos" > "$ARCHIVO_INTERVALO"
    if launchctl print "gui/$(id -u)/$ETIQUETA" >/dev/null 2>&1; then
      instalar_plist
      launchctl bootout "gui/$(id -u)/$ETIQUETA" 2>/dev/null || true
      launchctl bootstrap "gui/$(id -u)" "$DESTINO"
      echo "Intervalo cambiado: el despachador revisa Jira cada $minutos minutos."
    else
      echo "Intervalo guardado: $minutos minutos (se aplicará al encender)."
    fi ;;
  apagar)
    launchctl bootout "gui/$(id -u)/$ETIQUETA" 2>/dev/null || true
    rm -f "$DESTINO"
    echo "Despachador apagado." ;;
  estado)
    if launchctl print "gui/$(id -u)/$ETIQUETA" >/dev/null 2>&1; then echo "Encendido"; else echo "Apagado"; fi
    python3 scripts/despachador.py --estado ;;
  pausar)
    python3 scripts/despachador.py --pausar "${2:-}" ;;
  reanudar)
    python3 scripts/despachador.py --reanudar ;;
  consumo)
    python3 scripts/despachador.py --consumo ;;
  log)
    tail -n 40 logs/despachador.log ;;
  *) echo "Uso: $0 encender | apagar | estado | log | consumo | pausar <horas> | reanudar | intervalo <min>"; exit 1 ;;
esac
