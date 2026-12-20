# Informe comparativo ARQ-176: planificador+programador vs `constructor`

## Estado de la medición
**No hay cifras A/B.** La eval real (`evaluar_factoria.py ejecutar --real`) no pasa por planificador ni revisor, y ejecutar los brazos A (tres agentes) y B (`constructor` + revisor) con los 6 dorados y ≥3 repeticiones cuesta ~9 $eq (≈4,5 por brazo), por encima del tope de 1,80 $eq de este ticket. Por la regla de la factoría (no inventar datos ni superar el tope) no se ejecutó, y no se ponen números estimados.

## Qué se entrega
- Agente `constructor` (`.claude/agents/`, sincronizado a `.opencode/agent/`).
- El despachador puede usarlo con `"esquema_agentes": "constructor"` en `config/despachador.json`, pero NO está activado (por defecto `tres_agentes`; pendiente de la medición A/B en ARQ-258). `revisor` y validador (ARQ-94) siguen separados.
- Reversible con una línea: `"esquema_agentes": "tres_agentes"`.

## Decisión
Adoptar **a prueba**: la guía de Anthropic respalda fusionar roles acoplados y en serie, el cambio es reversible y la puerta de revisión/CI sigue intacta. La comparación se hará con los datos que el despachador ya registra por ticket (éxito a la primera, vueltas, $eq, tiempo) antes y después de esta versión (`scripts/metricas_factoria.py`). Criterio de vuelta atrás: peor éxito a la primera o más vueltas de revisión.
