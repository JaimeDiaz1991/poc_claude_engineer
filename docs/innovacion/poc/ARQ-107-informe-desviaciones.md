# PoC ARQ-107: informe de desviaciones previsto vs real (solo lectura)

| Campo | Valor |
|---|---|
| **Ticket** | `ARQ-107` |
| **Hipótesis** | Si se cruzan `logs/consumo.jsonl` y «Presupuesto (EUR)» de Jira, al menos el 80 % de los tickets del log tendrá desviación calculable por ticket y talla |
| **Fuente** | Ticket ARQ-107 (26/12/2026) |
| **Métrica** | Cobertura: tickets comparables / tickets (log más exportación), en % |
| **Línea base** | 0 % el 26/12/2026: `informe_consumo.py` da coste por ticket y talla, pero no lo compara con ningún previsto (comprobado leyendo su código) |
| **Tope de gasto** | 1,00 $eq |
| **Resultado** | **Parcial.** Log (5 a 26/12/2026, 803 ejecuciones): 283 tickets, los 283 con coste en todas sus ejecuciones, 8 con más de una talla en el log. La talla del informe sale de las etiquetas de Jira (confirmada o, aparte, propuesta). La cobertura final queda **sin medir**: la ejecución autónoma no tenía permitido leer Jira. El cálculo está probado con datos de prueba. Gasto real: el que publique el despachador en el ticket |
| **Valoración** | Mejora 1 (no se pudo medir) · Coste 5 · Esfuerzo 5 · Riesgo 5 · Aprendizaje 2 = 18 |
| **Decisión** | `ajustar`: aunque suma 18, no se adopta sin haber medido la cobertura con datos de Jira |

## Uso y regla de cálculo

```bash
python3 scripts/informe_desviaciones.py --jira exportacion.json [--log logs/consumo.jsonl] [--json]
```

La regla y el formato de la exportación están en la cabecera del script. Unidad: EUR.

## Pendiente para cerrar la medición

1. Una persona exporta de Jira (solo lectura) todas las páginas de `/rest/api/3/search/jql` de los tickets del log, con `fields=*navigable&expand=names`.
2. Ejecuta el script, anota la cobertura aquí y revisa la decisión. La exportación no se sube al repo.

## Límites

- El previsto es el coste medio de la talla, no una estimación propia de cada ticket. No es el tope.
- El real se convierte con los factores actuales, no con los congelados al fijar el previsto.
- El log solo ve ejecuciones del despachador: el coste del trabajo interactivo no entra en la suma.

## Valoración y decisión sobre el modo (ARQ-108, 26/12/2026)

ARQ-108 («Controlador 7») valora el agente Controlador. La única PoC con ficha es esta (Controlador 1); no se ha ejecutado otra. Lo que hay es un script sin modelo que se lanza a mano: ningún agente lo invoca ni bloquea nada.

| Criterio | Puntos | Fundamento |
|---|---|---|
| Mejora | 1 | La cobertura, que es la métrica, sigue sin medir |
| Coste | 5 | Mantener el script no consume cuota: no llama a ningún modelo |
| Esfuerzo | 5 | El informe ya está en `main`; usarlo no requiere otro desarrollo. No incluye el esfuerzo de una puerta de bloqueo |
| Riesgo | 5 | Solo lectura y aislado; se quita con un revert |
| Aprendizaje | 2 | Deja la regla de cálculo y sus límites; todavía no cambia cómo se trabaja |
| **Total** | **18** | 1 + 5 + 5 + 5 + 2 |

**Gasto frente al tope:** 1,17 $eq / 1,00 (superado en 0,17). Es la suma de las cuatro entradas de Claude de `ARQ-107` en `logs/consumo.jsonl` a 26/12/2026: implementación, corrección y dos validaciones. Aparte, el refinado con Codex costó 0,0034 USD; es otra unidad y no se suma. Según la regla de la ficha, se decide con lo que hay.

**Decisión:** `ajustar`. **Modo: solo informar; no se crea puerta de bloqueo.**

- Sin cobertura medida no se sabe a cuántos tickets alcanzaría una puerta.
- El previsto es el coste medio de la talla, no una estimación ni un tope del ticket: superarlo no indica por sí solo un fallo.
- El informe compara gasto ya hecho y no ve el trabajo interactivo.
- No hay un umbral de desviación definido ni probado.

No se abre ticket de adopción del bloqueo. Para volver a plantearlo hace falta medir una cobertura de al menos el 80 % (ver «Pendiente para cerrar la medición»), proponer un umbral y valorar cuántos tickets habría parado.
