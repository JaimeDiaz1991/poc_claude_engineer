# ARQ-380: relevo por capacidades para E2E

| Campo | Resultado |
|---|---|
| **Ticket** | ARQ-380 |
| **Hipótesis** | Un preflight de capacidad antes de lanzar el motor elimina reintentos de código causados por un bind localhost denegado, sin marcar como verde un test no ejecutado o fallido. |
| **Fuente** | Comentarios públicos resumidos en ARQ-369/370/371 (28/12/2026); contrato de capacidades ARQ-215 y reserva ARQ-360. Fixtures sintéticos; no se leyeron logs locales. |
| **Métrica** | Reintentos evitables / 6 fixtures y falsos verdes. |
| **Línea base** | SHA `8a2bbd3d742ac521dae7189572e230658a5f20d3`. Simulación de la política actual de reintento tras fallo: un reintento para cada fallo de bind (A, E) y funcional (C), 3/6 intentos evitables candidatos; 0 falsos verdes declarados por la simulación. No se ejecutó motor. |
| **Tope de gasto** | 0,30 $eq. Gasto de modelo: 0,00 $eq; prueba local sin llamadas a motor. Cuota real: sin dato. |
| **Resultado** | Seis fixtures reproducibles en `tests/test_arq380_relevo_capacidades.py`: A relevo propuesto, B listo para ejecutar, C bloqueado por fallo funcional, D espera por capacidad/cuota desconocida, E pendiente sin motor apto/cuota, F recupera rama/worktree/checkpoint. Cero pruebas ejecutadas se declaran verdes; cero falsos verdes. Reintentos evitables: 2/6 (A y E); la propuesta evita el relanzamiento, pero E queda pendiente. |
| **Valoración** | Mejora 4, coste 5, esfuerzo 4, riesgo 5, aprendizaje 4; **total 22/25**. Evaluación de simulación, sin datos reales de cuota ni prueba E2E de navegador. |
| **Decisión** | **ajustar**: el resultado es prometedor, pero la cuota real y la ejecución del motor apto no se midieron; no integrar todavía. |

## Alcance y límites observados

Prototipo puro y aislado; no invoca IA, no abre sockets, no altera sandbox, permisos, despachador, puertas ni PR de producción. El cambio de motor solo produce una propuesta; no cambia el motor a mitad de trabajo. Incluye simulación adicional de presupuesto sin cuota, veto y modo manual. El caso F conserva el estado recuperable y la rama con checkpoint; una PR fusionada se clasifica como terminada sin relanzar.

Si una PoC posterior verifica cuotas y ejecución real bajo el sandbox existente, abrir un ticket separado para definir el permiso y el punto seguro de relevo antes de integrar.
