# ADR-319: resolutor de atascos determinista

- Estado: aceptada (ARQ-319)
- Contexto: 81 bloqueos en 3 días, la mayoría por pocas causas, resueltos con sesiones de Claude fuera de la factoría.
- Decisión: recetas fijas en `scripts/resolutor.py` (puro); `logs/resolutor.jsonl` como historial; escalado a un ticket `arregla-motor` + `manual`.
- Descartado: clasificar con un modelo (gasta tokens); contadores en etiquetas de Jira; meter la lógica dentro del despachador.
- Consecuencias: el historial es local a cada máquina; una causa nueva exige código.
