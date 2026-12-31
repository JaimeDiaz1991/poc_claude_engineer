#!/bin/zsh
# Enciende, apaga o consulta el despachador automático de tickets de Jira.
# Uso: ./scripts/despachador-control.sh encender | motor <auto|codex|claude|opencode> | intervalo <min> | apagar | estado | log | consumo | pausar <horas> | reanudar | codex-pct <N> | cuadre
set -euo pipefail
ETIQUETA="dev.agentes-lab.despachador"
DESTINO="$HOME/Library/LaunchAgents/$ETIQUETA.plist"
# ARQ-318: segundo servicio, sin IA, que relanza el despachador si deja de latir
GUARDIAN="dev.agentes-lab.guardian"
DESTINO_GUARDIAN="$HOME/Library/LaunchAgents/$GUARDIAN.plist"
cd "$(dirname "$0")/.."
LOGS="${DESPACHADOR_LOGS:-$PWD/logs}"
mkdir -p "$LOGS"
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
intervalo_minutos() {
  local valor
  if [ -f "$LOGS/intervalo" ]; then valor="$(<"$LOGS/intervalo")"; else valor=10; fi
  if [[ ! "$valor" =~ '^[0-9]+$' ]] || (( 10#$valor < 1 )); then
    echo "Intervalo guardado no válido: $valor" >&2
    return 1
  fi
  echo $(( 10#$valor ))
}
generar_plist() {
  local python_runtime="$1" minutos="$2" segundos
  segundos=$(( minutos * 60 ))
  mkdir -p "$(dirname "$DESTINO")"
  sed -e "s|__HOME__|$HOME|g" -e "s|__PYTHON__|$python_runtime|g" \
      -e "s|__INTERVALO__|$segundos|g" scripts/despachador.plist > "$DESTINO"
}
case "${1:-estado}" in
  motor)
    MOTOR="${2:-}"
    case "$MOTOR" in
      claude) rm -f "$LOGS/motor" ;;  # mantiene la elección explícita original
      auto|codex|opencode)
        TEMP_MOTOR="$(mktemp "$LOGS/motor.XXXXXX")"
        if ! printf '%s\n' "$MOTOR" > "$TEMP_MOTOR" || ! mv -f "$TEMP_MOTOR" "$LOGS/motor"; then
          rm -f "$TEMP_MOTOR"; exit 1
        fi ;;
      *) echo "Uso: $0 motor <auto|codex|claude|opencode>" >&2; exit 1 ;;
    esac
    echo "Motor: $MOTOR (desde la siguiente pasada; DESPACHADOR_MOTOR tiene precedencia)." ;;
  encender)
    PYTHON_RUNTIME="$(resolver_python)" || { echo "Hace falta Python >= 3.11 (define DESPACHADOR_PYTHON); /usr/bin/python3 no sirve." >&2; exit 1; }
    INTERVALO="$(intervalo_minutos)" || exit 1
    # Genera el plist desde la plantilla (sin rutas personales en el repo)
    generar_plist "$PYTHON_RUNTIME" "$INTERVALO"
    # Crea (o actualiza) el runtime aislado antes del primer arranque
    DESPACHADOR_PYTHON="$PYTHON_RUNTIME" bash scripts/actualizar-runtime.sh
    echo "Python del runtime: $PYTHON_RUNTIME (necesita pytest: $PYTHON_RUNTIME -m pip install pytest)"
    launchctl bootout "gui/$(id -u)/$ETIQUETA" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$DESTINO"
    echo "Despachador encendido: revisa Jira cada $INTERVALO minutos."
    sed -e "s|__HOME__|$HOME|g" -e "s|__PYTHON__|$PYTHON_RUNTIME|g" scripts/guardian.plist > "$DESTINO_GUARDIAN"
    launchctl bootout "gui/$(id -u)/$GUARDIAN" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$DESTINO_GUARDIAN"
    echo "Guardián encendido: comprueba el latido cada 5 minutos." ;;
  intervalo)
    MINUTOS="${2:-}"
    if [[ ! "$MINUTOS" =~ '^[0-9]+$' ]] || (( 10#$MINUTOS < 1 )); then
      echo "Intervalo no válido: usa un entero en minutos mayor o igual que 1." >&2
      exit 1
    fi
    MINUTOS=$(( 10#$MINUTOS ))
    printf '%s\n' "$MINUTOS" > "$LOGS/intervalo"
    if launchctl print "gui/$(id -u)/$ETIQUETA" >/dev/null 2>&1; then
      PYTHON_RUNTIME="$(resolver_python)" || { echo "Hace falta Python >= 3.11 (define DESPACHADOR_PYTHON)." >&2; exit 1; }
      generar_plist "$PYTHON_RUNTIME" "$MINUTOS"
      launchctl bootout "gui/$(id -u)/$ETIQUETA" 2>/dev/null || true
      launchctl bootstrap "gui/$(id -u)" "$DESTINO"
      echo "Despachador actualizado: revisa Jira cada $MINUTOS minutos."
    else
      echo "Intervalo guardado: encender usará $MINUTOS minutos."
    fi ;;
  apagar)
    # El guardián primero, para que no actúe mientras se apaga
    launchctl bootout "gui/$(id -u)/$GUARDIAN" 2>/dev/null || true
    rm -f "$DESTINO_GUARDIAN"
    launchctl bootout "gui/$(id -u)/$ETIQUETA" 2>/dev/null || true
    rm -f "$DESTINO"
    echo "Despachador y guardián apagados." ;;
  estado)
    if launchctl print "gui/$(id -u)/$ETIQUETA" >/dev/null 2>&1; then echo "Encendido"; else echo "Apagado"; fi
    if launchctl print "gui/$(id -u)/$GUARDIAN" >/dev/null 2>&1; then echo "Guardián: encendido"; else echo "Guardián: apagado"; fi
    echo "Runtime: $(git -C "$RUNTIME" describe --tags 2>/dev/null || echo "sin runtime")"
    python3 scripts/despachador.py --estado ;;
  pausar)
    python3 scripts/despachador.py --pausar "${2:-}" ;;
  reanudar)
    python3 scripts/despachador.py --reanudar ;;
  consumo)
    python3 scripts/despachador.py --consumo ;;
  codex-pct)
    # ARQ-249: anota a mano el % semanal usado de Codex Plus y lanza el cuadre
    [ -n "${2:-}" ] || { echo "Uso: $0 codex-pct <0-100>" >&2; exit 1; }
    python3 scripts/cuadre.py --actual --sin-app-server --codex-pct "$2" ;;
  cuadre)
    python3 scripts/cuadre.py "${@:2}" ;;
  log)
    tail -n 40 logs/despachador.log ;;
  *) echo "Uso: $0 encender | motor <auto|codex|claude|opencode> | intervalo <min> | apagar | estado | log | consumo | pausar <horas> | reanudar | codex-pct <N> | cuadre"; exit 1 ;;
esac
