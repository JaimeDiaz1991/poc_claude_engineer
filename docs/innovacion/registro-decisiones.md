# Registro de decisiones del laboratorio

Una fila por PoC terminada, la más reciente arriba. La ficha de cada una (hipótesis, métrica, línea base, resultado) está en `docs/innovacion/poc/` y se crea con la [plantilla](ficha-poc.md). Una decisión puede revisarse: en ese caso se añade una fila nueva que enlaza la anterior, no se edita la vieja.

## Cómo leerlo

- **Total**: suma de los cinco criterios de la ficha (mejora, coste, esfuerzo, riesgo, aprendizaje; 5–25).
- **Decisión**: `adoptar` (se incorpora con un ticket aparte), `ajustar` (otra PoC acotada) o `descartar`.
- **Gasto**: $eq reales de la PoC, frente a su tope. Sale de `consumo-agentes` en Jira o de `./scripts/resumen-semanal.sh`.

| Fecha | PoC | Hipótesis | Total | Gasto / tope ($eq) | Decisión | Ficha |
|---|---|---|---|---|---|---|
| _(vacío: aún no hay PoC terminadas)_ | | | | | | |
