---
description: Evalúa la factoría con los tickets dorados y compara métricas
---
Ejecuta `python3 scripts/evaluar_factoria.py ejecutar --salida logs/dorados-$ARGUMENTS.jsonl --etiqueta "$ARGUMENTS"` (añade `--real` para ramas desechables; coste máximo declarado con `listar`) y compara con `python3 scripts/evaluar_factoria.py comparar ANTES.jsonl DESPUES.jsonl`.
