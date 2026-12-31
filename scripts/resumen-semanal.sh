#!/bin/bash
# Resumen semanal de consumo (informe_consumo.py, mismos argumentos, con presupuesto por épica: ARQ-106) y sprint semanal (ARQ-81), con su diagnóstico (ARQ-128).
dir="$(dirname "$0")"
python3 "$dir/informe_consumo.py" --epicas "$@"
rc=$?
# el sprint no debe romper el job: sus fallos solo se avisan
python3 "$dir/sprint.py" --semana-pasada --comentar || echo "aviso: sprint.py falló" >&2
# después del sprint: añade el diagnóstico a su documento
python3 "$dir/revision_semanal.py" || echo "aviso: revision_semanal.py falló" >&2
exit $rc
