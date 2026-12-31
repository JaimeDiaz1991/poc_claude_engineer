# ARQ-410 · Selección de candidatos en Auto

| Campo | Resultado |
|---|---|
| Ticket | ARQ-410 |
| Hipótesis | Si el selector prueba los ajustes admisibles del mismo motor y completa la lectura de la prioridad, elegirá Codex en los dos escenarios que hoy pierden candidatos. |
| Fuente | Evidencia del ticket, 30/12/2026, sobre el blob `62870fae01d246bad1611a645a0ab3c03f747d02`. Patrón de filtrado y selección del [marco de scheduling de Kubernetes](https://kubernetes.io/docs/concepts/scheduling-eviction/scheduling-framework/) y referencia experimental de [Symphony](https://github.com/openai/symphony/blob/main/SPEC.md) aportada por el ticket. |
| Métrica | Candidatos válidos elegidos, consultas de páginas, preflights de selección y latencia p95 local. La simulación exige cero turnos de modelo, gasto API, claims duplicados y despachos prohibidos. |
| Línea base | Con solo Codex disponible se perdían los dos candidatos. Con Claude disponible, el primer caso pasaba a Claude. El refinado XS consultaba el ajuste de ejecución completa. |
| Tope de gasto | 0,00 $eq en el ensayo. |
| Resultado | Codex elige los dos candidatos. El refinado usa el ajuste XS de su fase. Los dobles interceptan el tracker y el app-server y la simulación registra 0 turnos de modelo, 0 $eq de API, 0 claims duplicados y 0 despachos prohibidos. |
| Valoración | Mejora 5, coste 4, esfuerzo 4, riesgo 3, aprendizaje 4. Total 20/25. |
| Decisión | **Adoptar** en la ruta actual con Jira. El cambio recupera ambos candidatos con una consulta adicional en el ejemplo paginado y mantiene los frenos en la simulación. |

## Ensayo local

500 selecciones por variante y caso con los dobles de [`test_selector_auto.py`](../../../tests/test_selector_auto.py), sin red ni credenciales. Se cronometró `elegir_auto` con `perf_counter_ns`, Codex como único motor disponible y el log silenciado. En la variante base se usaron las funciones originales del blob. El p95 es la observación 475 de cada serie ordenada. Las consultas y latencias de este ensayo describen las páginas simuladas, sin medir tiempos de Jira o del Mac de producción.

| Caso | Base · páginas / preflights / p95 | Cambio · páginas / preflights / p95 |
|---|---|---|
| M incompatible, S apto | 1 / 1 / 0,059 ms | 1 / 2 / 0,092 ms |
| 100 descartados, válido en página 2 | 1 / 0 / 0,023 ms | 2 / 1 / 0,083 ms |

Las regresiones comprueban también veto, afinidad, cuota desconocida o bajo reserva, espera global, todos incompatibles, cursor repetido, HTTP 429 y límite de tiempo. El caso de revalidación simula una caída entre selección y ejecución y exige que el claim siga sin llamarse.

## Integración y rollback

Activación directa con el modo Auto existente, con revisión humana y checks obligatorios en la PR. La colocación y los permisos siguen en la ruta de claim existente. Para volver al comportamiento anterior, revertir la PR completa. No hay migración de estado ni cambio de configuración que deshacer.

El checkout usa Jira y carece del contrato `WorkItemProvider` y del adaptador GitHub citados en ARQ-391/393. La lectura del grafo y el selector comparten el iterador paginado, separado de los parámetros Jira. ARQ-393/394 pueden conectar el proveedor activo y ejecutar los mismos casos de paginación durante su integración. El ensayo no mide ahorro de cuota ni sustituye al canario de ARQ-310.
