# Ficha PoC: guardarraíl local Codex app-server

## Hipótesis

El uso del servidor local `codex app-server` permite observar los contadores acumulados durante el turno y enviar `turn/interrupt` al alcanzar un umbral de coste API-equivalente. Esto permite probar Codex con presupuesto controlado antes de comparar motores.

## Fuente oficial y fecha

- OpenAI, documentación de Codex app-server y su protocolo JSON-RPC: https://developers.openai.com/codex/app-server/ (consultada el 15-12-2026; validar vigencia y esquema local antes de la ejecución real).
- Precios API de GPT-6 Luna Standard usados como equivalencia conservadora: entrada $0.10/M, entrada cacheada $0.01/M, escritura de caché hasta $0.25/M y salida $0.50/M; reasoning incluido en salida. https://developers.openai.com/api/docs/pricing (15-12-2026).
- La facturación real del plan ChatGPT no se convierte directamente a dólares por tokens. Esta PoC mide coste API-equivalente, no un cargo real de ChatGPT.

## Métricas y línea base

- Métrica primaria: coste API-equivalente acumulado a partir de contadores oficiales de tokens del evento `thread/tokenUsage/updated`.
- Línea base actual: `codex exec --json` expone el resumen de uso al final; no proporciona un guardarraíl incremental fiable para interrumpir cerca del tope.
- Línea base experimental: pendiente de ejecutar la tarea sintética XS tras validar el harness.

## Tope aprobado

- Total comparativo: $0.60, máximo $0.30 por motor.
- Reserva conservadora de Codex: ventana máxima 20.000 tokens; peor caso de una respuesta a tarifa de salida $0.01. Se reservan dos respuestas ($0.02) y se interrumpe al llegar a $0.28. Validar que la configuración local limite realmente el contexto y que solo haya una respuesta en curso.

## Guardarraíl hallado

El harness fija `model_context_window=20000`, contabiliza snapshots acumulados sin duplicarlos y solicita `turn/interrupt` al umbral en las pruebas simuladas. Contadores ausentes, desconocidos, incoherentes, decrecientes, eventos desconocidos o errores hacen fallar cerrado. El cálculo usa contadores reales; no estima tokens por caracteres. Todavía no se ha verificado en vivo que el servidor limite efectivamente el contexto ni que el guardarraíl pueda interrumpir un turno real.

## Resultado

- 44 pruebas simuladas pasan (`python3 -m pytest -q -p no:cacheprovider scripts/poc`). Cubren cálculo, snapshots acumulados, umbral/interrupción, fallos cerrados, timeout total, validación de `config/read` y las formas válidas/inválidas del acuse JSON-RPC.
- La CLI local `codex-cli 0.177.4` respondió a `config/read` con `model_context_window=20000` y creó un thread sin turno. Después se ejecutó un único canario local: el registro confirmó `task_started` y `turn_aborted` con `reason=interrupted` para el mismo `turn_id`.
- El harness rechazó el acuse RPC como `unexpected interrupt response`. El registro del canario no contiene evento de uso, por lo que su coste no se puede determinar; no se ha repetido.
- El esquema JSON generado por esa misma versión define `TurnInterruptResponse` como objeto. El parser acepta cualquier objeto en `result` (en lugar de exigir igualdad estricta con `{}`) y ahora distingue resultados mal formados, IDs incorrectos, errores RPC y solicitudes inesperadas, fallando cerrado. Esta corrección solo está cubierta por simulaciones; el acuse real todavía requiere validación.
- El registro confirma que Codex terminó ese canario con estado `interrupted`, pero no valida que el acuse RPC se procesara correctamente ni que el presupuesto se mantuviera bajo 0,30 `$eq`: no hubo contadores y el coste es desconocido. La PoC aún no demuestra el guardarraíl. No iniciar otro turno de modelo hasta observar contadores de uso y confirmar el acuse bajo el tope.

## Valoración y decisión

Valoración preliminar (1–5; 5 es más favorable en mejora/aprendizaje y más bajo en coste/esfuerzo/riesgo): mejora 3, coste 4, esfuerzo 2, riesgo 2, aprendizaje 5. Decisión provisional: `ajustar`; no incorporar al despachador hasta demostrar el guardarraíl con una ejecución acotada.
