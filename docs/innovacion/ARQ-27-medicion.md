# ARQ-27: medición de modelo, esfuerzo y contexto por talla

## Antes
Datos de `logs/consumo.jsonl` (5 a 12 de diciembre de 2026, solo motor claude). Coste por ticket sumando sus vueltas.

| Talla | n | Coste medio ($eq) | % del tope | Turnos | Rondas de revisor | Aprobados a la primera (1) | Tickets con algún fallo |
|---|---|---|---|---|---|---|---|
| XS | 15 | 0.20 | 29 | sin dato | 0.00 | 10/12 | 3 |
| S | 34 | 0.40 | 34 | sin dato | 0.53 | 19/25 | 4 |
| M | 27 | 1.02 | 55 | sin dato | 0.70 | 15/19 | 11 |
| L | 11 | 1.12 | 36 | sin dato | 0.45 | 2/4 | 1 |

(1) Campo `verde_primera` (tests en verde a la primera), solo en los tickets que lo registran; no es el veredicto del revisor.

Tokens de instrucciones estimados (`python3 scripts/medir_contexto.py`, caracteres/4, skills incluidas como máximo): principal 3254, planificador 4198, programador 7440, revisor 7690.

Cuánto añade cada skill (su `SKILL.md`, cuando el agente la lee):

| Skill | Rol | Tokens |
|---|---|---|
| python-testing | programador | 4918 |
| security-review | revisor | 3286 |
| modern-web-guidance | programador, solo cambios web | 2233 |
| accessibility | revisor | 1831 |
| search-first | planificador | 1826 |

`modern-web-guidance` no entra en los totales por rol porque solo se usa en tickets web.

Normas de consumo («leer lo necesario, no repetir lecturas»): no se cambian. Los datos previos no registran turnos ni lecturas, así que no justifican ningún cambio; se revisan cuando haya tickets con turnos anotados.

## Después

| Talla | Cambio | n | Coste medio | % del tope | Turnos | Rondas | A la primera | Fallos | Tokens |
|---|---|---|---|---|---|---|---|---|---|
| pendiente | pendiente | pendiente | pendiente | pendiente | pendiente | pendiente | pendiente | pendiente | pendiente |

Un solo cambio cada vez, en 3-5 tickets de la misma talla. Se adopta si baja el coste sin más rondas ni bloqueos; si no, se revierte y se anota en `registro-decisiones.md`. Primer candidato: haiku en XS (sin activar).

## Límites de la CLI (`claude --help`, 2.1.346)
- `--effort` (low, medium, high, xhigh, max) y `--agents` existen.
- `--max-turns` no aparece: `turnos` se valida, pero no se pasa (queda un aviso en el log) mientras la ayuda no lo liste. `error_max_turns` ya se trata como el tope de gasto (bloqueo).
- La ayuda no documenta las claves `model`/`effort` dentro de `--agents`, ni el soporte de esfuerzo en haiku: comprobarlo en la primera prueba.
- Los topes de contexto son una norma para el agente y un aviso del medidor, no un bloqueo.
