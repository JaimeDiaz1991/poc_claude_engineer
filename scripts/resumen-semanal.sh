#!/bin/bash
# Resumen semanal de consumo: wrapper de informe_consumo.py (acepta sus mismos argumentos).
exec python3 "$(dirname "$0")/informe_consumo.py" "$@"
