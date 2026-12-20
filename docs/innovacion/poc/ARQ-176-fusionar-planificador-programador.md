# PoC ARQ-176: fusionar planificador y programador en un solo bucle

| Campo | Contenido |
|---|---|
| **Ticket** | ARQ-176 |
| **Hipótesis** | Con modelos frontera, planificador y programador (muy acoplados y en serie) rinden igual o mejor en un solo agente `constructor` con la pauta de planificación en su prompt: menos traspasos, menos prompts duplicados, menos coste y latencia |
| **Fuente** | Anthropic, «Building agents: When to fold subagents into your main agent loop» (22-oct-2026) |
| **Métrica** | Éxito a la primera, vueltas de revisión, $eq y tiempo por ticket (`scripts/metricas_factoria.py`, `evaluar_factoria.py`), varias ejecuciones por dorado |
| **Línea base** | Brazo A: planificador + programador + revisor (esquema actual) |
| **Tope de gasto** | 1,80 $eq este ticket; la ejecución de los brazos, hasta 4,5 $eq por brazo con los 6 dorados |
| **Resultado** | Sin cifras A/B: ejecutar los brazos (6 dorados × ≥3 repeticiones × 2) cuesta ~9 $eq, por encima del tope de 1,80 $eq del ticket; no se inventan cifras. Ver el informe. Entregado: agente `constructor` y su sincronización a opencode. Limitación: `evaluar_factoria.py ejecutar --real` no pasa por planificador ni revisor (vueltas = 0), así que no mide por sí solo este cambio |
| **Valoración** | Provisional: Mejora 4, Coste 4, Esfuerzo 3, Riesgo 3, Aprendizaje 4. **Total 18** |
| **Decisión** | `ajustar`: esquema `constructor` disponible como opt-in, NO activado (por defecto `tres_agentes`). Pendiente de la medición A/B en ARQ-258: (1) hacer que la eval real use los roles de la factoría, (2) ejecutar brazos A (actual) y B (`constructor` + revisor) con varias repeticiones, (3) solo si B no empeora la calidad, activarlo para ARQ y BOLO |

## Diseño
Brazo B = `constructor` + `revisor` separado. Se mantienen separados revisor y validador (ARQ-94). Mismos 6 dorados, ≥3 repeticiones por brazo, un solo cambio entre brazos. Informe comparativo con `evaluar_factoria.py comparar antes.jsonl despues.jsonl`, adjunto al ticket al terminar.

## Pendiente
- Medición A/B con datos reales (informe: `ARQ-176-informe-comparativo.md`); si B empeora la calidad, volver a `tres_agentes`.
