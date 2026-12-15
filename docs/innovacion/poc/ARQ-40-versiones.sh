#!/usr/bin/env bash
# PoC ARQ-40: compara los pines que Dependabot NO cubre con la última versión publicada.
# Solo lectura: imprime una tabla; no escribe, no actualiza, no fusiona. No usa modelos.
set -uo pipefail
cd "$(dirname "$0")/../../.."

pin() { grep -hoE "$1" "$2" 2>/dev/null | head -1 | grep -oE '[0-9]+\.[0-9]+\.[0-9]+'; }
fila() { # nombre, fijada, última
  local estado="al día"
  [[ "$2" != "$3" ]] && estado="distinta"
  [[ -z "$2" || -z "$3" ]] && estado="SIN COMPROBAR"
  printf '%-22s %-10s %-10s %s\n' "$1" "${2:-?}" "${3:-?}" "$estado"
}

printf '%-22s %-10s %-10s %s\n' componente fijada ultima estado
fila "claude-code (CI)" "$(pin 'CLAUDE_CODE_VERSION: *"[0-9.]+"' .github/workflows/despachador.yml)" "$(npm view @anthropic-ai/claude-code version)"
fila "claude-code (local)" "$(claude --version | grep -oE '^[0-9.]+')" "$(npm view @anthropic-ai/claude-code version)"
fila "wrangler" "$(pin 'WRANGLER_VERSION: *"[0-9.]+"' .github/workflows/publicar.yml)" "$(npm view wrangler version)"
fila "pyodide (CDN)" "$(pin 'pyodide/v[0-9.]+' examples/conversor-temperaturas/web-pyodide/index.html)" "$(npm view pyodide version)"
