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

El harness fija `model_context_window=20000`, contabiliza snapshots acumulados sin duplicarlos y solicita `turn/interrupt` al umbral en las pruebas simuladas. Contadores ausentes, desconocidos, incoherentes, decrecientes, eventos desconocidos o errores hacen fallar cerrado. El cálculo usa contadores reales; no estima tokens por caracteres. El canario confirmó la interrupción del turno, pero no probó ejecución de herramientas ni un ticket completo.

## Resultado

- 44 pruebas simuladas pasan (`python3 -m pytest -q -p no:cacheprovider scripts/poc`). Cubren cálculo, snapshots acumulados, umbral/interrupción, fallos cerrados, timeout total, validación de `config/read` y las formas válidas/inválidas del acuse JSON-RPC.
- La CLI local `codex-cli 0.177.4` respondió a `config/read` con `model_context_window=20000` y creó un thread sin turno. Ese primer canario confirmó `turn_aborted`, pero el harness no reconoció el acuse RPC ni obtuvo contadores; su coste no se pudo determinar.
- El esquema JSON generado por esa misma versión define `TurnInterruptResponse` como objeto. El parser acepta cualquier objeto en `result` (en lugar de exigir igualdad estricta con `{}`) y ahora distingue resultados mal formados, IDs incorrectos, errores RPC y solicitudes inesperadas, fallando cerrado. Esta corrección solo está cubierta por simulaciones; el acuse real todavía requiere validación.
- Con autorización expresa se repitió el canario tras corregir la interpretación del acuse. `codex-cli 0.179.0` devolvió ventana efectiva 20.000; el evento `thread/tokenUsage/updated` informó 16.333 tokens de entrada (6.400 cacheados), 2.012 de salida (46 de razonamiento), 18.345 en total. `turn/interrupt` fue reconocido y el turno terminó `interrupted`. El coste API-equivalente medido fue `$0.00206330` frente al tope comparativo de `$0.021`; no es un cargo medido de la suscripción ChatGPT.
- Para esta versión, el parser ignora notificaciones globales conocidas y valida el hilo en los avisos de inicialización (`thread/started`, estado, servidores MCP y avisos). Cualquier evento de uso desconocido o mal formado sigue fallando cerrado. Las pruebas simuladas cubren esos avisos y la ruta de interrupción.
- Los intentos de diagnóstico que abortaron antes de leer contadores no tienen coste observable; no se repetirá ese canario. ARQ-219 conecta el adaptador al despachador con presupuesto explícito, salida JSON validada, sandbox workspace-write por worktree y checkpoints controlados por el host. Sigue pendiente el ensayo sintético hasta PR/checks para validar la ejecución de herramientas y el flujo completo del ticket.

## Valoración y decisión

Valoración preliminar (1–5; 5 es más favorable en mejora/aprendizaje y más bajo en coste/esfuerzo/riesgo): mejora 3, coste 4, esfuerzo 2, riesgo 2, aprendizaje 5. Decisión provisional: `ajustar`; el adaptador ya se conecta en ARQ-219, queda probar el ticket sintético antes de habilitar Oficina.
