#!/bin/bash
# Canario local de ARQ mientras la versión instalada todavía no incluye el canal.
# Se usa como ProgramArguments del mismo LaunchAgent y conserva su entorno y su intervalo.
set -u
runtime="$1"
revisado="$2"
python="$3"
commit="$4"
actualizador="$runtime/scripts/actualizar-runtime.sh"

# Mismo arranque de la versión publicada. El script se carga antes de mover el runtime.
bash -c "$(cat "$actualizador")" "$actualizador"

if [ -n "${DESPACHADOR_LOGS:-}" ] &&
   [ -f "$DESPACHADOR_LOGS/innovacion-github.activo" ] &&
   [ ! -f "$runtime/scripts/innovacion_github.py" ] &&
   cmp -s "$runtime/config/despachador.json" "$revisado/config/despachador.json" &&
   [ "$(git -C "$revisado" rev-parse --verify HEAD 2>/dev/null)" = "$commit" ] &&
   git -C "$revisado" diff --quiet "$commit" --; then
    "$python" "$revisado/scripts/despachador.py" --sondear-innovacion-github
    salida=$?
    case "$salida" in
        0) exit 0 ;;
        3) printf '[%s] [runtime] ARQ-405: sondeo de innovación terminado; sigue el turno habitual.\n' "$(date '+%Y-%m-%d %H:%M:%S')" ;;
        *) printf '[%s] [runtime] ARQ-405: sondeo de innovación devolvió %s; sigue el turno habitual.\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$salida" ;;
    esac
fi

exec "$python" "$runtime/scripts/despachador.py"
