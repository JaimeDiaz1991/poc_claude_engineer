# PoC ARQ-19: efecto de las skills en el coste y la calidad de los tickets

> Ficha redactada **después** de ejecutar el piloto (20/12/2026), a petición del usuario. El protocolo pide redactarla antes de gastar; se incumple y se deja constancia aquí. La parte de hipótesis, métrica y tope se fija ahora, con los datos del piloto ya conocidos, así que no es una PoC preregistrada.

| Campo | Contenido |
|---|---|
| **Ticket** | ARQ-19 (Medir el efecto: tickets con y sin skills, y decisión final) |
| **Hipótesis** | Si un ticket de talla S se ejecuta con sus skills (`python-testing`, `accessibility`, `modern-web-guidance`) en lugar de sin ellas, el coste por ticket sube, pero la tasa de tests verdes a la primera no baja. Sin una medida repetida no se puede afirmar ni lo uno ni lo otro |
| **Fuente** | Pregunta abierta en ARQ-19 (talla S/M de BOLO). Datos de `scripts/despachador.py --consumo` (tabla de skills, ARQ-28) y piloto del 20/12/2026 sobre BOLO-231 |
| **Métrica** | (1) $eq por ticket; (2) tests verdes a la primera (`npm test` al terminar el agente); (3) turnos y tokens de caché leídos |
| **Línea base** | Datos del despachador (`--consumo`, 20/12/2026): talla S sin `python-testing`, 8 tickets, media 0,59 $eq y 0,75 rondas de revisor; con esa skill, 1 ticket, 0,29 $eq. Talla M: con `search-first` 1,34 $eq (10 tickets) frente a 1,06 $eq sin ella (3); con `security-review` 1,40 frente a 1,08 (8 y 5). Muestras insuficientes para concluir |
| **Tope de gasto** | 5 $eq para toda la PoC. Gasto real: unos 0,09 $eq (ver resultado). Ningún límite superado |
| **Resultado** | Piloto con **un** ticket (BOLO-231, talla S), dos ejecuciones con el mismo prompt, mismo commit base y mismos permisos salvo las skills. Detalle abajo |
| **Valoración** | Pendiente. Con un solo ticket no hay datos para puntuar la mejora ni el riesgo con criterio |
| **Decisión** | `ajustar`: hacen falta más tickets comparables (3-5 de talla S o M de código, con sus dos brazos) antes de decidir qué skills se quedan. Motivo: n = 1 por brazo |

## Detalle del resultado
| Brazo | Coste | Turnos | Tiempo | Tokens de caché leídos | Tests |
|---|---|---|---|---|---|
| Con skills (`python-testing`, `accessibility`, `modern-web-guidance`) | 0,036 $eq | 34 | 1,2 min | 1,42 M | 2409 en verde |
| Sin skills | 0,028 $eq | 25 | 1,1 min | 0,79 M | 2411 en verde |

Notas sobre el resultado:
- Una primera ejecución con skills (0,026 $eq) se descartó: el permiso para correr `npm test` estaba denegado y no verificó nada. Se repitió con esos permisos. No cuenta en la comparación.
- Con skills, el agente cambió 9 ficheros y creó 1 test; sin skills, cambió 9, creó 1 test y tocó además `openapi.yaml`, `README`, `publish.sh` y `CLAUDE.md`. El alcance no es el mismo, así que el coste no es comparable al 100 %.
- No se ha comprobado si las skills se llegaron a leer en la ejecución con skills.
- Los tests se verificaron de nuevo de forma independiente en ambos worktrees (`npx vitest run`).
- Tiempo, coste y tokens son de **una** ejecución por brazo: no hay varianza.

## Qué queda para cerrar la PoC

1. Elegir 3-5 tickets de código de talla S o M sin dependencias pendientes. BOLO-226 y BOLO-227 se descartaron (dependencias y alcance de producto).
2. Ejecutar cada ticket con y sin skills, mismo prompt, mismos permisos y tope por ejecución de 1,20 $eq.
3. Medir coste, turnos, tests a la primera y tokens; rellenar esta ficha y añadir una fila en el [registro de decisiones](../registro-decisiones.md).
