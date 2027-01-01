# ARQ-412 · Reconciliación por etapas

| Campo | Resultado |
|---|---|
| Hipótesis | Ceder el turno durante esperas externas reduce los minutos simulados en cola de un ticket independiente con un único turno de agente. |
| Fuente | Inspección de Main 1.204.0 del 30/12/2026 y contraste de patrones de reconciliación y suspensión aportados en el ticket. [Symphony](https://github.com/openai/symphony/blob/main/SPEC.md), [Temporal](https://docs.temporal.io/durable-execution), [Argo](https://argo-workflows.readthedocs.io/en/latest/walk-through/suspending/) y [controladores de Kubernetes](https://kubernetes.io/docs/concepts/architecture/controller/) |
| Métricas | Minutos lógicos de cola de B y de ocio mientras puede haber trabajo en cola, llamadas simuladas, consultas al proveedor y checkpoints. Contadores de invariantes de seguridad. |
| Línea base | Una pasada ocupa el turno durante `esperar_fusion` y `esperar_publicacion`. Una vez entregado un PR a una persona, se libera el turno. Se abstraen el cerrojo y el orden serial de `procesar_ticket` con las mismas entradas y puertas que el candidato. La sola reserva humana ya entregada no aporta ahorro. |
| Tope y gasto | 0 USD de llamadas API adicionales en la simulación. Ejecución local determinista con la biblioteca estándar y pruebas existentes del repositorio. Construcción con Codex. |
| Resultado | CI y publicación ahorran 7 minutos lógicos de cola y 7 de ocio por fixture. Los seis recorridos comparados mantienen cero efectos duplicados, falsos verdes, fusiones automáticas de PR reservados y pruebas omitidas. |
| Valoración | Mejora 4, coste 4, esfuerzo 2, riesgo 2, aprendizaje 4. Total 16/25. |
| Decisión | Ajustar mediante un canario aislado tras el corte seguro de ARQ-394. [ADR-412](../../adr/ADR-412-reconciliacion-por-etapas.md) |

## Reproducción

```sh
python3 scripts/poc/arq412_reconciliacion.py
python3 -m pytest -q tests/test_arq412_reconciliacion.py tests/test_guardian.py
```

A parte en CI con una llamada y verificación simuladas ya contabilizadas. B llega en el minuto 1 y ocupa un turno lógico de construcción. En el minuto 8 llega el evento final de A. La observación de checks y la publicación de B se resuelven sin latencia externa adicional tras su verificación. El fixture humano entrega el PR a una persona en el minuto 1 y observa su aprobación y fusión en el mismo HEAD en el minuto 8.

| Fixture | Cola B base → etapas | Ocio con B en cola base → etapas | Llamadas de agente base → etapas | Lecturas del proveedor base → etapas | Checkpoints base → etapas | Repetidos base → etapas |
|---|---:|---:|---:|---:|---:|---:|
| CI | 7 → 0 | 7 → 0 | 2 → 2 | 16 → 16 | 12 → 12 | 0 → 0 |
| Aprobación reservada | 0 → 0 | 0 → 0 | 2 → 2 | 15 → 15 | 12 → 12 | 0 → 0 |
| Publicación en otro repo | 7 → 0 | 7 → 0 | 2 → 2 | 23 → 23 | 12 → 12 | 0 → 0 |

La tabla mide la comparación en memoria. Una lectura de proveedor corresponde a una observación o consulta de efecto simulado. Las pruebas de caída guardan el checkpoint en disco y conservan el proveedor remoto simulado al construir un nuevo reconciliador. Las demás pruebas cubren capacidad efectiva agotada, dependencias, choques de archivos y versionado, cuota, HEAD nuevo, pruebas pendientes, omitidas o fallidas, rechazo humano, fallo tras merge, recuperación de traspaso, pausa, veto, lock y observabilidad del host. El resultado representa la planificación bajo estos fixtures. La duración real en Mac, la cuota real y el ahorro de tokens quedan sin medir.

Las regresiones usan muestras locales minimizadas de `consumo.jsonl` y del estado de fase de ARQ-338. El escenario de presupuesto ajusta importes y fechas al corte lógico de cinco horas. El ensayo del guardián comprueba tanto la muestra como una fase emitida por el despachador con los mismos tiempos.
