# Checklist común de revisión

La comparten el revisor interno (`.claude/agents/revisor.md`) y `revision-claude`, que la encuentra a través de `CLAUDE.md`. Cuando aparezca una discrepancia entre ambos (`logs/discrepancias-revision.jsonl`), añade aquí el punto que faltó.

Aplica cada punto que toque el diff; un fallo es bloqueante.

## Unidades y monedas
- Cada importe lleva la unidad del motor que lo gasta: `claude` → `eq_usd`, `codex` → `usd`, `opencode` → `min` (local, sin coste). No se suman ni comparan unidades distintas.
- Un dato desconocido es `None`, nunca `0` ni el tope, presupuesto o precio de **otro** motor (apuntar el tope propio, marcado como `tope_supuesto`, sí es válido). Apuntar un motor local como `eq_usd` con el tope de Claude como coste infla el gasto (ARQ-247).

## Tipos de motor
- Toda condición sobre el motor contempla `claude`, `codex` y `opencode`. Un `else` o un `!= "codex"` que mete dos motores en el mismo saco es sospechoso.
- Un motor no llama a otro (con opencode o Codex no se invoca `claude`) ni hereda sus límites, cuotas o pausas.

## Casos de borde por motor
- Sin respuesta, respuesta a medias, límite de uso, timeout y salida sin coste o sin tokens: ¿qué se registra en cada motor?
- Los tests cubren cada motor que el cambio puede recorrer, no solo `claude`.
