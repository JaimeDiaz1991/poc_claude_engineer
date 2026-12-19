# PoC ARQ-126: reducir contexto y coste de tickets talla M/L

| Campo | Contenido |
|---|---|
| **Ticket** | ARQ-126 (origen: ARQ-123) |
| **Hipótesis** | Si en un ticket talla M se usa un plan corto (o se prescinde del planificador) y los subagentes reciben un contexto recortado, el coste por ticket baja de 1,3-1,5 $eq a ≤1,0 $eq sin bajar la tasa de CI verde a la primera |
| **Fuente** | Datos de consumo de ARQ-123: 31,9 M tokens de caché leídos frente a 0,57 M de salida; los M cuestan 1,3-1,5 $eq con planificador + programador + revisor |
| **Métrica** | (1) $eq por ticket M (`consumo-agentes` en Jira / `./scripts/resumen-semanal.sh`); (2) tasa de CI verde a la primera (campo `verde_primera`, ver `ARQ-27-medicion.md`; métricas de la factoría en `docs/evaluar-factoria.md`) |
| **Línea base** | Brazo A (actual): planificador + programador + revisor con el `CLAUDE.md` completo. Coste 1,3-1,5 $eq por M (datos de ARQ-123). Tasa de CI verde a la primera: tomar de `verde_primera` de los M ya cerrados antes de empezar; no está medida en este ticket |
| **Tope de gasto** | 0,60 $eq para la ficha; 4,5 $eq para la ejecución de los brazos (3 M por brazo × 2 brazos nuevos × ~0,75 $eq) |
| **Resultado** | Pendiente de medir. Esta ficha define el diseño; este ticket (XS) no ejecuta los brazos y no inventa cifras. Gasto de este ticket: solo la ficha |
| **Valoración** | Provisional, a confirmar con datos: Mejora 4, Coste 4, Esfuerzo 3, Riesgo 3, Aprendizaje 4. **Total 18** |
| **Decisión** | `ajustar`: ejecutar los brazos B y C con tickets dorados (`evaluar-factoria`) y decidir `adoptar` o `descartar` con el resultado |

## Diseño de la comparación

Mismos tickets M dorados en cada brazo, un solo cambio por brazo:

| Brazo | Plan | Contexto de subagentes |
|---|---|---|
| A (base) | Planificador completo | `CLAUDE.md` íntegro |
| B | Plan corto (≤10 líneas) del orquestador, sin planificador | `CLAUDE.md` íntegro |
| C | Plan corto, sin planificador | Solo ticket, plan, reglas de la factoría y ficheros tocados; sin secciones de Jira/despachador |

## Qué se registra por ticket y brazo

- $eq total y reparto por agente (planificador, programador, revisor).
- Tokens de caché leídos y de salida.
- `verde_primera` (sí/no) y vueltas de revisión.

## Criterio de decisión

- `adoptar` un brazo si baja ≥25 % el coste por M frente a A y su tasa de CI verde a la primera no cae más de 10 puntos.
- Si ahorra pero la tasa cae más, `ajustar` (p. ej. plan corto solo en M sin riesgo alto).
- Si no ahorra, `descartar`.

## Riesgos

- Un plan corto puede aumentar vueltas de revisión y anular el ahorro.
- Recortar `CLAUDE.md` para subagentes es un cambio de la guía de la factoría (riesgo alto: lo fusiona una persona); no se incorpora sin esta ficha en `adoptar`.
