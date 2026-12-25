# ADR-253: Enrutado de motor por coste por PR con guardarraíl de calidad

## Contexto

El libro de gasto ya dice cuánto cuesta cada motor, pero el despachador elige motor sin mirarlo.

## Decisión

1. **Apagado por defecto** (`enrutado_coste` en `config/despachador.json`), con mínimo de muestras por talla y motor.
2. **EUR por PR fusionado**, incluido el gasto perdido, con un margen de 10 puntos de éxito a la primera.
3. **Solo desvía dentro de lo que permite la pasada**: nunca hacia Claude si la pasada usa otro motor.
4. **Guardarraíl semanal** que desactiva y persiste el estado en `logs/`, sin reescribir la configuración versionada. La base de la primera semana es la semana anterior a la activación.
5. **Ante la duda o un fallo**, comportamiento anterior.
6. **Atribución por entregador**: todo el coste del PR, revisión de CI incluida, va al motor que lo entregó.

## Alternativas

- **Ponderar coste y calidad en una sola puntuación**: difícil de explicar y de ajustar con pocas muestras.
- **Apagar escribiendo en la configuración**: ensucia el checkout del despachador.

## Consecuencias

- La ventana semanal mezcla todos los motores y puede desactivar por causas ajenas al enrutado; reactivar es manual.
- Sin historial suficiente en otros motores, el enrutado no cambia nada.
