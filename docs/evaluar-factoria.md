# Evaluar la factoría (ARQ-99)

Mide la factoría y comprueba si un cambio del arnés (modelo, skills, motor) mejora de verdad.

- **Métricas** (`scripts/metricas_factoria.py`, fuente única para el informe semanal y la Oficina): éxito a la primera,
  vueltas de revisión, tiempo de ciclo, coste por PR fusionado, tasa de rollback y % de PR fusionados sin humano.
  Se calculan de `logs/consumo.jsonl`; sin dato es `None`, nunca 0.
- **Tickets dorados**: 6 tickets fijos en `examples/conversor-temperaturas/tickets-dorados/` con resultado esperado.
- **Comando**: `python3 scripts/evaluar_factoria.py ejecutar --salida antes.jsonl`, tras el cambio otra vez a `despues.jsonl`,
  y `... comparar antes.jsonl despues.jsonl` imprime la tabla antes/después.
- **Coste**: el máximo de una ejecución completa es la suma de topes de talla (4.5 $eq con los 6 dorados; `listar` lo muestra);
  `--max-coste` (defecto 5.0) aborta antes de empezar o al pasarse. La simulación cuesta 0.
- **`--real`** lanza un agente por dorado en una rama `dorado/*` desechable, con el modelo, el entorno sin secretos y las
  herramientas vetadas del despachador. Gasta cuota. Sin `--real` es una simulación y el informe lo avisa.
- **Qué comprueba `--real`**: que haya commits y que pasen los tests de Python del conversor. No pasa por planificador ni
  revisor (las vueltas salen 0), no ejecuta los tests de JS ni comprueba el resultado esperado de cada dorado.
- **Sin dato todavía**: la tasa de rollback (nadie la registra). «Sin humano» solo cuenta tickets desde la v1.77.0.
- El tiempo de ciclo es la duración del agente, no el tiempo de spec-ok a desplegado.
